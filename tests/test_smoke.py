"""プロジェクト基盤のスモークテスト。"""

import importlib


def test_package_is_importable() -> None:
    briefbot = importlib.import_module("briefbot")

    assert isinstance(briefbot.__version__, str)
    assert briefbot.__version__


def test_main_module_is_importable() -> None:
    importlib.import_module("briefbot.__main__")
