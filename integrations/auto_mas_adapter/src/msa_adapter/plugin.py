"""注册 MSA 专项脚本类型。"""

from __future__ import annotations

from auto_mas_core import ScriptAdapterPlugin, ScriptTypeDecl, TaskMode

from .config import MsaConfig, MsaUserConfig
from .worker import MsaExpander


class MsaAdapterPlugin(ScriptAdapterPlugin):
    script_type_key = "MSA"
    decl = ScriptTypeDecl(
        script_type=MsaConfig,
        user_type=MsaUserConfig,
        expander_class=MsaExpander,
        supported_modes=(TaskMode.AUTO_PROXY,),
    )
