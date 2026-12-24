"""Time PNG replay or read-only game captures. No taps, ledger or OCR text output."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from msa import combat
from msa.adb import Android, DeviceError
from msa.probes import HomeMonitor
from msa.states import identify
from msa.viewport import ScreenDevice, Viewport
from msa.vision import Vision

CAPTURE_MODES = ("auto", "adb")
PLATFORMS = ("android", "pc")


def open_frame(path):
    """Read only the image file, before any viewport work."""
    with Image.open(path) as source:
        return source.convert("RGB")


def normalize(frame):
    """Apply the same viewport normalization as ScreenDevice."""
    viewport = Viewport.detect(frame)
    return viewport.image(frame) if viewport else frame


def load(path):
    return normalize(open_frame(path))


def stats(samples):
    return {
        "frames": len(samples),
        "mean_ms": round(float(np.mean(samples)), 2),
        "p50_ms": round(float(np.median(samples)), 2),
        "p95_ms": round(float(np.percentile(samples, 95)), 2),
    }


class StageTimer:
    """Split full-screen reads from single-line requests made outside them.

    ``Vision.read`` performs both its own full-screen OCR and several ROI
    reads. Everything executed inside one ``read`` belongs to ``full_read``;
    only ``recognize`` calls made between reads (combat.line and friends)
    count as ``partial_read``.
    """

    def __init__(self, vision):
        self.vision = vision
        self.read_ms = 0.0
        self.partial_ms = 0.0
        self.depth = 0
        self._read = vision.read
        self._recognize = vision.recognize
        vision.read = self.read
        vision.recognize = self.recognize

    def reset(self):
        self.read_ms = self.partial_ms = 0.0

    def read(self, image):
        if self.depth:
            return self._read(image)
        started = perf_counter()
        self.depth += 1
        try:
            return self._read(image)
        finally:
            self.depth -= 1
            self.read_ms += (perf_counter() - started) * 1000

    def recognize(self, kind, params, data):
        if self.depth:
            return self._recognize(kind, params, data)
        started = perf_counter()
        try:
            return self._recognize(kind, params, data)
        finally:
            self.partial_ms += (perf_counter() - started) * 1000

    def close(self):
        self.vision.read = self._read
        self.vision.recognize = self._recognize


def replay(vision, paths, rounds, hud):
    timer = StageTimer(vision)
    measure = (lambda frame: combat.scan(vision, frame)) if hud else vision.read
    all_times, recognized = [], []
    read_times, partial_times = [], []
    load_times, normalize_times = [], []
    try:
        # Stream in small groups so a recorded run need not fit in RAM.
        for start in range(0, len(paths), 32):
            frames = []
            for path in paths[start : start + 32]:
                before = perf_counter()
                raw = open_frame(path)
                load_times.append((perf_counter() - before) * 1000)
                before = perf_counter()
                frames.append(normalize(raw))
                normalize_times.append((perf_counter() - before) * 1000)
            for turn in range(rounds + 1):
                for frame in frames:
                    timer.reset()
                    before = perf_counter()
                    result = measure(frame)
                    elapsed = (perf_counter() - before) * 1000
                    if turn:
                        all_times.append(elapsed)
                        read_times.append(timer.read_ms)
                        partial_times.append(timer.partial_ms)
                        if hud and result is not None:
                            recognized.append(elapsed)
    finally:
        timer.close()
    return {
        "images": len(paths),
        "mode": "hud" if hud else "full",
        "all": stats(all_times),
        "recognized_hud": stats(recognized) if recognized else None,
        "stages": {
            "load": stats(load_times),
            "normalize": stats(normalize_times),
            "full_read": stats(read_times),
            "partial_read": (
                stats(partial_times) if partial_times and any(partial_times) else None
            ),
            "total": stats(all_times),
        },
    }


def live(vision, serial, rounds, *, watch=False, capture="auto"):
    raw = Android(serial)
    if not raw.info()["foreground"]:
        raise DeviceError("请先将游戏切到前台。")
    if capture not in CAPTURE_MODES:
        raise ValueError(f"未知截图方式：{capture}")
    if capture != "adb":
        raw.prefer_mumu(reuse_focus=True)
    try:
        return measure_live(
            vision, ScreenDevice(raw), rounds, watch=watch, capture=capture
        )
    finally:
        raw.close_focus_reader()


def measure_live(vision, device, rounds, *, watch, capture="auto"):
    grabs, reads, totals = [], [], []
    monitor = HomeMonitor() if watch else None
    partial_times, full_times = [], []
    states = Counter()
    sources = Counter()
    raw = getattr(device, "raw", device)
    warmup = 3
    for i in range(warmup + rounds):
        start = perf_counter()
        frame = (
            device.screenshot()
        )  # Includes both foreground checks and normalization.
        captured = perf_counter()
        if monitor:
            count = monitor.full_reads
            state = monitor.read(vision, frame)
            recognized = perf_counter()
        else:
            view = vision.read(frame)
            recognized = perf_counter()
            state = identify(view)
        end = perf_counter()
        if i >= warmup:
            grabs.append((captured - start) * 1000)
            reads.append((recognized - captured) * 1000)
            totals.append((end - start) * 1000)
            if monitor:
                times = full_times if count != monitor.full_reads else partial_times
                times.append(totals[-1])
            states[state.key] += 1
            source = getattr(raw, "_capture_source", "")
            if not source:
                source = "enhanced" if getattr(raw, "enhanced_capture", False) else "unknown"
            sources[str(source)] += 1
    return {
        "mode": "watch" if watch else "live",
        "warmup": warmup,
        "capture": stats(grabs),
        "recognition": stats(reads),
        "end_to_end": stats(totals),
        "states": states,
        "requested_capture": capture,
        "capture_sources": dict(sources),
        **(
            {
                "full_total": stats(full_times) if full_times else None,
                "partial_total": stats(partial_times) if partial_times else None,
            }
            if monitor
            else {}
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", nargs="*", type=Path)
    parser.add_argument(
        "--live", metavar="SERIAL", help="Read an already connected device"
    )
    parser.add_argument(
        "--platform",
        choices=PLATFORMS,
        default="android",
        help="Recognition platform; default keeps the original Android behavior.",
    )
    parser.add_argument(
        "--capture",
        choices=CAPTURE_MODES,
        default="auto",
        help="On --live: auto prefers MuMu enhanced capture, adb forces the ADB path.",
    )
    parser.add_argument(
        "--provider", choices=["auto", "directml", "cpu", "fast"], default="fast"
    )
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Use passive home monitoring on --live frames, without polling sleeps",
    )
    parser.add_argument(
        "--hud", action="store_true", help="Measure combat.scan on PNGs"
    )
    args = parser.parse_args()
    if args.platform == "pc" and (args.live or args.watch or args.capture != "auto"):
        parser.error("PC 使用离线回放；--live、--watch 和 --capture 仅用于 Android。")
    if args.live is not None and (not args.live or args.images or args.hud):
        parser.error("Use --live SERIAL without PNGs or --hud.")
    if args.watch and not args.live:
        parser.error("Use --watch with --live SERIAL.")
    paths = [
        png
        for arg in args.images
        for png in (sorted(arg.glob("*.png")) if arg.is_dir() else [arg])
    ]
    if not (paths or args.live) or args.rounds < 1:
        parser.error(
            "Provide PNG files or --live SERIAL and at least one measured round."
        )
    started = perf_counter()
    vision = Vision(provider=args.provider, pc=args.platform == "pc")
    startup = (perf_counter() - started) * 1000
    try:
        measurements = (
            live(
                vision,
                args.live,
                args.rounds,
                watch=args.watch,
                capture=args.capture,
            )
            if args.live
            else replay(vision, paths, args.rounds, args.hud)
        )
    except DeviceError as exc:
        parser.error(str(exc))
    print(
        json.dumps(
            {
                "platform": args.platform,
                "backend": vision.backend,
                "fallback": vision.fallback,
                "startup_ms": round(startup, 2),
                "templates": len(vision.templates),
                "rounds": args.rounds,
                **measurements,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    if args.provider == "fast" and vision.backend != "fast":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
