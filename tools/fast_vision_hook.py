"""Prefer DirectML in the packaged app while respecting an explicit override."""

import os

os.environ.setdefault("MSA_VISION_EP", "fast")
