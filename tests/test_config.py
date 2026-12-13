"""config.py（設定の読み込み・検証）のテスト。"""

import copy
from pathlib import Path
from typing import Any

import pytest

from briefbot.config import AppConfig, ConfigError, SelectionRule, load_config
from tests.conftest import BASE_FEEDS, BASE_GENRES, BASE_SETTINGS, BASE_TOPICS, ConfigWriter


def deep(data: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(data)


def assert_config_error(config_dir: Path, *fragments: str) -> ConfigError:
    with pytest.raises(ConfigError) as exc_info:
        load_config(config_dir)
    message = str(exc_info.value)
    for fragment in fragments:
        assert fragment in message, f"{fragment!r} not in {message!r}"
    return exc_info.value


class TestLoadConfigValid:
    def test_loads_all_files(self, write_config: ConfigWriter) -> None:
        config = load_config(write_config())

        assert isinstance(config, AppConfig)
        assert config.settings.window_hours == 12
        assert config.settings.gemini.model == "gemini-2.5-flash"
        assert config.settings.gemini.batch_size == 40
        assert config.settings.community_feeds.enabled is False
        assert [g.id for g in config.genres] == [
            "it-security",
            "lang-framework",
            "economy",
            "society",
        ]
        assert [f.name for f in config.feeds] == ["JVN", "InfoQ"]
        assert config.feeds[0].enabled is True
        assert config.topics[0].name == "Laravel"
        assert config.topics[0].github == "laravel/framework"
        assert config.topics[0].enabled is True

    def test_settings_defaults_apply_when_omitted(self, write_config: ConfigWriter) -> None:
        config = load_config(write_config(settings={}))

        assert config.settings.window_hours == 12
        assert config.settings.selection == SelectionRule(threshold=4, max_items=10)
        assert config.settings.summary_max_chars == 200
        assert config.settings.community_feeds.enabled is False
        assert config.settings.history.path == ".briefbot/history.json"
        assert config.settings.history.retention_hours == 24

    def test_history_settings(self, write_config: ConfigWriter) -> None:
        settings = {"history": {"path": "state/h.json", "retention_hours": 36}}

        history = load_config(write_config(settings=settings)).settings.history

        assert (history.path, history.retention_hours) == ("state/h.json", 36)

    @pytest.mark.parametrize("history", [{"retention_hours": 0}, {"path": ""}, {"unknown": 1}])
    def test_invalid_history_settings(self, write_config: ConfigWriter, history: object) -> None:
        with pytest.raises(ConfigError) as exc_info:
            load_config(write_config(settings={"history": history}))

        assert any("history" in p for p in exc_info.value.problems)

    def test_optional_topic_fields(self, write_config: ConfigWriter) -> None:
        topics = {"topics": [{"name": "Python", "keywords": ["Python"]}]}

        topic = load_config(write_config(topics=topics)).topics[0]

        assert topic.feeds == []
        assert topic.github is None
        assert topic.zenn is None
        assert topic.qiita is None

    def test_topic_can_have_multiple_feeds(self, write_config: ConfigWriter) -> None:
        topics = deep(BASE_TOPICS)
        topics["topics"][0]["feeds"].append("https://blog.laravel.com/feed")

        topic = load_config(write_config(topics=topics)).topics[0]

        assert [str(u) for u in topic.feeds] == [
            "https://laravel-news.com/feed",
            "https://blog.laravel.com/feed",
        ]

    def test_genre_lookup(self, write_config: ConfigWriter) -> None:
        config = load_config(write_config())

        assert config.genre("economy").webhook_env == "DISCORD_WEBHOOK_ECONOMY"


class TestSelectionRules:
    def test_genre_override_is_merged_with_defaults(self, write_config: ConfigWriter) -> None:
        rules = load_config(write_config()).selection_rules()

        assert rules["economy"] == SelectionRule(threshold=4, max_items=8)
        assert rules["it-security"] == SelectionRule(threshold=4, max_items=10)

    def test_threshold_override(self, write_config: ConfigWriter) -> None:
        genres = deep(BASE_GENRES)
        genres["genres"][3]["selection"] = {"threshold": 5}

        rules = load_config(write_config(genres=genres)).selection_rules()

        assert rules["society"] == SelectionRule(threshold=5, max_items=10)

    def test_rules_cover_all_defined_genres(self, write_config: ConfigWriter) -> None:
        rules = load_config(write_config()).selection_rules()

        assert set(rules) == {"it-security", "lang-framework", "economy", "society"}


class TestLoadConfigInvalid:
    def test_missing_file(self, write_config: ConfigWriter) -> None:
        config_dir = write_config()
        (config_dir / "feeds.yaml").unlink()

        assert_config_error(config_dir, "feeds.yaml")

    def test_yaml_syntax_error(self, write_config: ConfigWriter) -> None:
        config_dir = write_config()
        (config_dir / "topics.yaml").write_text("topics: [unclosed\n", encoding="utf-8")

        assert_config_error(config_dir, "topics.yaml")

    def test_missing_required_feed_field(self, write_config: ConfigWriter) -> None:
        feeds = deep(BASE_FEEDS)
        del feeds["feeds"][1]["url"]

        assert_config_error(write_config(feeds=feeds), "feeds.yaml", "feeds.1.url")

    def test_missing_top_level_key(self, write_config: ConfigWriter) -> None:
        assert_config_error(write_config(genres={}), "genres.yaml", "genres")

    def test_unknown_genre_id_in_feed(self, write_config: ConfigWriter) -> None:
        feeds = deep(BASE_FEEDS)
        feeds["feeds"][0]["genre"] = "entertainment"

        assert_config_error(write_config(feeds=feeds), "feeds.yaml", "feeds.0.genre")

    def test_feed_references_genre_not_defined_in_genres_yaml(
        self, write_config: ConfigWriter
    ) -> None:
        genres = deep(BASE_GENRES)
        genres["genres"] = [g for g in genres["genres"] if g["id"] != "it-security"]

        assert_config_error(
            write_config(genres=genres), "feeds.yaml", "feeds.0.genre", "it-security"
        )

    def test_topics_require_lang_framework_genre(self, write_config: ConfigWriter) -> None:
        genres = deep(BASE_GENRES)
        genres["genres"] = [g for g in genres["genres"] if g["id"] != "lang-framework"]

        assert_config_error(write_config(genres=genres), "topics.yaml", "lang-framework")

    def test_unknown_genre_id_in_genres_yaml(self, write_config: ConfigWriter) -> None:
        genres = deep(BASE_GENRES)
        genres["genres"][0]["id"] = "sports"

        assert_config_error(write_config(genres=genres), "genres.yaml", "genres.0.id")

    def test_invalid_feed_url(self, write_config: ConfigWriter) -> None:
        feeds = deep(BASE_FEEDS)
        feeds["feeds"][1]["url"] = "feed.infoq.com"

        assert_config_error(write_config(feeds=feeds), "feeds.yaml", "feeds.1.url")

    def test_invalid_topic_feed_url(self, write_config: ConfigWriter) -> None:
        topics = deep(BASE_TOPICS)
        topics["topics"][0]["feeds"] = ["ftp://example.com/feed"]

        assert_config_error(write_config(topics=topics), "topics.yaml", "topics.0.feeds.0")

    @pytest.mark.parametrize(
        "github",
        ["laravel", "laravel/framework/extra", "https://github.com/laravel/framework", "a b/c"],
    )
    def test_invalid_github_repo_format(self, write_config: ConfigWriter, github: str) -> None:
        topics = deep(BASE_TOPICS)
        topics["topics"][0]["github"] = github

        assert_config_error(write_config(topics=topics), "topics.yaml", "topics.0.github")

    def test_duplicate_feed_name(self, write_config: ConfigWriter) -> None:
        feeds = deep(BASE_FEEDS)
        feeds["feeds"][1]["name"] = "JVN"

        assert_config_error(write_config(feeds=feeds), "feeds.yaml", "feeds.1.name", "JVN")

    def test_duplicate_topic_name(self, write_config: ConfigWriter) -> None:
        topics = deep(BASE_TOPICS)
        topics["topics"].append({"name": "Laravel", "keywords": ["Laravel"]})

        assert_config_error(write_config(topics=topics), "topics.yaml", "topics.1.name")

    def test_duplicate_genre_id(self, write_config: ConfigWriter) -> None:
        genres = deep(BASE_GENRES)
        genres["genres"][1]["id"] = "it-security"

        assert_config_error(write_config(genres=genres), "genres.yaml", "genres.1.id")

    def test_unknown_field_is_rejected(self, write_config: ConfigWriter) -> None:
        feeds = deep(BASE_FEEDS)
        feeds["feeds"][0]["enable"] = False

        assert_config_error(write_config(feeds=feeds), "feeds.yaml", "feeds.0.enable")

    def test_invalid_settings_value(self, write_config: ConfigWriter) -> None:
        settings = deep(BASE_SETTINGS)
        settings["selection"]["threshold"] = 6

        assert_config_error(write_config(settings=settings), "settings.yaml", "selection.threshold")

    def test_invalid_genre_selection_override(self, write_config: ConfigWriter) -> None:
        genres = deep(BASE_GENRES)
        genres["genres"][2]["selection"] = {"max_items": 0}

        assert_config_error(
            write_config(genres=genres), "genres.yaml", "genres.2.selection.max_items"
        )

    def test_invalid_webhook_env_name(self, write_config: ConfigWriter) -> None:
        genres = deep(BASE_GENRES)
        genres["genres"][0]["webhook_env"] = "https://discord.com/api/webhooks/1/x"

        assert_config_error(write_config(genres=genres), "genres.yaml", "genres.0.webhook_env")

    def test_reports_multiple_problems_at_once(self, write_config: ConfigWriter) -> None:
        feeds = deep(BASE_FEEDS)
        feeds["feeds"][0]["url"] = "invalid"
        topics = deep(BASE_TOPICS)
        topics["topics"][0]["github"] = "invalid"

        error = assert_config_error(
            write_config(feeds=feeds, topics=topics), "feeds.0.url", "topics.0.github"
        )
        assert len(error.problems) >= 2
