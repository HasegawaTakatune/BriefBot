"""パイプライン全体のオーケストレーション。

Load（設定・通知履歴）→ Collect → Dedup（実行内・通知済み URL）→ Score → Select →
Digest（通知済みの出来事を照合）→ 上限適用 → Notify → 履歴の記録・保存 → Report の順に実行する。
"""

import asyncio
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from briefbot.analyzer import AnalysisContext, digest, score
from briefbot.collector import CollectError, TimeWindow, collect
from briefbot.config import AppConfig, ConfigError, expand_feeds, load_config
from briefbot.history import STAGE as HISTORY_STAGE
from briefbot.history import NotificationHistory
from briefbot.llm import GeminiClient, LlmClient
from briefbot.notifier import DiscordWebhookNotifier, DryRunNotifier, Notifier
from briefbot.report import RunReport
from briefbot.selector import limit_digests, select_candidates
from briefbot.urlnorm import dedup_by_url

logger = logging.getLogger(__name__)

GEMINI_API_KEY_ENV: Final = "GEMINI_API_KEY"
COLLECT_STAGE: Final = "collect"
LLM_STAGE: Final = "llm"


def report_model_usage(llm: GeminiClient, report: RunReport) -> None:
    """モデルごとの呼び出し成功回数をサマリーに出し、フォールバックしていれば警告する（R9.11）。"""
    for model, calls in llm.calls_by_model.items():
        report.count(f"gemini_calls[{model}]", calls)
    fallback_calls = {m: n for m, n in llm.calls_by_model.items() if m != llm.model}
    if fallback_calls:
        used = ", ".join(f"{m}（{n} 回）" for m, n in fallback_calls.items())
        report.warn(
            LLM_STAGE,
            f"主モデル {llm.model} が使えなかったため、フォールバック先を使いました: {used}",
        )


@dataclass(frozen=True)
class RunOptions:
    """1 回の実行のオプション（CLI 引数）。"""

    config_dir: Path = Path("config")
    dry_run: bool = False
    window_hours: int | None = None
    """収集ウィンドウ（時間）。None なら settings.yaml の `window_hours`。"""


@dataclass(frozen=True)
class _Prepared:
    config: AppConfig
    tz: ZoneInfo
    api_key: str


def _prepare(options: RunOptions, env: Mapping[str, str], report: RunReport) -> _Prepared | None:
    """設定と必須の環境変数を検証する。問題があれば設定エラーを記録して None（収集前に中止）。"""
    try:
        config = load_config(options.config_dir)
    except ConfigError as exc:
        report.config_error(str(exc))
        return None
    try:
        tz = ZoneInfo(config.settings.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        report.config_error(
            f"settings.yaml: timezone: '{config.settings.timezone}' は不明なタイムゾーンです"
        )
        return None
    # ドライランでも Gemini は使うため必須
    api_key = (env.get(GEMINI_API_KEY_ENV) or "").strip()
    if not api_key:
        # メッセージには環境変数の「名前」だけを含め、値（キー）は決して含めない
        report.config_error("環境変数 GEMINI_API_KEY が設定されていません")
        return None
    return _Prepared(config=config, tz=tz, api_key=api_key)


async def run_async(
    options: RunOptions,
    *,
    env: Mapping[str, str] | None = None,
    llm: LlmClient | None = None,
    notifier: Notifier | None = None,
    now: datetime | None = None,
) -> RunReport:
    """パイプラインを 1 回実行し、集計と終了コードを持つ `RunReport` を返す。

    `llm` / `notifier` / `now` はテスト用の差し替え口。省略時は Gemini・Discord（ドライラン時は
    標準出力）・現在時刻を使う。
    """
    report = RunReport()
    try:
        await _run(options, report, os.environ if env is None else env, llm, notifier, now)
    finally:
        report.log_summary()
    return report


async def _run(
    options: RunOptions,
    report: RunReport,
    env: Mapping[str, str],
    llm: LlmClient | None,
    notifier: Notifier | None,
    now: datetime | None,
) -> None:
    prepared = _prepare(options, env, report)
    if prepared is None:
        return
    config, settings = prepared.config, prepared.config.settings
    run_at = (now or datetime.now(prepared.tz)).astimezone(prepared.tz)
    if llm is None:
        llm = GeminiClient.from_settings(settings.gemini, api_key=prepared.api_key)
    if notifier is None:
        notifier = DryRunNotifier() if options.dry_run else DiscordWebhookNotifier(report, env=env)
    if options.dry_run:
        logger.info("ドライラン: Discord には投稿せず、通知履歴も更新しません")

    # Load: 通知履歴（保持期間を過ぎた項目は捨てる）
    history_path = Path(settings.history.path)
    history = NotificationHistory.load(
        history_path, run_at, settings.history.retention_hours, report
    )

    # Collect
    window = TimeWindow.ending_at(run_at, options.window_hours or settings.window_hours)
    try:
        articles = await collect(
            expand_feeds(config),
            window,
            report,
            timeout_seconds=settings.fetch.timeout_seconds,
            concurrency=settings.fetch.concurrency,
        )
    except CollectError as exc:
        report.error(COLLECT_STAGE, str(exc))
        return

    # Dedup: 実行内の同一 URL → 直近に通知済みの URL
    deduped = dedup_by_url(articles)
    fresh = [a for a in deduped if not history.is_notified(a.normalized_url)]
    report.count("articles_deduped", len(deduped))
    report.count("history_url_excluded", len(deduped) - len(fresh))
    logger.info(
        "重複排除: %d 件 → %d 件（通知済み URL の除外 %d 件）",
        len(articles),
        len(fresh),
        len(deduped) - len(fresh),
    )

    # Score → Select（score_passed は score 内で集計する）
    ctx = AnalysisContext.from_config(config)
    scored = score(fresh, ctx, llm, report)
    rules = config.selection_rules()
    candidates = select_candidates(scored, rules)

    # Digest → 上限適用 → Notify → 投稿に成功したジャンルだけ履歴に記録
    for genre in config.genres:
        genre_candidates = candidates.get(genre.id, [])
        report.count("candidates", len(genre_candidates), genre=genre.id)
        items = digest(genre, genre_candidates, ctx, llm, report, history.recent_digests(genre.id))
        items = limit_digests(items, rules[genre.id])
        # 0 件でも見出しだけ投稿し、Discord 上で停止と区別できるようにする（R8.8）。
        # Gemini の失敗で処理できなかった記事があれば、見出しに注記を付ける（R8.9）
        incomplete = genre.id in report.incomplete_genres
        posted = await notifier.send(genre, items, run_at, incomplete=incomplete)
        notified = len(items) if posted else 0
        report.count("notified", notified, genre=genre.id)
        if items and posted and not options.dry_run:
            history.record(items, run_at, report)

    if isinstance(llm, GeminiClient):
        report_model_usage(llm, report)

    # Save（ドライラン時は保存しない）
    if options.dry_run:
        return
    try:
        history.save(history_path)
    except OSError as exc:
        report.error(HISTORY_STAGE, f"通知履歴 {history_path} を保存できませんでした: {exc}")


def run(
    options: RunOptions,
    *,
    env: Mapping[str, str] | None = None,
    llm: LlmClient | None = None,
    notifier: Notifier | None = None,
    now: datetime | None = None,
) -> RunReport:
    """`run_async` を同期的に実行する。"""
    return asyncio.run(run_async(options, env=env, llm=llm, notifier=notifier, now=now))
