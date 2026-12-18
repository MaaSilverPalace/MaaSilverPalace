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


def load(path):
    with Image.open(path) as source:
        frame = source.convert("RGB")
    viewport = Viewport.detect(frame)
    return viewport.image(frame) if viewport else frame


def stats(samples):
    return {
        "frames": len(samples),
        "mean_ms": round(float(np.mean(samples)), 2),
        "p50_ms": round(float(np.median(samples)), 2),
        "p95_ms": round(float(np.percentile(samples, 95)), 2),
    }


def replay(vision, paths, rounds, hud):
    measure = (lambda frame: combat.scan(vision, frame)) if hud else vision.read
    all_times, recognized = [], []
    # Stream in small groups so a recorded run need not fit in RAM.
    for start in range(0, len(paths), 32):
        frames = [load(p) for p in paths[start : start + 32]]
        for turn in range(rounds + 1):
            for frame in frames:
                before = perf_counter()
                result = measure(frame)
                elapsed = (perf_counter() - before) * 1000
                if turn:
                    all_times.append(elapsed)
                    if hud and result is not None:
                        recognized.append(elapsed)
    return {
        "images": len(paths),
        "mode": "hud" if hud else "full",
        "all": stats(all_times),
        "recognized_hud": stats(recognized) if recognized else None,
    }


def live(vision, serial, rounds, *, watch=False):
    raw = Android(serial)
    if not raw.info()["foreground"]:
        raise DeviceError("请先将游戏切到前台。")
    raw.prefer_mumu(reuse_focus=True)
    try:
        return measure_live(vision, ScreenDevice(raw), rounds, watch=watch)
    finally:
        raw.close_focus_reader()


def measure_live(vision, device, rounds, *, watch):
    grabs, reads, totals = [], [], []
    monitor = HomeMonitor() if watch else None
    partial_times, full_times = [], []
    states = Counter()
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
    return {
        "mode": "watch" if watch else "live",
        "warmup": warmup,
        "capture": stats(grabs),
        "recognition": stats(reads),
        "end_to_end": stats(totals),
        "states": states,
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
    vision = Vision(provider=args.provider)
    startup = (perf_counter() - started) * 1000
    try:
        measurements = (
            live(vision, args.live, args.rounds, watch=args.watch)
            if args.live
            else replay(vision, paths, args.rounds, args.hud)
        )
    except DeviceError as exc:
        parser.error(str(exc))
    print(
        json.dumps(
            {
                "backend": vision.backend,
                "fallback": vision.fallback,
                "startup_ms": round(startup, 2),
                "templates": len(vision.templates),
                "rounds": args.rounds,
                **measurements,
            },
            indent=2,
        )
    )
    if args.provider == "fast" and vision.backend != "fast":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
