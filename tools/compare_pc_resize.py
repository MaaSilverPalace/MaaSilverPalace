"""Compare PC 1080p -> 720p resampling paths on raw screenshots (P1 item 3).

For every raw 1920x1080 RGB screenshot both normalizations are run through the
same PC Vision instance:

* ``lanczos``: the production ``Viewport.image`` path.
* ``area``: the existing ``ScreenDevice.screenshot(fast_pc=True)`` OpenCV path.

The tool only reads images and reports whether the resulting View fields,
coordinates and input-related state are identical. It never sends input.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections import defaultdict
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from msa.states import identify
from msa.viewport import BASE, Viewport
from msa.vision import Vision

CONTROL_KEYS = (
    "menu",
    "close",
    "mail",
    "events",
    "home_anchor",
    "bag",
    "warrant_book",
    "warrant_log",
    "battle_exit",
    "battle_attack",
    "start",
)


def _stats(values):
    if not values:
        return None
    data = np.asarray(values, dtype=float)
    return {
        "frames": len(values),
        "mean_ms": round(float(data.mean()), 2),
        "p50_ms": round(float(np.median(data)), 2),
        "p95_ms": round(float(np.percentile(data, 95)), 2),
    }


def _signature(view):
    state = identify(view)
    return {
        "state": [state.key, state.mode],
        "scene": view.scene,
        "dark": view.dark,
        "transition": view.transition,
        "guard": bool(view.guard),
        "hits": sorted(
            (h.text, h.icon, tuple(int(n) for n in h.box), round(float(h.score), 3))
            for h in view.hits
        ),
        "controls": {
            key: (None if view.single(key) is None else True) for key in CONTROL_KEYS
        },
    }


def _hit_scores(hits):
    grouped = defaultdict(list)
    for text, icon, box, score in hits:
        grouped[(text, icon, box)].append(score)
    return {key: sorted(values) for key, values in grouped.items()}


def compare(images, *, provider="fast"):
    vision = Vision(provider=provider, pc=True)
    report = {
        "provider": vision.backend,
        "fallback": vision.fallback,
        "frames": 0,
        "skipped": [],
        "identical": 0,
        "different": 0,
        "difference_fields": Counter(),
        "differences": [],
        "resize_ms": {"lanczos": [], "area": []},
        "read_ms": {"lanczos": [], "area": []},
    }
    try:
        for path in images:
            with Image.open(path) as source:
                raw = source.convert("RGB")
            viewport = Viewport.detect(raw)
            if raw.size != (1920, 1080) or viewport is None:
                report["skipped"].append(str(path))
                continue
            started = perf_counter()
            lanczos = viewport.image(raw)
            report["resize_ms"]["lanczos"].append((perf_counter() - started) * 1000)
            started = perf_counter()
            area = Image.fromarray(
                cv2.resize(np.asarray(raw), BASE, interpolation=cv2.INTER_AREA)
            )
            area.info["msa_content_height"] = viewport.height
            report["resize_ms"]["area"].append((perf_counter() - started) * 1000)
            started = perf_counter()
            first = vision.read(lanczos)
            report["read_ms"]["lanczos"].append((perf_counter() - started) * 1000)
            started = perf_counter()
            second = vision.read(area)
            report["read_ms"]["area"].append((perf_counter() - started) * 1000)
            report["frames"] += 1
            left, right = _signature(first), _signature(second)
            fields = [
                key
                for key in ("state", "scene", "dark", "transition", "guard", "controls")
                if left[key] != right[key]
            ]
            left_textbox = sorted((t, i, b) for t, i, b, _ in left["hits"])
            right_textbox = sorted((t, i, b) for t, i, b, _ in right["hits"])
            textbox_changed = left_textbox != right_textbox
            score_max_delta = 0.0
            score_changed = 0
            if not textbox_changed:
                left_groups, right_groups = (
                    _hit_scores(left["hits"]),
                    _hit_scores(right["hits"]),
                )
                for key, first_scores in left_groups.items():
                    for a, b in zip(first_scores, right_groups[key], strict=True):
                        delta = abs(a - b)
                        score_max_delta = max(score_max_delta, delta)
                        score_changed += int(delta > 0)
                if score_changed:
                    fields.append("hits.score")
            else:
                fields.append("hits.text_box")
            if not fields:
                report["identical"] += 1
                continue
            report["different"] += 1
            report["difference_fields"].update(fields)
            entry = {
                "image": str(path),
                "fields": fields,
                "state": {"lanczos": left["state"], "area": right["state"]},
                "scene": {"lanczos": left["scene"], "area": right["scene"]},
                "score_max_delta": round(score_max_delta, 6),
                "score_changed": score_changed,
            }
            if textbox_changed:
                only_left = [h for h in left_textbox if h not in right_textbox]
                only_right = [h for h in right_textbox if h not in left_textbox]
                entry["hits"] = {
                    "lanczos_only": len(only_left),
                    "area_only": len(only_right),
                    "sample": {
                        "lanczos_only": [list(h) for h in only_left[:3]],
                        "area_only": [list(h) for h in only_right[:3]],
                    },
                }
            controls = [
                key for key in CONTROL_KEYS if left["controls"][key] != right["controls"][key]
            ]
            if controls:
                entry["controls"] = controls
            report["differences"].append(entry)
    finally:
        vision.tasker.post_stop()
    return {
        **{k: v for k, v in report.items() if k not in {"resize_ms", "read_ms", "difference_fields"}},
        "difference_fields": dict(report["difference_fields"]),
        "resize_ms": {k: _stats(v) for k, v in report["resize_ms"].items()},
        "read_ms": {k: _stats(v) for k, v in report["read_ms"].items()},
    }


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", nargs="+", type=Path)
    parser.add_argument(
        "--provider", choices=["auto", "directml", "cpu", "fast"], default="fast"
    )
    parser.add_argument("--out", type=Path, help="Optional JSON output path")
    args = parser.parse_args()
    paths = [
        png
        for arg in args.images
        for png in (sorted(arg.glob("*.png")) if arg.is_dir() else [arg])
    ]
    result = compare(paths, provider=args.provider)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    if args.provider == "fast" and result["provider"] != "fast":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
