"""URL の正規化と、正規化 URL による重複排除。"""

from typing import Final
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from briefbot.models import Article

TRACKING_PARAM_PREFIXES: Final = ("utm_",)
TRACKING_PARAMS: Final = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "gbraid",
        "wbraid",
        "yclid",
        "msclkid",
        "igshid",
        "mc_cid",
        "mc_eid",
        "_hsenc",
        "_hsmi",
        "mkt_tok",
    }
)
_DEFAULT_PORTS: Final = {"http": 80, "https": 443}


def _is_tracking_param(name: str) -> bool:
    lowered = name.lower()
    return lowered in TRACKING_PARAMS or lowered.startswith(TRACKING_PARAM_PREFIXES)


def _normalize_netloc(scheme: str, netloc: str) -> str:
    parts = urlsplit(f"//{netloc}")
    try:
        port = parts.port
    except ValueError:
        return netloc.lower()
    host = parts.hostname or ""
    if ":" in host:  # IPv6
        host = f"[{host}]"
    if port is not None and port != _DEFAULT_PORTS.get(scheme):
        host = f"{host}:{port}"
    if parts.username is not None:
        userinfo = parts.username
        if parts.password is not None:
            userinfo += f":{parts.password}"
        host = f"{userinfo}@{host}"
    return host


def normalize_url(url: str) -> str:
    """同一記事の判定に使う正規化 URL を返す。

    - scheme / host を小文字化し、既定ポートを除去する
    - フラグメントを除去する
    - トラッキング用クエリパラメータ（`utm_*`, `fbclid`, `gclid` など）を除去し、残りをソートする
    - パス末尾のスラッシュを除去する（パスの大文字小文字は区別したまま）
    """
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    netloc = _normalize_netloc(scheme, parts.netloc)
    path = parts.path.rstrip("/")
    params = sorted(
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if not _is_tracking_param(name)
    )
    return urlunsplit((scheme, netloc, path, urlencode(params), ""))


def dedup_by_url(articles: list[Article]) -> list[Article]:
    """正規化 URL が同じ記事を 1 件にまとめる。

    最初に現れた記事の位置に 1 件だけ残す。総合フィード（auto）由来の記事と固定ジャンルフィード
    由来の記事が重複した場合は、ジャンル判定を確実にするため固定ジャンルフィード由来の記事を残す。
    """
    kept: dict[str, Article] = {}
    for article in articles:
        existing = kept.get(article.normalized_url)
        if existing is None or (existing.source.genre == "auto" and article.source.genre != "auto"):
            kept[article.normalized_url] = article
    return list(kept.values())
