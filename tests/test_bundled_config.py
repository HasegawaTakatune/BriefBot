"""リポジトリ同梱の config/ のテスト。"""

from pathlib import Path

import pytest

from briefbot.config import AppConfig, GeminiSettings, expand_feeds, load_config

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"

EXPECTED_FEEDS: dict[str, str] = {
    # it-security
    "https://rss.itmedia.co.jp/rss/2.0/news_bursts.xml": "it-security",
    "https://www.publickey1.jp/atom.xml": "it-security",
    "https://gihyo.jp/feed/rss2": "it-security",
    "https://b.hatena.ne.jp/hotentry/it.rss": "it-security",
    "https://jvn.jp/rss/jvn.rdf": "it-security",
    "https://www.jpcert.or.jp/rss/jpcert.rdf": "it-security",
    "https://www.security-next.com/feed": "it-security",
    # it-security（AI 企業の発表）
    "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml": (
        "it-security"
    ),
    "https://openai.com/news/rss.xml": "it-security",
    "https://deepmind.google/blog/rss.xml": "it-security",
    "https://blog.google/technology/ai/rss/": "it-security",
    # 総合フィード
    "https://feed.infoq.com/": "auto",
    "https://hnrss.org/frontpage?points=200": "auto",
    "https://dev.to/feed": "auto",
    "https://github.blog/feed/": "auto",
    "https://github.blog/changelog/feed/": "auto",
    "https://blog.jetbrains.com/feed/": "auto",
    # economy
    "https://www.nhk.or.jp/rss/news/cat5.xml": "economy",
    "https://news.yahoo.co.jp/rss/topics/business.xml": "economy",
    # society
    "https://www.nhk.or.jp/rss/news/cat4.xml": "society",
    "https://www.nhk.or.jp/rss/news/cat1.xml": "society",
    "https://www.nhk.or.jp/rss/news/cat6.xml": "society",
    "https://feeds.bbci.co.uk/japanese/rss.xml": "society",
    "https://news.yahoo.co.jp/rss/topics/domestic.xml": "society",
    "https://news.yahoo.co.jp/rss/topics/world.xml": "society",
}

# (名前, 公式フィード, GitHub, Zenn, Qiita)
EXPECTED_TOPICS: list[tuple[str, list[str], str | None, str, str]] = [
    ("Laravel", ["https://laravel-news.com/feed"], "laravel/framework", "laravel", "laravel"),
    ("Python", ["https://blog.python.org/feeds/posts/default"], None, "python", "python"),
    (
        "TypeScript",
        ["https://devblogs.microsoft.com/typescript/feed/"],
        "microsoft/TypeScript",
        "typescript",
        "typescript",
    ),
    ("Vue", ["https://blog.vuejs.org/feed.rss"], "vuejs/core", "vue", "vue.js"),
    ("Nuxt", ["https://nuxt.com/blog/rss.xml"], "nuxt/nuxt", "nuxt", "nuxt"),
    ("PHP", ["https://www.php.net/feed.atom"], None, "php", "php"),
    ("Rust", ["https://blog.rust-lang.org/feed.xml"], "rust-lang/rust", "rust", "rust"),
    (
        "JavaScript",
        ["https://nodejs.org/en/feed/blog.xml", "https://v8.dev/blog.atom"],
        None,
        "javascript",
        "javascript",
    ),
    ("Next.js", ["https://nextjs.org/feed.xml"], None, "nextjs", "next.js"),
    ("Go", ["https://go.dev/blog/feed.atom"], None, "go", "go"),
    ("Unity", ["https://unity.com/blog/rss"], None, "unity", "unity"),
    ("C#", ["https://devblogs.microsoft.com/dotnet/feed/"], None, "csharp", "csharp"),
    ("C++", ["https://isocpp.org/blog/rss"], None, "cpp", "cpp"),
    ("C", ["https://blog.llvm.org/index.xml"], None, "c", "c"),
    ("Linux", ["https://www.phoronix.com/rss.php"], None, "linux", "linux"),
    (
        "Raspberry Pi",
        ["https://www.raspberrypi.com/news/feed/"],
        None,
        "raspberrypi",
        "raspberrypi",
    ),
    (
        "ゲーム開発",
        ["https://www.gamedeveloper.com/rss.xml", "https://godotengine.org/rss.xml"],
        None,
        "gamedev",
        "gamedev",
    ),
]


@pytest.fixture(scope="module")
def config() -> AppConfig:
    return load_config(CONFIG_DIR)


def test_bundled_config_is_valid(config: AppConfig) -> None:
    assert [g.id for g in config.genres] == ["it-security", "lang-framework", "economy", "society"]


def test_genres_use_expected_webhook_env(config: AppConfig) -> None:
    assert {g.id: g.webhook_env for g in config.genres} == {
        "it-security": "DISCORD_WEBHOOK_IT_SECURITY",
        "lang-framework": "DISCORD_WEBHOOK_LANG_FRAMEWORK",
        "economy": "DISCORD_WEBHOOK_ECONOMY",
        "society": "DISCORD_WEBHOOK_SOCIETY",
    }


def test_all_researched_feeds_are_listed(config: AppConfig) -> None:
    feeds = {str(f.url): f.genre for f in config.feeds}

    assert feeds == EXPECTED_FEEDS
    assert all(f.enabled for f in config.feeds)


def test_initial_topics(config: AppConfig) -> None:
    actual = [
        (
            t.name,
            [str(u) for u in t.feeds],
            t.github,
            t.zenn,
            t.qiita,
        )
        for t in config.topics
    ]
    assert actual == EXPECTED_TOPICS
    assert all(t.enabled for t in config.topics)
    assert all(t.keywords for t in config.topics)


def test_community_feeds_are_disabled_by_default(config: AppConfig) -> None:
    assert config.settings.community_feeds.enabled is False
    assert all(f.origin != "community" for f in expand_feeds(config))


def test_expanded_feeds_include_github_releases(config: AppConfig) -> None:
    urls = {str(f.url) for f in expand_feeds(config)}

    for repo in ("laravel/framework", "microsoft/TypeScript", "vuejs/core", "nuxt/nuxt"):
        assert f"https://github.com/{repo}/releases.atom" in urls
    assert "https://github.com/rust-lang/rust/releases.atom" in urls


def test_selection_defaults(config: AppConfig) -> None:
    rules = config.selection_rules()

    assert rules["it-security"].threshold == 4
    assert rules["it-security"].max_items == 10


def test_bundled_gemini_settings() -> None:
    config = load_config(CONFIG_DIR)

    assert config.settings.gemini.model == "gemini-4-hydrogen"
    assert config.settings.gemini.fallback_models == (
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
    )
    assert config.settings.gemini.retries_before_fallback == 1
    assert config.settings.gemini.temperature is None
    assert config.settings.gemini.rescore_failed_batches is True
    assert config.settings.gemini.rescore_wait_seconds == 30


def test_bundled_gemini_settings_match_code_defaults() -> None:
    """settings.yaml の gemini を省略しても、同梱の設定と同じモデル構成・パラメータで動く。"""
    assert load_config(CONFIG_DIR).settings.gemini == GeminiSettings()


def test_bundled_history_settings() -> None:
    history = load_config(CONFIG_DIR).settings.history

    assert history.path == ".briefbot/history.json"
    assert history.retention_hours == 24
