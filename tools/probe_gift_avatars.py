"""Find Wiki avatar candidates in an Android gifting roster screenshot; no game inputs."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from msa import gift_avatars


def readout(candidates, image_size, target=None):
    def row(hit):
        result = asdict(hit)
        result["center"] = tuple(round(v * actual / base) for v, actual, base in zip(hit.center, image_size, gift_avatars.SIZE))
        result["score"] = round(hit.score, 4)
        return result

    matches = [hit for hit in candidates if hit.character == target]
    return {"candidates": [row(hit) for hit in candidates],
            "target": target,
            "target_candidate": row(matches[0]) if len(matches) == 1 else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("collection", type=Path, help="local Wiki avatar collection")
    parser.add_argument("screenshot", type=Path, help="Android screenshot already on the character list")
    parser.add_argument("--layout", choices=gift_avatars.COLUMNS, default="profile")
    parser.add_argument("--target", help="Wiki character name to locate")
    args = parser.parse_args()
    with Image.open(args.screenshot, formats=["PNG", "JPEG"]) as image:
        candidates = gift_avatars.locate(image, list(gift_avatars.load_avatars(args.collection)), args.layout)
        print(json.dumps(readout(candidates, image.size, args.target), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
