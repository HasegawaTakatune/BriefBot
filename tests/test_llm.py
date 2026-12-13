"""llm.py のテスト（タスク 6）。Gemini SDK はモックに差し替え、実際の API は呼ばない。"""

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, Literal

import pytest
from google.genai import errors
from pydantic import BaseModel, Field

from briefbot.config import GeminiSettings
from briefbot.llm import FakeLlmClient, GeminiClient, LlmClient, LlmError, LlmResponseError


class Item(BaseModel):
    id: str
    label: Literal["a", "b"]
    score: int = Field(ge=1, le=5)


class Answer(BaseModel):
    items: list[Item]


VALID_JSON = '{"items": [{"id": "a1", "label": "a", "score": 3}]}'


class FakeModels:
    """`genai.Client().models` の代わり。呼び出しを記録し、用意した応答を順に返す。"""

    def __init__(self, outcomes: list[str | BaseException | None]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        self.calls.append({"model": model, "contents": contents, "config": config})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return SimpleNamespace(text=outcome)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _client(
    outcomes: list[str | BaseException | None],
    *,
    clock: FakeClock | None = None,
    temperature: float | None = None,
    min_interval_seconds: float = 6,
    max_retries: int = 4,
) -> tuple[GeminiClient, FakeModels, FakeClock]:
    models = FakeModels(outcomes)
    clock = clock or FakeClock()
    client = GeminiClient(
        api_key="test-key",
        model="gemini-test-flash",
        temperature=temperature,
        min_interval_seconds=min_interval_seconds,
        max_retries=max_retries,
        client=SimpleNamespace(models=models),
        clock=clock.monotonic,
        sleep=clock.sleep,
    )
    return client, models, clock


def _api_error(code: int) -> errors.APIError:
    body = {"error": {"code": code, "message": "m", "status": "S"}}
    return errors.ServerError(code, body) if code >= 500 else errors.ClientError(code, body)


class TestGeminiClientRequest:
    def test_sends_prompt_with_json_schema(self) -> None:
        client, models, _ = _client([VALID_JSON])

        client.generate_json("記事を採点して", Answer)

        call = models.calls[0]
        assert call["model"] == "gemini-test-flash"
        assert call["contents"] == "記事を採点して"
        config = call["config"]
        assert config.response_mime_type == "application/json"
        assert config.response_json_schema == Answer.model_json_schema()

    def test_omits_temperature_when_not_set(self) -> None:
        client, models, _ = _client([VALID_JSON])

        client.generate_json("p", Answer)

        assert models.calls[0]["config"].temperature is None

    def test_sends_temperature_when_set(self) -> None:
        client, models, _ = _client([VALID_JSON], temperature=0.2)

        client.generate_json("p", Answer)

        assert models.calls[0]["config"].temperature == 0.2

    def test_from_settings(self) -> None:
        settings = GeminiSettings(model="gemini-x", min_interval_seconds=3, max_retries=2)

        client = GeminiClient.from_settings(
            settings, api_key="k", client=SimpleNamespace(models=FakeModels([]))
        )

        assert client.model == "gemini-x"
        assert client.min_interval_seconds == 3
        assert client.max_retries == 2


class TestGeminiClientResponse:
    def test_returns_validated_model(self) -> None:
        client, _, _ = _client([VALID_JSON])

        answer = client.generate_json("p", Answer)

        assert answer == Answer(items=[Item(id="a1", label="a", score=3)])

    @pytest.mark.parametrize(
        "text",
        [
            '{"items": [{"id": "a1", "label": "z", "score": 3}]}',  # enum 外
            '{"items": [{"id": "a1", "label": "a", "score": 9}]}',  # 範囲外
            '{"items": [{"id": "a1"}]}',  # 必須項目の欠落
            '{"items": ',  # JSON として不正
            "",
            None,
        ],
    )
    def test_raises_response_error_on_schema_mismatch(self, text: str | None) -> None:
        client, models, _ = _client([text])

        with pytest.raises(LlmResponseError):
            client.generate_json("p", Answer)

        assert len(models.calls) == 1  # スキーマ不適合は再試行しない

    def test_response_error_is_llm_error(self) -> None:
        assert issubclass(LlmResponseError, LlmError)


class TestGeminiClientRetry:
    def test_retries_transient_errors(self) -> None:
        client, models, clock = _client(
            [_api_error(429), _api_error(503), VALID_JSON], min_interval_seconds=0
        )

        answer = client.generate_json("p", Answer)

        assert answer.items[0].id == "a1"
        assert len(models.calls) == 3
        assert clock.sleeps == [2, 4]

    def test_raises_llm_error_after_max_retries(self) -> None:
        client, models, _ = _client([_api_error(503)] * 10, min_interval_seconds=0, max_retries=4)

        with pytest.raises(LlmError) as exc_info:
            client.generate_json("p", Answer)

        assert len(models.calls) == 5
        assert "503" in str(exc_info.value)

    def test_does_not_retry_permanent_error(self) -> None:
        client, models, _ = _client([_api_error(400)], min_interval_seconds=0)

        with pytest.raises(LlmError):
            client.generate_json("p", Answer)

        assert len(models.calls) == 1

    def test_error_message_does_not_contain_api_key(self) -> None:
        client, _, _ = _client([_api_error(403)], min_interval_seconds=0)

        with pytest.raises(LlmError) as exc_info:
            client.generate_json("p", Answer)

        assert "test-key" not in str(exc_info.value)


class TestGeminiClientInterval:
    def test_first_call_does_not_wait(self) -> None:
        client, _, clock = _client([VALID_JSON])

        client.generate_json("p", Answer)

        assert clock.sleeps == []

    def test_waits_remaining_interval_between_calls(self) -> None:
        client, _, clock = _client([VALID_JSON, VALID_JSON], min_interval_seconds=6)

        client.generate_json("p", Answer)
        clock.now += 2.5
        client.generate_json("p", Answer)

        assert clock.sleeps == [3.5]

    def test_does_not_wait_when_interval_already_elapsed(self) -> None:
        client, _, clock = _client([VALID_JSON, VALID_JSON], min_interval_seconds=6)

        client.generate_json("p", Answer)
        clock.now += 10
        client.generate_json("p", Answer)

        assert clock.sleeps == []

    def test_retries_also_respect_interval(self) -> None:
        client, _, clock = _client([_api_error(503), VALID_JSON], min_interval_seconds=6)

        client.generate_json("p", Answer)

        # バックオフ 2 秒の後、最小間隔の残り 4 秒を待つ
        assert clock.sleeps == [2, 4]


class TestFakeLlmClient:
    def test_satisfies_protocol(self) -> None:
        client: LlmClient = FakeLlmClient([])

        assert client is not None

    def test_returns_responses_in_order_and_records_calls(self) -> None:
        fake = FakeLlmClient([{"items": []}, Answer(items=[Item(id="x", label="b", score=1)])])

        first = fake.generate_json("p1", Answer)
        second = fake.generate_json("p2", Answer)

        assert first == Answer(items=[])
        assert second.items[0].id == "x"
        assert fake.prompts == ["p1", "p2"]
        assert fake.schemas == [Answer, Answer]

    def test_raises_given_exception(self) -> None:
        fake = FakeLlmClient([LlmError("boom")])

        with pytest.raises(LlmError, match="boom"):
            fake.generate_json("p", Answer)

    def test_schema_mismatch_raises_response_error(self) -> None:
        fake = FakeLlmClient([{"items": [{"id": "a1", "label": "zzz", "score": 1}]}])

        with pytest.raises(LlmResponseError):
            fake.generate_json("p", Answer)

    def test_callable_response_receives_prompt(self) -> None:
        responder: Callable[[str, type[BaseModel]], Any] = lambda prompt, schema: {  # noqa: E731
            "items": [{"id": prompt, "label": "a", "score": 2}]
        }
        fake = FakeLlmClient([responder])

        assert fake.generate_json("a9", Answer).items[0].id == "a9"

    def test_fails_loudly_when_responses_exhausted(self) -> None:
        fake = FakeLlmClient([])

        with pytest.raises(AssertionError):
            fake.generate_json("p", Answer)
