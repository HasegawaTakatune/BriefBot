"""LLM クライアント（`LlmClient` プロトコル、Gemini 実装、テスト用フェイク）。"""

import logging
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Final, Protocol

import httpx
from google import genai
from google.genai import _interactions_errors as interactions_errors
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel, ValidationError

from briefbot.config import GeminiSettings
from briefbot.retry import DEFAULT_MAX_WAIT, call_with_retry, is_daily_quota_error

logger = logging.getLogger(__name__)


class LlmError(Exception):
    """LLM の呼び出しに失敗した（再試行後も失敗した・再試行できないエラー）。"""


class LlmResponseError(LlmError):
    """LLM の応答が空、または指定した JSON スキーマに適合しない。"""


class LlmTimeBudgetExceeded(LlmError):
    """1 回の実行で LLM 呼び出しに使える合計時間を使い切った。"""


class LlmQuotaExhausted(LlmError):
    """1 日あたりの利用上限に達した（その日のうちは回復しない）。"""


class LlmClient(Protocol):
    """プロンプトを送り、`schema` に適合する構造化データ（JSON）を受け取るクライアント。"""

    def generate_json[M: BaseModel](self, prompt: str, schema: type[M]) -> M:
        """応答を `schema` で検証して返す。

        失敗時は `LlmError`（スキーマ不適合は `LlmResponseError`）を送出する。
        """
        ...


def _validate[M: BaseModel](schema: type[M], text: str | None) -> M:
    if not text or not text.strip():
        raise LlmResponseError("LLM の応答が空です")
    try:
        return schema.model_validate_json(text)
    except ValidationError as exc:
        raise LlmResponseError(
            f"LLM の応答がスキーマ {schema.__name__} に適合しません: "
            f"{exc.error_count()} 件の問題（{exc.errors()[0]['msg']}）"
        ) from exc


COMPLETED_STATUS: Final = "completed"

_API_ERRORS: Final = (
    interactions_errors.APIError,
    genai_errors.APIError,
    genai_errors.ContinuationInterruptedError,
    httpx.HTTPError,
    TimeoutError,
    ConnectionError,
)


def _error_message(body: Any) -> str:
    if isinstance(body, list) and len(body) == 1:
        body = body[0]
    error = body.get("error", body) if isinstance(body, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    return message if isinstance(message, str) else ""


def _describe_api_error(exc: BaseException) -> str:
    if isinstance(exc, interactions_errors.APIStatusError):
        message = _error_message(exc.body)
        return f"HTTP {exc.status_code}" + (f": {message}" if message else "")
    if isinstance(exc, genai_errors.APIError):
        return f"HTTP {exc.code} {exc.status or ''}".rstrip() + (
            f": {exc.message}" if exc.message else ""
        )
    return f"{type(exc).__name__}: {exc}"


def default_sdk_client(api_key: str) -> genai.Client:
    """Gemini SDK のクライアントを作る。

    再試行は `retry.py` で行う（呼び出し間隔と RetryInfo を考慮するため）ので、SDK 内蔵の再試行
    （Interactions API は既定で最大 4 回）は無効にする。
    """
    return genai.Client(
        api_key=api_key,
        http_options=genai_types.HttpOptions(
            retry_options=genai_types.HttpRetryOptions(attempts=1)
        ),
    )


class GeminiClient:
    """google-genai SDK の Interactions API（`client.interactions.create`）を使う `LlmClient` 実装。

    - `response_format` で JSON スキーマを指定し、`output_text` を pydantic で検証する（R5.9）
    - `store=False` を指定し、入出力を Gemini 側に保存しない
    - 呼び出しの間に `min_interval_seconds` 以上の間隔を空ける（RPM 制限対策、R5.2）。
      再試行も 1 回の呼び出しとして数える
    - 一時的エラー（429 / 5xx / タイムアウト）は指数バックオフで再試行する（R9.1）
    - 1 日あたりの利用上限による 429 は再試行せず、以降の呼び出しも API に送らずに
      `LlmQuotaExhausted` とする（回復しない呼び出しで時間を使わない）
    - 1 回の呼び出しは `request_timeout_seconds` で打ち切る（SDK の既定は無期限に応答を待つ）
    - 最初の呼び出しから `time_budget_seconds` を過ぎたら、以降の呼び出し・再試行は行わず
      `LlmTimeBudgetExceeded` とする（ジョブ全体のタイムアウトを防ぐ）
    - `temperature` は指定した場合のみ `generation_config` で送る（Gemini 3.6 以降では非推奨）
    """

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        temperature: float | None = None,
        min_interval_seconds: float = 6.0,
        max_retries: int = 2,
        request_timeout_seconds: float = 120.0,
        time_budget_seconds: float = 720.0,
        retry_initial_wait: float = 15.0,
        retry_max_wait: float = DEFAULT_MAX_WAIT,
        client: Any = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.model = model
        self.temperature = temperature
        self.min_interval_seconds = min_interval_seconds
        self.max_retries = max_retries
        self.request_timeout_seconds = request_timeout_seconds
        self.time_budget_seconds = time_budget_seconds
        self._deadline: float | None = None
        self._quota_message: str | None = None
        self._retry_initial_wait = retry_initial_wait
        self._retry_max_wait = retry_max_wait
        self._client: Any = client if client is not None else default_sdk_client(api_key)
        self._clock = clock
        self._sleep = sleep
        self._last_call_at: float | None = None

    @classmethod
    def from_settings(
        cls, settings: GeminiSettings, *, api_key: str, **kwargs: Any
    ) -> "GeminiClient":
        return cls(
            api_key=api_key,
            model=settings.model,
            temperature=settings.temperature,
            min_interval_seconds=settings.min_interval_seconds,
            max_retries=settings.max_retries,
            request_timeout_seconds=settings.request_timeout_seconds,
            time_budget_seconds=settings.time_budget_seconds,
            retry_initial_wait=settings.retry_initial_wait_seconds,
            **kwargs,
        )

    def _wait_for_slot(self) -> None:
        if self._last_call_at is not None:
            remaining = self.min_interval_seconds - (self._clock() - self._last_call_at)
            if remaining > 0:
                logger.debug("Gemini API の呼び出し間隔を空けるため %.1f 秒待機します", remaining)
                self._sleep(remaining)
        self._last_call_at = self._clock()

    def _time_left(self) -> float:
        """LLM 呼び出しに使える残り時間（秒）。最初の呼び出しの時点から数える。"""
        if self._deadline is None:
            self._deadline = self._clock() + self.time_budget_seconds
        return self._deadline - self._clock()

    def _budget_exceeded(self) -> LlmTimeBudgetExceeded:
        return LlmTimeBudgetExceeded(
            f"Gemini API の呼び出しに使える時間（{self.time_budget_seconds:g} 秒）を"
            "使い切ったため、呼び出しを打ち切りました"
        )

    def generate_json[M: BaseModel](self, prompt: str, schema: type[M]) -> M:
        request: dict[str, Any] = {
            "model": self.model,
            "input": prompt,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": schema.model_json_schema(),
            },
            "store": False,
        }
        if self.temperature is not None:
            request["generation_config"] = {"temperature": self.temperature}

        def attempt() -> Any:
            if self._quota_message is not None:
                raise LlmQuotaExhausted(self._quota_message)
            if self._time_left() <= 0:
                raise self._budget_exceeded()
            self._wait_for_slot()
            time_left = self._time_left()
            if time_left <= 0:
                raise self._budget_exceeded()
            # 数値の timeout は create() 全体（継続呼び出しを含む）の制限時間になる
            timeout = min(self.request_timeout_seconds, time_left)
            return self._client.interactions.create(**request, timeout=timeout)

        try:
            response = call_with_retry(
                attempt,
                max_retries=self.max_retries,
                initial_wait=self._retry_initial_wait,
                max_wait=self._retry_max_wait,
                sleep=self._sleep,
                time_left=self._time_left,
            )
        except _API_ERRORS as exc:
            if is_daily_quota_error(exc):
                self._quota_message = (
                    f"Gemini API（{self.model}）の 1 日あたりの利用上限に達したため、"
                    f"この実行では以降の呼び出しを行いません: {_describe_api_error(exc)}"
                )
                raise LlmQuotaExhausted(self._quota_message) from exc
            raise LlmError(
                f"Gemini API（{self.model}）の呼び出しに失敗しました: {_describe_api_error(exc)}"
            ) from exc
        status = getattr(response, "status", None)
        if status != COMPLETED_STATUS:
            raise LlmResponseError(f"Gemini API の応答が完了していません（status={status}）")
        return _validate(schema, response.output_text)


FakeResponse = BaseModel | Mapping[str, Any] | BaseException | Callable[[str, type[BaseModel]], Any]
"""`FakeLlmClient` に渡す応答。

dict はスキーマで検証し、例外は送出し、関数は呼び出して結果を使う。
"""


class FakeLlmClient:
    """テスト用の `LlmClient`。用意した応答を順に返し、受け取ったプロンプトとスキーマを記録する。"""

    def __init__(self, responses: Iterable[FakeResponse] = ()) -> None:
        self._responses: deque[FakeResponse] = deque(responses)
        self.prompts: list[str] = []
        self.schemas: list[type[BaseModel]] = []

    def generate_json[M: BaseModel](self, prompt: str, schema: type[M]) -> M:
        self.prompts.append(prompt)
        self.schemas.append(schema)
        if not self._responses:
            raise AssertionError("FakeLlmClient: 用意した応答を使い切りました")
        response: Any = self._responses.popleft()
        if isinstance(response, BaseException):
            raise response
        if callable(response) and not isinstance(response, BaseModel):
            response = response(prompt, schema)
            if isinstance(response, BaseException):
                raise response
        if isinstance(response, schema):
            return response
        data = response.model_dump() if isinstance(response, BaseModel) else response
        try:
            return schema.model_validate(data)
        except ValidationError as exc:
            raise LlmResponseError(f"応答がスキーマ {schema.__name__} に適合しません") from exc
