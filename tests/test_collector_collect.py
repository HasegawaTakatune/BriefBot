"""collector.collect（並行取得とエラー処理）のテスト（タスク 5.2）。"""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import respx

from briefbot.collector import USER_AGENT, CollectError, TimeWindow, collect
from briefbot.models import FeedSource
from briefbot.report import RunReport

FIXTURES = Path(__file__).parent / "fixtures" / "feeds"
JST = timezone(timedelta(hours=9))
WINDOW = TimeWindow(
    start=datetime(2026, 12, 12, 18, 0, tzinfo=JST),
    end=datetime(2026, 12, 13, 6, 0, tzinfo=JST),
)

RSS_URL = "https://news.example.com/rss"
ATOM_URL = "https://atom.example.com/feed"
RDF_URL = "https://rdf.example.jp/rdf"


def _source(url: str, name: str, genre: str = "it-security") -> FeedSource:
    return FeedSource.model_validate({"name": name, "url": url, "genre": genre, "origin": "feed"})


FEEDS = [
    _source(RSS_URL, "RSS"),
    _source(ATOM_URL, "Atom", "auto"),
    _source(RDF_URL, "RDF"),
]


def _xml(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _mock_all_ok(router: respx.MockRouter) -> None:
    router.get(RSS_URL).respond(200, content=_xml("rss2.xml"))
    router.get(ATOM_URL).respond(200, content=_xml("atom.xml"))
    router.get(RDF_URL).respond(200, content=_xml("rdf.xml"))


@respx.mock
async def test_collects_articles_from_all_feeds_in_feed_order() -> None:
    _mock_all_ok(respx.mock)
    report = RunReport()

    articles = await collect(FEEDS, WINDOW, report)

    assert [a.source.name for a in articles] == ["RSS", "RSS", "Atom", "Atom", "RDF"]
    assert [a.id for a in articles] == ["a1", "a2", "a3", "a4", "a5"]
    assert report.warnings == []
    assert report.errors == []


@respx.mock
async def test_records_counts() -> None:
    _mock_all_ok(respx.mock)
    report = RunReport()

    await collect(FEEDS, WINDOW, report)

    assert report.counts["feeds_total"] == 3
    assert report.counts["feeds_ok"] == 3
    assert report.counts["feeds_failed"] == 0
    assert report.counts["articles_collected"] == 5
    assert report.counts["articles_without_date"] == 1
    assert report.counts["articles_without_url"] == 1


@respx.mock
async def test_sends_user_agent() -> None:
    route = respx.get(RSS_URL).respond(200, content=_xml("rss2.xml"))

    await collect([FEEDS[0]], WINDOW, RunReport())

    assert route.calls.last.request.headers["User-Agent"] == USER_AGENT
    assert USER_AGENT.startswith("BriefBot/")


@respx.mock
async def test_follows_redirects() -> None:
    respx.get(RSS_URL).respond(301, headers={"Location": "https://news.example.com/rss2"})
    respx.get("https://news.example.com/rss2").respond(200, content=_xml("rss2.xml"))

    articles = await collect([FEEDS[0]], WINDOW, RunReport())

    assert len(articles) == 2


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        (
            lambda r: r.get(ATOM_URL).mock(side_effect=httpx.ReadTimeout("timed out")),
            "タイムアウト",
        ),
        (lambda r: r.get(ATOM_URL).respond(404), "HTTP 404"),
        (lambda r: r.get(ATOM_URL).respond(503), "HTTP 503"),
        (lambda r: r.get(ATOM_URL).respond(200, content=b"<html>not a feed</html>"), "解析"),
        (lambda r: r.get(ATOM_URL).mock(side_effect=httpx.ConnectError("refused")), "接続"),
    ],
)
@respx.mock
async def test_skips_failed_feed_with_warning_and_continues(
    setup: Callable[[respx.MockRouter], object], reason: str
) -> None:
    respx.get(RSS_URL).respond(200, content=_xml("rss2.xml"))
    respx.get(RDF_URL).respond(200, content=_xml("rdf.xml"))
    setup(respx.mock)
    report = RunReport()

    articles = await collect(FEEDS, WINDOW, report)

    assert [a.source.name for a in articles] == ["RSS", "RSS", "RDF"]
    assert [a.id for a in articles] == ["a1", "a2", "a3"]
    assert len(report.warnings) == 1
    warning = report.warnings[0]
    assert warning.stage == "collect"
    assert "Atom" in warning.message
    assert reason in warning.message
    assert report.errors == []
    assert report.counts["feeds_ok"] == 2
    assert report.counts["feeds_failed"] == 1


@respx.mock
async def test_raises_collect_error_when_all_feeds_fail() -> None:
    respx.get(RSS_URL).respond(500)
    respx.get(ATOM_URL).mock(side_effect=httpx.ReadTimeout("timed out"))
    respx.get(RDF_URL).respond(200, content=b"garbage")
    report = RunReport()

    with pytest.raises(CollectError):
        await collect(FEEDS, WINDOW, report)

    assert len(report.warnings) == 3
    assert report.counts["feeds_failed"] == 3


async def test_raises_collect_error_when_no_feeds() -> None:
    with pytest.raises(CollectError):
        await collect([], WINDOW, RunReport())


@respx.mock
async def test_feed_with_no_articles_in_window_is_success() -> None:
    respx.get(RSS_URL).respond(
        200,
        content=b'<rss version="2.0"><channel><title>t</title></channel></rss>',
    )
    report = RunReport()

    articles = await collect([FEEDS[0]], WINDOW, report)

    assert articles == []
    assert report.warnings == []
    assert report.counts["feeds_ok"] == 1


@respx.mock
async def test_limits_concurrent_requests() -> None:
    in_flight = 0
    peak = 0

    async def slow(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(200, content=_xml("rdf.xml"))

    feeds = [_source(f"https://feeds.example.com/{i}", f"F{i}") for i in range(8)]
    respx.route(host="feeds.example.com").mock(side_effect=slow)

    articles = await collect(feeds, WINDOW, RunReport(), concurrency=3)

    assert len(articles) == 8
    assert peak == 3


@respx.mock
async def test_applies_timeout_setting() -> None:
    route = respx.get(RSS_URL).respond(200, content=_xml("rss2.xml"))

    await collect([FEEDS[0]], WINDOW, RunReport(), timeout_seconds=7)

    timeout = route.calls.last.request.extensions["timeout"]
    assert timeout == {"connect": 7, "read": 7, "write": 7, "pool": 7}
