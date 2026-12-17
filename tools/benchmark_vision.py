"""Replay local PNG frames. No device, inputs, ledger or OCR text output."""

import argparse
import json
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from msa import combat
from msa.viewport import Viewport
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", nargs="+", type=Path)
    parser.add_argument(
        "--provider", choices=["auto", "directml", "cpu", "fast"], default="fast"
    )
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--hud", action="store_true", help="Measure combat.scan only")
    args = parser.parse_args()
    paths = [
        png
        for arg in args.images
        for png in (sorted(arg.glob("*.png")) if arg.is_dir() else [arg])
    ]
    if not paths or args.rounds < 1:
        parser.error("Provide PNG files and at least one measured round.")
    started = perf_counter()
    vision = Vision(provider=args.provider)
    startup = (perf_counter() - started) * 1000
    measure = (lambda frame: combat.scan(vision, frame)) if args.hud else vision.read
    all_times, recognized = [], []
    # Stream in small groups so a recorded run need not fit in RAM.
    for start in range(0, len(paths), 32):
        frames = [load(p) for p in paths[start : start + 32]]
        for turn in range(args.rounds + 1):
            for frame in frames:
                before = perf_counter()
                result = measure(frame)
                elapsed = (perf_counter() - before) * 1000
                if turn:
                    all_times.append(elapsed)
                    if args.hud and result is not None:
                        recognized.append(elapsed)
    print(
        json.dumps(
            {
                "backend": vision.backend,
                "fallback": vision.fallback,
                "startup_ms": round(startup, 2),
                "templates": len(vision.templates),
                "images": len(paths),
                "rounds": args.rounds,
                "mode": "hud" if args.hud else "full",
                "all": stats(all_times),
                "recognized_hud": stats(recognized) if recognized else None,
            },
            indent=2,
        )
    )
    if args.provider == "fast" and vision.backend != "fast":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
