"""LLM クライアント（`LlmClient` プロトコル、Gemini 実装、テスト用フェイク）。"""

import logging
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Protocol

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel, ValidationError

from briefbot.config import GeminiSettings
from briefbot.retry import DEFAULT_INITIAL_WAIT, DEFAULT_MAX_WAIT, call_with_retry

logger = logging.getLogger(__name__)


class LlmError(Exception):
    """LLM の呼び出しに失敗した（再試行後も失敗した・再試行できないエラー）。"""


class LlmResponseError(LlmError):
    """LLM の応答が空、または指定した JSON スキーマに適合しない。"""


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


def _describe_api_error(exc: BaseException) -> str:
    if isinstance(exc, genai_errors.APIError):
        return f"HTTP {exc.code} {exc.status or ''}".rstrip() + (
            f": {exc.message}" if exc.message else ""
        )
    return f"{type(exc).__name__}: {exc}"


class GeminiClient:
    """google-genai SDK を使う `LlmClient` 実装。

    - JSON の MIME タイプとスキーマを指定し、応答を pydantic で検証する（R5.9）
    - 呼び出しの間に `min_interval_seconds` 以上の間隔を空ける（RPM 制限対策、R5.2）。
      再試行も 1 回の呼び出しとして数える
    - 一時的エラー（429 / 5xx / タイムアウト）は指数バックオフで再試行する（R9.1）
    - `temperature` は指定した場合のみ送る（Gemini 3.6 以降のモデルでは非推奨・無視されるため）
    """

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        temperature: float | None = None,
        min_interval_seconds: float = 6.0,
        max_retries: int = 4,
        retry_initial_wait: float = DEFAULT_INITIAL_WAIT,
        retry_max_wait: float = DEFAULT_MAX_WAIT,
        client: Any = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.model = model
        self.temperature = temperature
        self.min_interval_seconds = min_interval_seconds
        self.max_retries = max_retries
        self._retry_initial_wait = retry_initial_wait
        self._retry_max_wait = retry_max_wait
        self._client: Any = client if client is not None else genai.Client(api_key=api_key)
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
            **kwargs,
        )

    def _wait_for_slot(self) -> None:
        if self._last_call_at is not None:
            remaining = self.min_interval_seconds - (self._clock() - self._last_call_at)
            if remaining > 0:
                logger.debug("Gemini API の呼び出し間隔を空けるため %.1f 秒待機します", remaining)
                self._sleep(remaining)
        self._last_call_at = self._clock()

    def generate_json[M: BaseModel](self, prompt: str, schema: type[M]) -> M:
        config = genai_types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
            temperature=self.temperature,
        )

        def attempt() -> Any:
            self._wait_for_slot()
            return self._client.models.generate_content(
                model=self.model, contents=prompt, config=config
            )

        try:
            response = call_with_retry(
                attempt,
                max_retries=self.max_retries,
                initial_wait=self._retry_initial_wait,
                max_wait=self._retry_max_wait,
                sleep=self._sleep,
            )
        except (genai_errors.APIError, httpx.HTTPError, TimeoutError, ConnectionError) as exc:
            raise LlmError(
                f"Gemini API（{self.model}）の呼び出しに失敗しました: {_describe_api_error(exc)}"
            ) from exc
        return _validate(schema, response.text)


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
