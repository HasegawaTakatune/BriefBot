"""共通フィクスチャ。"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

ConfigWriter = Callable[..., Path]

BASE_SETTINGS: dict[str, Any] = {
    "timezone": "Asia/Tokyo",
    "window_hours": 12,
    "fetch": {"timeout_seconds": 15, "concurrency": 10},
    "gemini": {
        "model": "gemini-2.5-flash",
        "temperature": 0.2,
        "batch_size": 40,
        "min_interval_seconds": 6,
        "max_retries": 4,
        "rescore_wait_seconds": 0,  # 失敗したバッチの再送前にテストで待たない
    },
    "selection": {"threshold": 4, "max_items": 10},
    "summary_max_chars": 200,
    "community_feeds": {"enabled": False},
}

BASE_GENRES: dict[str, Any] = {
    "genres": [
        {
            "id": "it-security",
            "name": "IT・ITエンジニア・脆弱性",
            "description": "IT 業界・セキュリティ",
            "webhook_env": "DISCORD_WEBHOOK_IT_SECURITY",
        },
        {
            "id": "lang-framework",
            "name": "言語・フレームワーク",
            "description": "言語・フレームワーク",
            "webhook_env": "DISCORD_WEBHOOK_LANG_FRAMEWORK",
        },
        {
            "id": "economy",
            "name": "経済",
            "description": "経済",
            "webhook_env": "DISCORD_WEBHOOK_ECONOMY",
            "selection": {"max_items": 8},
        },
        {
            "id": "society",
            "name": "政治・国内・国際",
            "description": "政治・社会・国際",
            "webhook_env": "DISCORD_WEBHOOK_SOCIETY",
        },
    ]
}

BASE_FEEDS: dict[str, Any] = {
    "feeds": [
        {"name": "JVN", "url": "https://jvn.jp/rss/jvn.rdf", "genre": "it-security"},
        {"name": "InfoQ", "url": "https://feed.infoq.com/", "genre": "auto"},
    ]
}

BASE_TOPICS: dict[str, Any] = {
    "topics": [
        {
            "name": "Laravel",
            "keywords": ["Laravel", "Eloquent"],
            "feeds": ["https://laravel-news.com/feed"],
            "github": "laravel/framework",
            "zenn": "laravel",
            "qiita": "laravel",
        }
    ]
}


def _write(path: Path, data: Any) -> None:
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


@pytest.fixture
def write_config(tmp_path: Path) -> ConfigWriter:
    """一時ディレクトリに 4 つの設定ファイルを書き出す。引数で各ファイルの内容を差し替えられる。"""

    def _writer(
        *,
        settings: Any = None,
        genres: Any = None,
        feeds: Any = None,
        topics: Any = None,
    ) -> Path:
        config_dir = tmp_path / "config"
        config_dir.mkdir(exist_ok=True)
        _write(config_dir / "settings.yaml", BASE_SETTINGS if settings is None else settings)
        _write(config_dir / "genres.yaml", BASE_GENRES if genres is None else genres)
        _write(config_dir / "feeds.yaml", BASE_FEEDS if feeds is None else feeds)
        _write(config_dir / "topics.yaml", BASE_TOPICS if topics is None else topics)
        return config_dir

    return _writer
