"""retry.py のテスト（タスク 6）。"""

from typing import Any

import httpx
import pytest
from google.genai import _interactions_errors as interactions_errors
from google.genai import errors

from briefbot.retry import (
    call_with_retry,
    is_daily_quota_error,
    is_transient_error,
    retry_delay_seconds,
)


def _api_error(code: int, details: list[dict[str, Any]] | None = None) -> errors.APIError:
    body: dict[str, Any] = {"error": {"code": code, "message": "m", "status": "S"}}
    if details is not None:
        body["error"]["details"] = details
    cls = errors.ServerError if code >= 500 else errors.ClientError
    return cls(code, body)


class TestIsTransientError:
    @pytest.mark.parametrize("code", [408, 429, 500, 502, 503, 504])
    def test_transient_api_errors(self, code: int) -> None:
        assert is_transient_error(_api_error(code))

    @pytest.mark.parametrize("code", [400, 401, 403, 404])
    def test_permanent_api_errors(self, code: int) -> None:
        assert not is_transient_error(_api_error(code))

    def test_daily_quota_api_error_is_not_transient(self) -> None:
        exc = errors.ClientError(
            429, {"error": {"code": 429, "message": "limit: 20 requests per day", "status": "S"}}
        )

        assert is_daily_quota_error(exc)
        assert not is_transient_error(exc)

    @pytest.mark.parametrize(
        "exc",
        [
            httpx.ReadTimeout("t"),
            httpx.ConnectError("c"),
            httpx.RemoteProtocolError("r"),
            TimeoutError(),
            ConnectionResetError(),
        ],
    )
    def test_transient_network_errors(self, exc: BaseException) -> None:
        assert is_transient_error(exc)

    @pytest.mark.parametrize("exc", [ValueError("x"), KeyError("k")])
    def test_other_errors_are_not_transient(self, exc: BaseException) -> None:
        assert not is_transient_error(exc)


class TestRetryDelaySeconds:
    def test_reads_retry_info_from_429(self) -> None:
        exc = _api_error(
            429, [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "33s"}]
        )

        assert retry_delay_seconds(exc) == 33.0

    def test_reads_fractional_delay(self) -> None:
        exc = _api_error(
            429, [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "1.5s"}]
        )

        assert retry_delay_seconds(exc) == 1.5

    @pytest.mark.parametrize(
        "exc",
        [
            _api_error(429),
            _api_error(429, [{"@type": "type.googleapis.com/google.rpc.QuotaFailure"}]),
            _api_error(
                429, [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "x"}]
            ),
            ValueError("x"),
        ],
    )
    def test_returns_none_when_absent(self, exc: BaseException) -> None:
        assert retry_delay_seconds(exc) is None


class _Flaky:
    def __init__(self, failures: list[BaseException], result: str = "ok") -> None:
        self.failures = list(failures)
        self.result = result
        self.calls = 0

    def __call__(self) -> str:
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return self.result


class TestCallWithRetry:
    def test_returns_immediately_on_success(self) -> None:
        sleeps: list[float] = []
        fn = _Flaky([])

        assert call_with_retry(fn, max_retries=4, sleep=sleeps.append) == "ok"
        assert fn.calls == 1
        assert sleeps == []

    def test_retries_transient_errors_with_exponential_backoff(self) -> None:
        sleeps: list[float] = []
        fn = _Flaky([_api_error(503), _api_error(503), httpx.ReadTimeout("t")])

        result = call_with_retry(
            fn, max_retries=4, initial_wait=2, max_wait=60, sleep=sleeps.append
        )

        assert result == "ok"
        assert fn.calls == 4
        assert sleeps == [2, 4, 8]

    def test_caps_wait_at_max_wait(self) -> None:
        sleeps: list[float] = []
        fn = _Flaky([_api_error(500)] * 4)

        call_with_retry(fn, max_retries=4, initial_wait=10, max_wait=25, sleep=sleeps.append)

        assert sleeps == [10, 20, 25, 25]

    def test_uses_retry_delay_from_server_when_longer(self) -> None:
        sleeps: list[float] = []
        retry_info = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "30s"}]
        fn = _Flaky([_api_error(429, retry_info)])

        call_with_retry(fn, max_retries=4, initial_wait=2, max_wait=60, sleep=sleeps.append)

        assert sleeps == [30]

    def test_reraises_after_max_retries(self) -> None:
        sleeps: list[float] = []
        fn = _Flaky([_api_error(503)] * 10)

        with pytest.raises(errors.ServerError):
            call_with_retry(fn, max_retries=4, sleep=sleeps.append)

        assert fn.calls == 5  # 初回 + 再試行 4 回
        assert len(sleeps) == 4

    def test_does_not_retry_permanent_errors(self) -> None:
        sleeps: list[float] = []
        fn = _Flaky([_api_error(400)])

        with pytest.raises(errors.ClientError):
            call_with_retry(fn, max_retries=4, sleep=sleeps.append)

        assert fn.calls == 1
        assert sleeps == []

    def test_stops_retrying_when_wait_exceeds_time_left(self) -> None:
        sleeps: list[float] = []
        remaining = [10.0]

        def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            remaining[0] -= seconds

        fn = _Flaky([_api_error(503)] * 10)

        with pytest.raises(errors.ServerError):
            call_with_retry(
                fn,
                max_retries=4,
                initial_wait=2,
                max_wait=60,
                sleep=sleep,
                time_left=lambda: remaining[0],
            )

        # 2 秒・4 秒は待てる（残り 4 秒）が、次の 8 秒は残り時間を超えるため打ち切る
        assert sleeps == [2, 4]
        assert fn.calls == 3

    def test_zero_retries_means_single_attempt(self) -> None:
        fn = _Flaky([_api_error(503)])

        with pytest.raises(errors.ServerError):
            call_with_retry(fn, max_retries=0, sleep=lambda _: None)

        assert fn.calls == 1

    def test_custom_retryable_predicate(self) -> None:
        fn = _Flaky([ValueError("again")])

        result = call_with_retry(
            fn,
            max_retries=1,
            is_retryable=lambda exc: isinstance(exc, ValueError),
            sleep=lambda _: None,
        )

        assert result == "ok"
        assert fn.calls == 2


def _interactions_error(
    code: int, details: list[dict[str, Any]] | None = None, *, message: str = "m"
) -> interactions_errors.APIStatusError:
    response = httpx.Response(code, request=httpx.Request("POST", "https://example.invalid"))
    error: dict[str, Any] = {"code": code, "message": message, "status": "S"}
    if details is not None:
        error["details"] = details
    return interactions_errors.APIStatusError(
        f"Error code: {code}", response=response, body=[{"error": error}]
    )


class TestInteractionsApiErrors:
    @pytest.mark.parametrize("code", [408, 429, 500, 503])
    def test_transient_status_errors(self, code: int) -> None:
        assert is_transient_error(_interactions_error(code))

    @pytest.mark.parametrize("code", [400, 401, 403, 404])
    def test_permanent_status_errors(self, code: int) -> None:
        assert not is_transient_error(_interactions_error(code))

    def test_daily_quota_429_is_not_transient(self) -> None:
        exc = _interactions_error(
            429,
            message="Rate limit exceeded for model m (limit: 20 requests per day on Free Tier).",
        )

        assert is_daily_quota_error(exc)
        assert not is_transient_error(exc)

    def test_daily_quota_detected_from_quota_failure(self) -> None:
        exc = _interactions_error(
            429,
            [
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}
                    ],
                }
            ],
        )

        assert is_daily_quota_error(exc)
        assert not is_transient_error(exc)

    def test_per_minute_429_is_still_transient(self) -> None:
        exc = _interactions_error(
            429,
            [
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}
                    ],
                }
            ],
            message="Rate limit exceeded (limit: 10 requests per minute).",
        )

        assert not is_daily_quota_error(exc)
        assert is_transient_error(exc)

    def test_per_day_message_on_other_status_is_not_daily_quota(self) -> None:
        exc = _interactions_error(503, message="try again per day")

        assert not is_daily_quota_error(exc)

    def test_connection_and_timeout_errors_are_transient(self) -> None:
        request = httpx.Request("POST", "https://example.invalid")

        assert is_transient_error(interactions_errors.APIConnectionError(request=request))
        assert is_transient_error(interactions_errors.APITimeoutError(request))

    def test_reads_retry_info_from_body(self) -> None:
        exc = _interactions_error(
            429, [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "12s"}]
        )

        assert retry_delay_seconds(exc) == 12.0
