"""构建时写入原生启动程序的软件身份。"""

from . import __version__


_packaged_build: dict[str, object] = {}


def _set_packaged_build_identity(identity: dict[str, object]) -> None:
    """由构建生成的启动脚本在调用应用入口前注入。"""
    _packaged_build.update(identity)


def software_build_identity() -> dict[str, object]:
    return {**_packaged_build, "app_version": __version__}
