"""Optional 720p DirectML reader for MSA's bundled PP-OCRv5 models."""

from __future__ import annotations

import cv2
import numpy as np
import onnx
import onnxruntime as ort
from maa.define import OCRResult, TemplateMatchResult
from onnx import TensorProto, helper

# Keep each recognition pass at or below 120 time steps (batch * width / 8).
# Larger logits caused a sharp DirectML slowdown on the bundled PP-OCRv5 model.
_SHORT_LINE = (1, 320)
_SHORT_BATCH = (3, 320)
_LONG_LINE = (1, 800)


def _session(model, shape):
    # Fix the symbolic axes before DirectML builds the graph. Reusing a
    # dynamic session for arbitrary line counts incurs a compile per shape.
    options = ort.SessionOptions()
    options.enable_mem_pattern = False
    options.intra_op_num_threads = 1
    dims = model.graph.input[0].type.tensor_type.shape.dim
    for dim, value in zip(dims, shape, strict=True):
        if dim.dim_param:
            options.add_free_dimension_override_by_name(dim.dim_param, value)
        elif dim.dim_value != value:
            raise ValueError("OCR 输入尺寸不匹配")
    session = ort.InferenceSession(
        model.SerializeToString(),
        options,
        providers=["DmlExecutionProvider", "CPUExecutionProvider"],
    )
    if "DmlExecutionProvider" not in session.get_providers():
        raise RuntimeError("未启用 DirectML")
    return session


def _recognizer(path, alphabet_size):
    # Keep the original probability distribution for scoring. Transfer only
    # the best character and its probability, not 18k floats for every step.
    model = onnx.load(path)
    graph = model.graph
    (output,) = graph.output
    if output.type.tensor_type.shape.dim[-1].dim_value != alphabet_size:
        raise ValueError("OCR 字典与识别模型不匹配")
    graph.node.extend(
        [
            helper.make_node(
                "ReduceMax", [output.name], ["scores"], axes=[2], keepdims=0
            ),
            helper.make_node("ArgMax", [output.name], ["indices"], axis=2, keepdims=0),
        ]
    )
    del graph.output[:]
    graph.output.extend(
        [
            helper.make_tensor_value_info("scores", TensorProto.FLOAT, [None, None]),
            helper.make_tensor_value_info("indices", TensorProto.INT64, [None, None]),
        ]
    )
    return model


def _decode(indices, scores, keys):
    # CTC blank separates consecutive occurrences of the same character.
    keep = indices != 0
    keep[1:] &= indices[1:] != indices[:-1]
    if not keep.any():
        return "", 0.0
    return "".join(keys[i] for i in indices[keep]), float(scores[keep].mean())


def _rectangles(probability, width, height):
    """DB text components for horizontal UI labels, in original pixels."""
    contours, _ = cv2.findContours(
        (probability > 0.30).astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE
    )
    sx, sy = width / probability.shape[1], height / probability.shape[0]
    boxes = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if min(w, h) < 4:
            continue
        mask = np.zeros((h, w), np.uint8)
        cv2.drawContours(mask, [contour], -1, 1, -1, offset=(-x, -y))
        score = cv2.mean(probability[y : y + h, x : x + w], mask)[0]
        if score < 0.6:
            continue
        margin = round(1.5 * (w - 1) * (h - 1) / (2 * (w + h - 2)))
        left = max(0, int((x - margin) * sx))
        right = min(width, int((x + w - 1 + margin) * sx))
        top = max(0, int((y - margin) * sy))
        bottom = min(height, int((y + h - 1 + margin) * sy))
        if right > left and bottom > top:
            boxes.append((left, top, right - left, bottom - top))
    return boxes


class BatchOCR:
    def __init__(self, folder):
        if "DmlExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("DirectML 不可用")
        self.keys = ["", *(folder / "keys.txt").read_text("utf8").splitlines(), " "]
        self.detector = _session(onnx.load(folder / "det.onnx"), (1, 3, 544, 960))
        model = _recognizer(folder / "rec.onnx", len(self.keys))
        self.sessions = {
            shape: _session(model, (shape[0], 3, 48, shape[1]))
            for shape in (_SHORT_LINE, _SHORT_BATCH, _LONG_LINE)
        }
        # Apply per-channel ImageNet normalization once per byte value.
        mean = np.array([0.485, 0.456, 0.406])
        std = np.array([0.229, 0.224, 0.225])
        self.lut = ((np.arange(256) / 255 - mean[:, None]) / std[:, None]).astype(
            np.float32
        )
        self.blob = np.empty((1, 3, 544, 960), np.float32)

    def _detect(self, data):
        small = cv2.resize(data, (960, 544))
        # Write all three planes directly to the detector's contiguous input.
        for i in range(3):
            cv2.LUT(small[:, :, i], self.lut[i], dst=self.blob[0, i])
        (probability,) = self.detector.run(None, {"x": self.blob})
        return _rectangles(probability[0, 0], data.shape[1], data.shape[0])

    def _lines(self, data, boxes, batch, width, threshold):
        if not boxes:
            return
        session = self.sessions[batch, width]
        pixels = np.empty((batch, 3, 48, width), np.float32)
        for start in range(0, len(boxes), batch):
            group = boxes[start : start + batch]
            pixels.fill(0)
            for i, (x, y, w, h) in enumerate(group):
                length = min(width, (48 * w + h - 1) // h)
                crop = cv2.resize(data[y : y + h, x : x + w], (length, 48))
                region = pixels[i, :, :, :length]
                region[:] = crop.transpose(2, 0, 1)
                region *= 1 / 127.5
                region -= 1
            scores, indices = session.run(None, {"x": pixels})
            for i, box in enumerate(group):
                text, confidence = _decode(indices[i], scores[i], self.keys)
                if text and confidence >= threshold:
                    yield OCRResult(box=list(box), score=confidence, text=text)

    def read(self, data, *, line, threshold):
        h, w = data.shape[:2]
        if line:
            if w * 48 > _LONG_LINE[1] * h:
                return None
            shape = _SHORT_LINE if w * 48 <= _SHORT_LINE[1] * h else _LONG_LINE
            return list(self._lines(data, [(0, 0, w, h)], *shape, threshold))
        if (w, h) != (1280, 720):
            return None
        boxes = self._detect(data)
        if not boxes or len(boxes) > 128:
            return None
        short, long = [], []
        for box in boxes:
            if box[2] * 48 > box[3] * _LONG_LINE[1]:
                # Delegate the intact page to Maa before doing any inference.
                return None
            (short if box[2] * 48 <= box[3] * _SHORT_BATCH[1] else long).append(box)
        hits = list(self._lines(data, short, *_SHORT_BATCH, threshold))
        hits.extend(self._lines(data, long, *_LONG_LINE, threshold))
        return sorted(hits, key=lambda hit: hit.box[0])

    @staticmethod
    def match(data, template, threshold):
        # No suppression of nearby peaks here. Delegate ambiguous peaks,
        # large searches and borderline scores to Maa's original matcher.
        h, w = template.shape[:2]
        if h > data.shape[0] or w > data.shape[1] or data.size > 3 * 256 * 256:
            return None
        scores = cv2.matchTemplate(data, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < threshold - 0.05:
            return []
        if (
            score >= threshold + 0.01
            and np.count_nonzero(scores >= threshold - 0.001) == 1
        ):
            return [TemplateMatchResult(box=[x, y, w, h], score=score)]
        return None
