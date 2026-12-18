"""MaaFramework 6.0.0 Pipeline orchestration package for MSA."""

from __future__ import annotations

from . import (
    handlers_activity,
    handlers_battle,
    handlers_daily,
    handlers_enter,
    handlers_tools,
    handlers_warrant,
)
from .actions import CallbackRegistry, run_subgraph
from .context import FrameCache, PipelineSession, Stopped, is_stopped
from .routes import (
    PIPELINE_DIR,
    compile_request,
    load_pipeline_graph,
    reachable_nodes,
    validate_pipeline_graph,
)
from .runtime import build_base_registry, execute_graph, request_stop, run_pipeline

# Domain handler modules are statically imported above for PyInstaller bundling.
_DOMAIN_REGISTRARS = (
    handlers_enter.register,
    handlers_daily.register,
    handlers_warrant.register,
    handlers_battle.register,
    handlers_tools.register,
    handlers_activity.register,
)
_DEFAULT_REGISTRY: CallbackRegistry | None = None


def build_default_registry() -> CallbackRegistry:
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None:
        registry = build_base_registry()
        for registrar in _DOMAIN_REGISTRARS:
            registrar(registry)
        _DEFAULT_REGISTRY = registry
    return _DEFAULT_REGISTRY


__all__ = [
    "PIPELINE_DIR",
    "CallbackRegistry",
    "FrameCache",
    "PipelineSession",
    "Stopped",
    "build_default_registry",
    "compile_request",
    "execute_graph",
    "is_stopped",
    "load_pipeline_graph",
    "reachable_nodes",
    "request_stop",
    "run_pipeline",
    "run_subgraph",
    "validate_pipeline_graph",
]
