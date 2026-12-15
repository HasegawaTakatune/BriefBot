"""一時的エラー向けの再試行ポリシー（tenacity のラッパー）。"""

import logging
import re
import time
from collections.abc import Callable
from typing import Any, Final

import httpx

# Interactions API の例外は公開モジュールがないため、SDK 内部のモジュールから参照する
from google.genai import _interactions_errors as interactions_errors
from google.genai import errors as genai_errors
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)

TRANSIENT_STATUS_CODES: Final = frozenset({408, 429})
"""再試行する HTTP ステータス（このほか 5xx もすべて再試行する）。"""
DEFAULT_INITIAL_WAIT: Final = 2.0
DEFAULT_MAX_WAIT: Final = 60.0

_RETRY_INFO_TYPE: Final = "type.googleapis.com/google.rpc.RetryInfo"
_DURATION_RE: Final = re.compile(r"^\s*(\d+(?:\.\d+)?)s\s*$")
_PER_DAY_RE: Final = re.compile(r"per\s+day", re.IGNORECASE)


def _is_transient_status(code: int) -> bool:
    return code in TRANSIENT_STATUS_CODES or code >= 500


def _error_body(exc: BaseException) -> Any:
    if isinstance(exc, interactions_errors.APIStatusError):
        body: Any = exc.body
    elif isinstance(exc, genai_errors.APIError):
        body = exc.details
    else:
        return None
    if isinstance(body, list) and len(body) == 1:
        body = body[0]
    return body


def _status_code(exc: BaseException) -> int | None:
    if isinstance(exc, interactions_errors.APIStatusError):
        return exc.status_code
    if isinstance(exc, genai_errors.APIError):
        return exc.code
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code
    return None


def is_daily_quota_error(exc: BaseException) -> bool:
    """1 日あたりの利用上限（RPD）に達した 429 か。

    数時間（太平洋時間の 0 時）まで回復しないため、再試行しても枠と時間を無駄にするだけになる。
    メッセージの「per day」か、QuotaFailure の quotaId（`...PerDay...`）で判定する。
    """
    if _status_code(exc) != 429:
        return False
    body = _error_body(exc)
    error: Any = body.get("error", body) if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return False
    message = error.get("message")
    if isinstance(message, str) and _PER_DAY_RE.search(message):
        return True
    details = error.get("details")
    if isinstance(details, list):
        for detail in details:
            violations = detail.get("violations") if isinstance(detail, dict) else None
            if not isinstance(violations, list):
                continue
            for violation in violations:
                quota_id = violation.get("quotaId") if isinstance(violation, dict) else None
                if isinstance(quota_id, str) and "PerDay" in quota_id:
                    return True
    return False


def is_transient_error(exc: BaseException) -> bool:
    """レート制限・サーバーエラー・タイムアウト・接続エラーなど、再試行で回復しうるエラーか。

    1 日あたりの利用上限による 429 は、待っても回復しないため対象外。
    """
    if is_daily_quota_error(exc):
        return False
    if isinstance(exc, interactions_errors.APIStatusError):
        return _is_transient_status(exc.status_code or 0)
    if isinstance(exc, interactions_errors.APIConnectionError):  # タイムアウトを含む
        return True
    if isinstance(exc, genai_errors.APIError):
        return _is_transient_status(exc.code or 0)
    if isinstance(exc, httpx.HTTPStatusError):
        return _is_transient_status(exc.response.status_code)
    return isinstance(exc, httpx.TransportError | TimeoutError | ConnectionError)


def retry_delay_seconds(exc: BaseException) -> float | None:
    """Gemini API の 429 応答に含まれる推奨待機時間（RetryInfo.retryDelay）を秒で返す。"""
    body = _error_body(exc)
    if not isinstance(body, dict):
        return None
    error: Any = body.get("error", body)
    details = error.get("details") if isinstance(error, dict) else None
    if not isinstance(details, list):
        return None
    for detail in details:
        if isinstance(detail, dict) and detail.get("@type") == _RETRY_INFO_TYPE:
            match = _DURATION_RE.match(str(detail.get("retryDelay", "")))
            if match:
                return float(match.group(1))
    return None


def call_with_retry[T](
    fn: Callable[[], T],
    *,
    max_retries: int,
    is_retryable: Callable[[BaseException], bool] = is_transient_error,
    initial_wait: float = DEFAULT_INITIAL_WAIT,
    max_wait: float = DEFAULT_MAX_WAIT,
    sleep: Callable[[float], None] = time.sleep,
    time_left: Callable[[], float] | None = None,
) -> T:
    """`fn` を呼び出し、再試行可能なエラーなら指数バックオフで最大 `max_retries` 回再試行する。

    - 待機時間は `initial_wait` × 2^(n-1) 秒（上限 `max_wait`）
    - サーバーが推奨待機時間を返した場合は、長いほうを採用する（上限 `max_wait`）
    - `time_left`（残り時間を秒で返す関数）を渡した場合、待機後に時間が残らないなら再試行しない
    - 再試行し尽くした場合と、再試行できないエラーはそのまま送出する
    """
    backoff = wait_exponential(multiplier=initial_wait, max=max_wait)

    max_attempts = stop_after_attempt(max_retries + 1)

    def should_stop(state: RetryCallState) -> bool:
        if max_attempts(state):
            return True
        # tenacity は待機時間（upcoming_sleep）を決めてから停止条件を評価する
        if time_left is not None and time_left() <= state.upcoming_sleep:
            logger.warning("制限時間内に再試行できないため、再試行を打ち切ります")
            return True
        return False

    def wait(state: RetryCallState) -> float:
        seconds = backoff(state)
        if state.outcome is not None and (exc := state.outcome.exception()) is not None:
            suggested = retry_delay_seconds(exc)
            if suggested is not None:
                seconds = min(max(seconds, suggested), max_wait)
        return seconds

    def log_retry(state: RetryCallState) -> None:
        exc = state.outcome.exception() if state.outcome is not None else None
        wait_seconds = state.next_action.sleep if state.next_action is not None else 0
        logger.warning(
            "一時的なエラーのため %.1f 秒後に再試行します（%d/%d 回目）: %s",
            wait_seconds,
            state.attempt_number,
            max_retries,
            type(exc).__name__ if exc is not None else "unknown",
        )

    retrying = Retrying(
        stop=should_stop,
        wait=wait,
        retry=retry_if_exception(is_retryable),
        sleep=sleep,
        before_sleep=log_retry,
        reraise=True,
    )
    return retrying(fn)
