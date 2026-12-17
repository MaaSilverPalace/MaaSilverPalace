"""PyInstaller runtime hook used only by the opt-in DirectML build."""

import os

os.environ.setdefault("MSA_VISION_EP", "fast")
