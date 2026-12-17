"""MuMu's lossless screenshot extension, bound to the selected local ADB instance."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image


def instance_index(instances, serial: str) -> int | None:
    if not isinstance(instances, dict):
        return None
    matches = [
        entry.get("index", name)
        for name, entry in instances.items()
        if isinstance(entry, dict)
        and entry.get("is_android_started")
        and f"127.0.0.1:{entry.get('adb_port')}" == serial
    ]
    if len(matches) != 1 or not str(matches[0]).isdecimal():
        return None
    return int(matches[0])


def connect_mumu(root: Path, adb: str, serial: str, execute):
    # Only load the vendor SDK from the installed MuMu path. No arbitrary
    # library paths in task settings. Never choose an instance by list order.
    manager = root / "MuMuManager.exe"
    lib = root / "sdk" / "external_renderer_ipc.dll"
    if not serial.startswith("127.0.0.1:") or not (lib.is_file() and manager.is_file()):
        return None
    instances = json.loads(execute([str(manager), "info", "-v", "all"], timeout=5))
    index = instance_index(instances, serial)
    if index is None:
        return None

    from maa.controller import AdbController
    from maa.define import MaaAdbInputMethodEnum, MaaAdbScreencapMethodEnum

    config = {
        "extras": {
            "mumu": {
                "enable": True,
                "index": index,
                "path": str(root.parent),
                "lib": str(lib),
            }
        }
    }
    controller = AdbController(
        adb,
        serial,
        MaaAdbScreencapMethodEnum.EmulatorExtras,
        MaaAdbInputMethodEnum.AdbShell,
        config=config,
    )
    if (
        not controller.set_screenshot_use_raw_size(True)
        or not controller.post_connection().wait().succeeded
    ):
        return None

    def read():
        import numpy as np

        job = controller.post_screencap().wait()
        if not job.succeeded:
            raise RuntimeError("MuMu 增强截图失败")
        image = job.get()
        if image is None or image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("增强截图尺寸不匹配")
        bgr = np.ascontiguousarray(image, dtype=np.uint8)
        frame = Image.frombytes("RGB", (bgr.shape[1], bgr.shape[0]), bgr, "raw", "BGR")
        frame.info["msa_bgr"] = bgr
        return frame

    return read
