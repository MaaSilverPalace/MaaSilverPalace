"""声明式托管配置模型：只保存 MSA 安装位置，其余沿用 MSA 自身配置。"""

from __future__ import annotations

from auto_mas_core import (
    ConfigCollection,
    ConfigGroup,
    ScriptEntry,
    UserEntry,
    collection,
)
from pydantic import Field


class InstallGroup(ConfigGroup):
    root: str = Field(default="", description="MSA 根目录（发布包根目录或源码目录）")


class MsaUserConfig(UserEntry):
    """账号级配置沿用宿主通用字段；任务与设备设置来自对应 MSA 数据目录。"""


class MsaConfig(ScriptEntry):
    """一个 MSA 托管脚本；只指定 MSA 根目录，其他设置读 MSA 的 user 配置。"""

    Install: InstallGroup = Field(default_factory=InstallGroup, description="MSA 设置")
    users: ConfigCollection[MsaUserConfig] = collection(MsaUserConfig)
