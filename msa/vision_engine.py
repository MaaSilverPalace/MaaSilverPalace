"""MaaFramework engine construction for the vision pipeline."""

from __future__ import annotations

import os
from pathlib import Path

from .vision_data import ASSETS


def _provider_candidates(preference: str | None = None) -> list[tuple[str, str]]:
    mode = (preference or os.getenv("MSA_VISION_EP", "auto")).strip().lower()
    if mode == "cpu":
        return [("cpu", "use_cpu")]
    if mode == "directml":
        return [("directml", "use_directml"), ("cpu", "use_cpu")]
    if os.name == "nt":
        return [
            ("auto", "use_auto_ep"),
            ("directml", "use_directml"),
            ("cpu", "use_cpu"),
        ]
    return [("auto", "use_auto_ep"), ("cpu", "use_cpu")]


def _load_resource(resource_factory, bundle: Path, preference: str | None = None):
    for name, method_name in _provider_candidates(preference):
        resource = resource_factory()
        setter = getattr(resource, method_name, None)
        if not callable(setter):
            continue
        try:
            if not setter():
                continue
            if resource.post_bundle(bundle).wait().succeeded:
                return resource, name
        except Exception:
            if name == "cpu":
                raise
    raise RuntimeError("OCR 模型加载失败，请检查 assets/resource。")


def build_engine(provider):
    from maa.controller import CustomController
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker

    class ReadOnly(CustomController):
        def connect(self):
            return True

        def request_uuid(self):
            return "MSA-Image"

        def screencap(self):
            raise RuntimeError("请传入待识别画面")

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_on_error(False)
    resource, selected = _load_resource(Resource, ASSETS / "resource", provider)
    controller = ReadOnly()
    tasker = Tasker()
    if not controller.post_connection().wait().succeeded or not tasker.bind(
        resource, controller
    ):
        raise RuntimeError("MaaFramework 图像控制器初始化失败。")
    return tasker, resource, selected
