"""llm.py のテスト（タスク 6）。Gemini SDK はモックに差し替え、実際の API は呼ばない。"""

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, Literal

import httpx
import pytest
from google.genai import _interactions_errors as interactions_errors
from pydantic import BaseModel, Field

from briefbot import llm as llm_module
from briefbot.config import GeminiSettings
from briefbot.llm import (
    FakeLlmClient,
    GeminiClient,
    LlmClient,
    LlmError,
    LlmQuotaExhausted,
    LlmResponseError,
    LlmTimeBudgetExceeded,
)


class Item(BaseModel):
    id: str
    label: Literal["a", "b"]
    score: int = Field(ge=1, le=5)


class Answer(BaseModel):
    items: list[Item]


VALID_JSON = '{"items": [{"id": "a1", "label": "a", "score": 3}]}'
DAILY_QUOTA_MESSAGE = (
    "Rate limit exceeded for model gemini-x (limit: 20 requests per day on Free Tier). "
    "Please retry in 7h30m41s"
)


class FakeInteractions:
    """`genai.Client().interactions` の代わり。呼び出しを記録し、用意した応答を順に返す。"""

    def __init__(self, outcomes: list[str | BaseException | None]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return SimpleNamespace(status="completed", output_text=outcome)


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
    fallback_models: tuple[str, ...] = (),
    retries_before_fallback: int = 1,
    temperature: float | None = None,
    min_interval_seconds: float = 6,
    max_retries: int = 4,
    request_timeout_seconds: float = 120,
    time_budget_seconds: float = 720,
    retry_initial_wait: float = 2,
) -> tuple[GeminiClient, FakeInteractions, FakeClock]:
    interactions = FakeInteractions(outcomes)
    clock = clock or FakeClock()
    client = GeminiClient(
        api_key="test-key",
        model="gemini-test-flash",
        fallback_models=fallback_models,
        retries_before_fallback=retries_before_fallback,
        temperature=temperature,
        min_interval_seconds=min_interval_seconds,
        max_retries=max_retries,
        request_timeout_seconds=request_timeout_seconds,
        time_budget_seconds=time_budget_seconds,
        retry_initial_wait=retry_initial_wait,
        client=SimpleNamespace(interactions=interactions),
        clock=clock.monotonic,
        sleep=clock.sleep,
    )
    return client, interactions, clock


def _api_error(code: int, message: str = "m") -> interactions_errors.APIStatusError:
    """Interactions API が送出する HTTP エラー（SDK の例外クラス）を作る。"""
    response = httpx.Response(code, request=httpx.Request("POST", "https://example.invalid"))
    body = [{"error": {"code": code, "message": message, "status": "S"}}]
    return interactions_errors.APIStatusError(f"Error code: {code}", response=response, body=body)


class TestGeminiClientRequest:
    def test_sends_prompt_via_interactions_api_with_json_schema(self) -> None:
        client, interactions, _ = _client([VALID_JSON])

        client.generate_json("記事を採点して", Answer)

        call = interactions.calls[0]
        assert call["model"] == "gemini-test-flash"
        assert call["input"] == "記事を採点して"
        assert call["response_format"] == {
            "type": "text",
            "mime_type": "application/json",
            "schema": Answer.model_json_schema(),
        }

    def test_does_not_store_interactions(self) -> None:
        client, interactions, _ = _client([VALID_JSON])

        client.generate_json("p", Answer)

        assert interactions.calls[0]["store"] is False

    def test_omits_generation_config_when_temperature_not_set(self) -> None:
        client, interactions, _ = _client([VALID_JSON])

        client.generate_json("p", Answer)

        assert "generation_config" not in interactions.calls[0]

    def test_sends_temperature_when_set(self) -> None:
        client, interactions, _ = _client([VALID_JSON], temperature=0.2)

        client.generate_json("p", Answer)

        assert interactions.calls[0]["generation_config"] == {"temperature": 0.2}

    def test_from_settings(self) -> None:
        settings = GeminiSettings(
            model="gemini-x",
            fallback_models=("gemini-y", "gemini-z"),
            retries_before_fallback=0,
            min_interval_seconds=3,
            max_retries=2,
            request_timeout_seconds=60,
            time_budget_seconds=300,
            retry_initial_wait_seconds=20,
        )

        client = GeminiClient.from_settings(
            settings, api_key="k", client=SimpleNamespace(interactions=FakeInteractions([]))
        )

        assert client.model == "gemini-x"
        assert client.models == ("gemini-x", "gemini-y", "gemini-z")
        assert client.retries_before_fallback == 0
        assert client.min_interval_seconds == 3
        assert client.max_retries == 2
        assert client.request_timeout_seconds == 60
        assert client.time_budget_seconds == 300
        assert client._retry_initial_wait == 20

    def test_settings_defaults_favor_free_tier_quota(self) -> None:
        settings = GeminiSettings()

        assert settings.batch_size == 25
        assert settings.max_retries == 2
        assert settings.retry_initial_wait_seconds == 15
        assert settings.model == "gemini-4-hydrogen"
        assert settings.fallback_models == (
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash-lite",
        )
        assert settings.retries_before_fallback == 1

    def test_default_sdk_client_disables_builtin_retries(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: dict[str, Any] = {}

        def fake_client(**kwargs: Any) -> Any:
            captured.update(kwargs)
            return SimpleNamespace(interactions=FakeInteractions([]))

        monkeypatch.setattr(llm_module.genai, "Client", fake_client)

        GeminiClient(api_key="secret-key", model="m")

        assert captured["api_key"] == "secret-key"
        # 再試行は retry.py で行う（呼び出し間隔・RetryInfo を考慮するため）。SDK 側では再試行しない
        assert captured["http_options"].retry_options.attempts == 1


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
        client, interactions, _ = _client([text])

        with pytest.raises(LlmResponseError):
            client.generate_json("p", Answer)

        assert len(interactions.calls) == 1  # スキーマ不適合は再試行しない

    @pytest.mark.parametrize("status", ["incomplete", "failed", "budget_exceeded"])
    def test_raises_response_error_when_not_completed(self, status: str) -> None:
        client, interactions, _ = _client([])
        interactions.create = lambda **_: SimpleNamespace(  # type: ignore[method-assign]
            status=status, output_text=VALID_JSON
        )

        with pytest.raises(LlmResponseError, match=status):
            client.generate_json("p", Answer)

    def test_response_error_is_llm_error(self) -> None:
        assert issubclass(LlmResponseError, LlmError)


class TestGeminiClientRetry:
    def test_retries_connection_errors(self) -> None:
        request = httpx.Request("POST", "https://example.invalid")
        client, interactions, _ = _client(
            [interactions_errors.APITimeoutError(request), VALID_JSON], min_interval_seconds=0
        )

        client.generate_json("p", Answer)

        assert len(interactions.calls) == 2

    def test_retries_transient_errors(self) -> None:
        client, interactions, clock = _client(
            [_api_error(429), _api_error(503), VALID_JSON], min_interval_seconds=0
        )

        answer = client.generate_json("p", Answer)

        assert answer.items[0].id == "a1"
        assert len(interactions.calls) == 3
        assert clock.sleeps == [2, 4]

    def test_raises_llm_error_after_max_retries(self) -> None:
        client, interactions, _ = _client(
            [_api_error(503)] * 10, min_interval_seconds=0, max_retries=4
        )

        with pytest.raises(LlmError) as exc_info:
            client.generate_json("p", Answer)

        assert len(interactions.calls) == 5
        assert "503" in str(exc_info.value)

    def test_does_not_retry_permanent_error(self) -> None:
        client, interactions, _ = _client([_api_error(400)], min_interval_seconds=0)

        with pytest.raises(LlmError):
            client.generate_json("p", Answer)

        assert len(interactions.calls) == 1

    def test_sends_request_timeout(self) -> None:
        client, interactions, _ = _client([VALID_JSON], request_timeout_seconds=90)

        client.generate_json("p", Answer)

        assert interactions.calls[0]["timeout"] == 90

    def test_request_timeout_is_capped_by_time_left(self) -> None:
        client, interactions, clock = _client(
            [VALID_JSON, VALID_JSON],
            min_interval_seconds=0,
            request_timeout_seconds=120,
            time_budget_seconds=200,
        )

        client.generate_json("p", Answer)
        clock.now += 150
        client.generate_json("p", Answer)

        assert interactions.calls[1]["timeout"] == 50

    def test_raises_budget_exceeded_without_calling_api_when_time_is_up(self) -> None:
        client, interactions, clock = _client(
            [VALID_JSON, VALID_JSON], min_interval_seconds=0, time_budget_seconds=100
        )

        client.generate_json("p", Answer)
        clock.now += 100

        with pytest.raises(LlmTimeBudgetExceeded) as exc_info:
            client.generate_json("p", Answer)

        assert isinstance(exc_info.value, LlmError)
        assert len(interactions.calls) == 1

    def test_stops_retrying_when_time_budget_runs_out(self) -> None:
        client, interactions, _ = _client(
            [_api_error(503)] * 10, min_interval_seconds=0, time_budget_seconds=5
        )

        with pytest.raises(LlmError) as exc_info:
            client.generate_json("p", Answer)

        # 2 秒待って再試行した後、次の 4 秒の待機は残り 3 秒を超えるため打ち切る
        assert len(interactions.calls) == 2
        assert "503" in str(exc_info.value)

    def test_does_not_retry_daily_quota_error(self) -> None:
        client, interactions, clock = _client([_api_error(429, DAILY_QUOTA_MESSAGE)])

        with pytest.raises(LlmQuotaExhausted) as exc_info:
            client.generate_json("p", Answer)

        assert isinstance(exc_info.value, LlmError)
        assert len(interactions.calls) == 1
        assert clock.sleeps == []

    def test_skips_later_calls_after_daily_quota_error(self) -> None:
        client, interactions, _ = _client(
            [_api_error(429, DAILY_QUOTA_MESSAGE), VALID_JSON], min_interval_seconds=0
        )

        with pytest.raises(LlmQuotaExhausted):
            client.generate_json("p", Answer)
        with pytest.raises(LlmQuotaExhausted):
            client.generate_json("p", Answer)

        assert len(interactions.calls) == 1  # 2 回目は API に送らない

    def test_still_retries_per_minute_rate_limit(self) -> None:
        client, interactions, _ = _client(
            [_api_error(429, "Rate limit exceeded (limit: 10 requests per minute)"), VALID_JSON],
            min_interval_seconds=0,
        )

        client.generate_json("p", Answer)

        assert len(interactions.calls) == 2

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


FALLBACK = "gemini-test-fallback"


def _models(interactions: FakeInteractions) -> list[str]:
    return [call["model"] for call in interactions.calls]


class TestGeminiClientFallback:
    def test_falls_back_after_retries_before_fallback(self) -> None:
        client, interactions, _ = _client(
            [_api_error(503), _api_error(503), VALID_JSON],
            fallback_models=(FALLBACK,),
            min_interval_seconds=0,
        )

        result = client.generate_json("p", Answer)

        assert result.items[0].id == "a1"
        assert _models(interactions) == ["gemini-test-flash", "gemini-test-flash", FALLBACK]
        assert interactions.calls[2]["input"] == "p"

    def test_later_calls_skip_failed_model(self) -> None:
        client, interactions, _ = _client(
            [_api_error(503), _api_error(503), VALID_JSON, VALID_JSON],
            fallback_models=(FALLBACK,),
            min_interval_seconds=0,
        )

        client.generate_json("p", Answer)
        client.generate_json("p", Answer)

        assert _models(interactions)[-1] == FALLBACK
        assert len(interactions.calls) == 4

    def test_daily_quota_switches_without_retry(self) -> None:
        client, interactions, clock = _client(
            [_api_error(429, DAILY_QUOTA_MESSAGE), VALID_JSON],
            fallback_models=(FALLBACK,),
            min_interval_seconds=0,
        )

        client.generate_json("p", Answer)

        assert _models(interactions) == ["gemini-test-flash", FALLBACK]
        assert clock.sleeps == []

    def test_last_model_uses_max_retries_and_is_tried_again_next_call(self) -> None:
        client, interactions, _ = _client(
            [_api_error(503)] * 5 + [VALID_JSON],
            fallback_models=(FALLBACK,),
            max_retries=2,
            min_interval_seconds=0,
        )

        with pytest.raises(LlmError) as exc_info:
            client.generate_json("p", Answer)
        client.generate_json("p", Answer)

        assert _models(interactions) == ["gemini-test-flash"] * 2 + [FALLBACK] * 4
        message = str(exc_info.value)
        assert FALLBACK in message
        assert "gemini-test-flash" in message  # 切り替え前に失敗したモデルも示す
        assert "503" in message

    def test_does_not_fall_back_on_client_error(self) -> None:
        client, interactions, _ = _client([_api_error(400)], fallback_models=(FALLBACK,))

        with pytest.raises(LlmError):
            client.generate_json("p", Answer)

        assert _models(interactions) == ["gemini-test-flash"]

    def test_does_not_fall_back_on_schema_mismatch(self) -> None:
        client, interactions, _ = _client(["not json"], fallback_models=(FALLBACK,))

        with pytest.raises(LlmResponseError):
            client.generate_json("p", Answer)

        assert _models(interactions) == ["gemini-test-flash"]

    def test_raises_quota_exhausted_when_all_models_hit_daily_quota(self) -> None:
        client, interactions, _ = _client(
            [_api_error(429, DAILY_QUOTA_MESSAGE)] * 2 + [VALID_JSON],
            fallback_models=(FALLBACK,),
            min_interval_seconds=0,
        )

        with pytest.raises(LlmQuotaExhausted):
            client.generate_json("p", Answer)
        with pytest.raises(LlmQuotaExhausted):
            client.generate_json("p", Answer)

        assert len(interactions.calls) == 2  # 2 回目は API に送らない

    def test_raises_llm_error_when_all_models_failed_for_mixed_reasons(self) -> None:
        client, interactions, _ = _client(
            [_api_error(503), _api_error(503), _api_error(429, DAILY_QUOTA_MESSAGE)],
            fallback_models=(FALLBACK,),
            min_interval_seconds=0,
        )

        with pytest.raises(LlmError) as exc_info:
            client.generate_json("p", Answer)

        assert not isinstance(exc_info.value, LlmQuotaExhausted)
        assert len(interactions.calls) == 3

    def test_counts_successful_calls_by_model(self) -> None:
        client, _, _ = _client(
            [VALID_JSON, _api_error(429, DAILY_QUOTA_MESSAGE), VALID_JSON, VALID_JSON],
            fallback_models=(FALLBACK,),
            min_interval_seconds=0,
        )

        for _ in range(3):
            client.generate_json("p", Answer)

        assert client.calls_by_model == {"gemini-test-flash": 1, FALLBACK: 2}

    def test_ignores_duplicate_models(self) -> None:
        client, _, _ = _client([], fallback_models=("gemini-test-flash", FALLBACK, FALLBACK))

        assert client.models == ("gemini-test-flash", FALLBACK)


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
