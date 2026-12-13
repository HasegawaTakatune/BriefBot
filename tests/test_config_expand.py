"""config.expand_feeds（追跡対象からの自動フィード展開）のテスト。"""

import copy
from typing import Any
from urllib.parse import urlsplit

from briefbot.config import expand_feeds, load_config
from briefbot.models import FeedSource
from tests.conftest import BASE_FEEDS, BASE_SETTINGS, BASE_TOPICS, ConfigWriter


def settings_with_community(enabled: bool) -> dict[str, Any]:
    settings = copy.deepcopy(BASE_SETTINGS)
    settings["community_feeds"] = {"enabled": enabled}
    return settings


def by_url(feeds: list[FeedSource]) -> dict[str, FeedSource]:
    return {str(f.url): f for f in feeds}


class TestExpandFeeds:
    def test_includes_enabled_feeds_from_feeds_yaml(self, write_config: ConfigWriter) -> None:
        feeds = by_url(expand_feeds(load_config(write_config(topics={"topics": []}))))

        assert set(feeds) == {"https://jvn.jp/rss/jvn.rdf", "https://feed.infoq.com/"}
        jvn = feeds["https://jvn.jp/rss/jvn.rdf"]
        assert (jvn.name, jvn.genre, jvn.origin) == ("JVN", "it-security", "feed")
        assert feeds["https://feed.infoq.com/"].genre == "auto"

    def test_excludes_disabled_feeds(self, write_config: ConfigWriter) -> None:
        feeds_yaml = copy.deepcopy(BASE_FEEDS)
        feeds_yaml["feeds"][0]["enabled"] = False

        feeds = expand_feeds(load_config(write_config(feeds=feeds_yaml, topics={"topics": []})))

        assert [f.name for f in feeds] == ["InfoQ"]

    def test_topic_feeds_are_fixed_to_lang_framework(self, write_config: ConfigWriter) -> None:
        feeds = by_url(expand_feeds(load_config(write_config())))

        topic_feed = feeds["https://laravel-news.com/feed"]
        assert topic_feed.genre == "lang-framework"
        assert topic_feed.origin == "topic"
        assert "Laravel" in topic_feed.name

    def test_github_repo_becomes_releases_atom(self, write_config: ConfigWriter) -> None:
        feeds = by_url(expand_feeds(load_config(write_config())))

        github = feeds["https://github.com/laravel/framework/releases.atom"]
        assert github.genre == "lang-framework"
        assert github.origin == "github"
        assert "Laravel" in github.name

    def test_community_feeds_are_skipped_when_disabled(self, write_config: ConfigWriter) -> None:
        config = load_config(write_config(settings=settings_with_community(False)))

        feeds = expand_feeds(config)

        assert all(f.origin != "community" for f in feeds)
        community_hosts = {"zenn.dev", "qiita.com"}
        assert not any(urlsplit(str(f.url)).hostname in community_hosts for f in feeds)

    def test_community_feeds_are_added_when_enabled(self, write_config: ConfigWriter) -> None:
        config = load_config(write_config(settings=settings_with_community(True)))

        feeds = by_url(expand_feeds(config))

        zenn = feeds["https://zenn.dev/topics/laravel/feed"]
        qiita = feeds["https://qiita.com/tags/laravel/feed"]
        for feed in (zenn, qiita):
            assert feed.genre == "lang-framework"
            assert feed.origin == "community"
        assert "Zenn" in zenn.name
        assert "Qiita" in qiita.name

    def test_community_feed_tag_with_dot(self, write_config: ConfigWriter) -> None:
        topics = {"topics": [{"name": "Vue", "keywords": ["Vue"], "qiita": "vue.js"}]}
        config = load_config(write_config(settings=settings_with_community(True), topics=topics))

        urls = {str(f.url) for f in expand_feeds(config)}

        assert "https://qiita.com/tags/vue.js/feed" in urls

    def test_disabled_topic_generates_nothing(self, write_config: ConfigWriter) -> None:
        topics = copy.deepcopy(BASE_TOPICS)
        topics["topics"][0]["enabled"] = False
        config = load_config(write_config(settings=settings_with_community(True), topics=topics))

        feeds = expand_feeds(config)

        assert all(f.origin == "feed" for f in feeds)
        assert len(feeds) == 2

    def test_topic_without_optional_sources(self, write_config: ConfigWriter) -> None:
        topics = {"topics": [{"name": "Python", "keywords": ["Python"]}]}
        config = load_config(write_config(settings=settings_with_community(True), topics=topics))

        assert all(f.origin == "feed" for f in expand_feeds(config))

    def test_same_url_is_merged_into_one(self, write_config: ConfigWriter) -> None:
        topics = {
            "topics": [
                {"name": "A", "feeds": ["https://example.com/feed"], "github": "org/repo"},
                {"name": "B", "feeds": ["https://example.com/feed"], "github": "org/repo"},
            ]
        }

        feeds = expand_feeds(load_config(write_config(topics=topics)))
        urls = [str(f.url) for f in feeds]

        assert urls.count("https://example.com/feed") == 1
        assert urls.count("https://github.com/org/repo/releases.atom") == 1
        assert by_url(feeds)["https://example.com/feed"].name.startswith("A")

    def test_fixed_genre_wins_over_auto_on_merge(self, write_config: ConfigWriter) -> None:
        feeds_yaml = {
            "feeds": [
                {"name": "Laravel News", "url": "https://laravel-news.com/feed", "genre": "auto"}
            ]
        }

        feeds = by_url(expand_feeds(load_config(write_config(feeds=feeds_yaml))))

        assert feeds["https://laravel-news.com/feed"].genre == "lang-framework"

    def test_fixed_genre_from_feeds_yaml_is_kept_on_merge(self, write_config: ConfigWriter) -> None:
        feeds_yaml = {
            "feeds": [
                {
                    "name": "Laravel News",
                    "url": "https://laravel-news.com/feed",
                    "genre": "it-security",
                }
            ]
        }

        feeds = by_url(expand_feeds(load_config(write_config(feeds=feeds_yaml))))

        merged = feeds["https://laravel-news.com/feed"]
        assert (merged.name, merged.genre, merged.origin) == ("Laravel News", "it-security", "feed")

    def test_order_is_feeds_then_topics(self, write_config: ConfigWriter) -> None:
        config = load_config(write_config(settings=settings_with_community(True)))

        origins = [f.origin for f in expand_feeds(config)]

        assert origins == ["feed", "feed", "topic", "github", "community", "community"]
