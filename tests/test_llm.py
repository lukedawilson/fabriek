"""build_llm tests. LLM is an SDK network class - mocking it is permitted."""

from unittest.mock import patch

import httpx
import pytest
from litellm.exceptions import (
    APIError,
    AuthenticationError,
    BadGatewayError,
    BadRequestError,
    ContextWindowExceededError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    UnprocessableEntityError,
)
from openhands.sdk.llm.exceptions import (
    LLMNoResponseError,
    LLMRateLimitError,
)
from openhands.sdk.llm.message import Message, MessageToolCall, TextContent
from openhands.sdk.llm.utils.model_features import get_features

from fabriek.core.config import LlmConfig
from fabriek.engine.llm import build_llm
from fabriek.engine.secrets import SecretResolutionError

KEY = "AGENT_ENGINE_TEST_KEY"


def _cfg(**kw):
    return LlmConfig(**({"model": "openai/deepseek-flash", "api_key_env": KEY} | kw))


class TestBuildLlm:
    def test_missing_api_key_env_raises_naming_the_var(self, monkeypatch):
        """Fail fast naming the missing var - never fall back to another key."""
        monkeypatch.delenv(KEY, raising=False)
        with pytest.raises(SecretResolutionError, match=KEY):
            build_llm(_cfg())

    def test_builds_llm_from_config(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            result = build_llm(_cfg(base_url="https://api.deepseek.com"))

        assert result is mock_cls.return_value
        kw = mock_cls.call_args.kwargs
        assert kw["model"] == "openai/deepseek-flash"
        assert kw["api_key"] == "sk-test"
        assert kw["base_url"] == "https://api.deepseek.com"
        assert kw["timeout"] is None  # opinionated no-timeout default

    def test_timeout_passed_through_when_set(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            build_llm(_cfg(timeout=30))

        assert mock_cls.call_args.kwargs["timeout"] == 30

    def test_builds_llm_from_profile_cfg(self, monkeypatch):
        """054 (D6): a named profile is a full LlmConfig - model, endpoint,
        key, effort all come from the profile, never the default block."""
        monkeypatch.setenv("REVIEW_KEY", "sk-review")
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            build_llm(LlmConfig(
                model="openai/deepseek-flash",
                base_url="https://api.deepseek.com",
                api_key_env="REVIEW_KEY",
                reasoning_effort="xhigh"))

        kw = mock_cls.call_args.kwargs
        assert kw["model"] == "openai/deepseek-flash"
        assert kw["api_key"] == "sk-review"
        assert kw["base_url"] == "https://api.deepseek.com"
        assert kw["reasoning_effort"] == "xhigh"


class TestReasoningEffortResolution:
    """054 (D6): step value wins, else the effective profile's value, else
    off. reasoning_effort is always passed (None when unset), so the SDK
    "high" default can never engage."""

    def test_step_override_wins_over_profile(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            build_llm(_cfg(reasoning_effort="low"), reasoning_effort="xhigh")

        assert mock_cls.call_args.kwargs["reasoning_effort"] == "xhigh"

    def test_profile_value_applies_without_step_override(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            build_llm(_cfg(reasoning_effort="medium"))

        assert mock_cls.call_args.kwargs["reasoning_effort"] == "medium"

    def test_unset_everywhere_passes_none(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            build_llm(_cfg())

        assert mock_cls.call_args.kwargs["reasoning_effort"] is None

    def test_none_profile_value_is_passed_through(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            build_llm(_cfg(reasoning_effort="none"))

        assert mock_cls.call_args.kwargs["reasoning_effort"] == "none"


class TestReasoningPassback:
    """054 (D8): reasoning passback is config-gated, never model-name-gated.
    The engine does not consult SEND_REASONING_CONTENT_MODELS; the gate is
    the LLM instance's engine-configured reasoning_effort."""

    def test_deepseek_v4_pro_no_longer_name_list_registered(self):
        """Shim 1 is removed: the engine no longer mutates the SDK name
        list, so deepseek-v4-pro is not in it."""
        assert get_features("openai/deepseek-v4-pro").send_reasoning_content is False

    def test_gate_on_plain_assistant_message_keeps_reasoning(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        llm = build_llm(_cfg(reasoning_effort="medium"))
        msg = Message(role="assistant", content=[TextContent(text="391")],
                      reasoning_content="17*23 = 17*20 + 17*3")

        (out,) = llm.format_messages_for_llm([msg])

        assert out["reasoning_content"] == "17*23 = 17*20 + 17*3"

    def test_gate_on_multi_tool_call_turn_repairs_passback(self, monkeypatch):
        """OpenHands SDK splits a multi-tool-call turn into one assistant
        message per call and carries reasoning_content only on the first
        (agent.step: `... if i == 0 else None`). The engine repairs the
        serialized history: later messages in the turn borrow the first
        message's reasoning."""
        monkeypatch.setenv(KEY, "sk-test")
        llm = build_llm(_cfg(reasoning_effort="medium"))
        messages = [
            Message(role="assistant", content=[TextContent(text="reading")],
                    tool_calls=[MessageToolCall(
                        id="call_1", name="read_file",
                        arguments='{"path":"a.md"}', origin="completion")],
                    reasoning_content="need both files"),
            Message(role="tool", tool_call_id="call_1", name="read_file",
                    content=[TextContent(text="a contents")]),
            Message(role="assistant", content=[TextContent(text="")],
                    tool_calls=[MessageToolCall(
                        id="call_2", name="read_file",
                        arguments='{"path":"b.md"}', origin="completion")],
                    reasoning_content=None),
            Message(role="tool", tool_call_id="call_2", name="read_file",
                    content=[TextContent(text="b contents")]),
        ]

        out = llm.format_messages_for_llm(messages)

        assert out[0]["reasoning_content"] == "need both files"
        assert out[2]["reasoning_content"] == "need both files"

    def test_gate_on_borrowed_reasoning_resets_at_user_turn(self, monkeypatch):
        """The repair borrows within a turn only: after a user message, a
        tool-call message without its own reasoning gets none."""
        monkeypatch.setenv(KEY, "sk-test")
        llm = build_llm(_cfg(reasoning_effort="medium"))
        messages = [
            Message(role="assistant", content=[TextContent(text="")],
                    tool_calls=[MessageToolCall(
                        id="call_1", name="read_file",
                        arguments='{"path":"a.md"}', origin="completion")],
                    reasoning_content="turn one reasoning"),
            Message(role="tool", tool_call_id="call_1", name="read_file",
                    content=[TextContent(text="a contents")]),
            Message(role="user", content=[TextContent(text="next question")]),
            Message(role="assistant", content=[TextContent(text="")],
                    tool_calls=[MessageToolCall(
                        id="call_2", name="read_file",
                        arguments='{"path":"b.md"}', origin="completion")],
                    reasoning_content=None),
            Message(role="tool", tool_call_id="call_2", name="read_file",
                    content=[TextContent(text="b contents")]),
        ]

        out = llm.format_messages_for_llm(messages)

        assert out[0]["reasoning_content"] == "turn one reasoning"
        assert "reasoning_content" not in out[3]

    def test_gate_off_with_reasoning_in_history_raises(self, monkeypatch):
        """054 (D12): absent effort = reasoning off; a history that still
        carries reasoning_content fails fast instead of sending a doomed
        request."""
        monkeypatch.setenv(KEY, "sk-test")
        llm = build_llm(_cfg())
        msg = Message(role="assistant", content=[TextContent(text="x")],
                      reasoning_content="some reasoning")

        with pytest.raises(RuntimeError, match="reasoning off"):
            llm.format_messages_for_llm([msg])

    def test_gate_off_none_effort_with_reasoning_raises(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        llm = build_llm(_cfg(reasoning_effort="none"))
        msg = Message(role="assistant", content=[TextContent(text="x")],
                      reasoning_content="some reasoning")

        with pytest.raises(RuntimeError, match="reasoning off"):
            llm.format_messages_for_llm([msg])

    def test_gate_off_error_names_model_and_fix(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        llm = build_llm(_cfg())
        msg = Message(role="assistant", content=[TextContent(text="x")],
                      reasoning_content="some reasoning")

        with pytest.raises(RuntimeError) as excinfo:
            llm.format_messages_for_llm([msg])

        text = str(excinfo.value)
        assert "openai/deepseek-flash" in text
        assert "reasoning_effort" in text
        assert "non-thinking model" in text

    def test_gate_off_without_reasoning_sends_clean_request(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        llm = build_llm(_cfg())
        msg = Message(role="assistant", content=[TextContent(text="x")])

        (out,) = llm.format_messages_for_llm([msg])

        assert "reasoning_content" not in out


class TestFileBackedKeyAndHeaders:
    """058 (D2/D3): a file-backed api_key_secret resolves host-side and
    headers forward verbatim as ``extra_headers``."""

    HEADERS = {
        "Copilot-Integration-Id": "vscode-chat",
        "Editor-Version": "vscode/1.94.0",
        "Openai-Intent": "conversation-panel",
    }

    def _secret_cfg(self, token_path, **kw):
        return LlmConfig(
            model="gpt-4o-mini",
            base_url="https://api.githubcopilot.com",
            api_key_secret={
                "from": "file", "key": str(token_path),
                "json_key": "access_token"},
            headers=self.HEADERS,
            **kw)

    def _write_token(self, tmp_path):
        path = tmp_path / "auth" / "copilot.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"access_token": "ghu_test"}', encoding="utf-8")
        return path

    def test_file_secret_resolves_to_api_key(self, tmp_path):
        cfg = self._secret_cfg(self._write_token(tmp_path))
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            build_llm(cfg)
        assert mock_cls.call_args.kwargs["api_key"] == "ghu_test"

    def test_missing_secret_file_names_login_command(self, tmp_path):
        cfg = self._secret_cfg(tmp_path / "missing.json")
        with pytest.raises(SecretResolutionError, match="copilot-login"):
            build_llm(cfg)

    def test_headers_forwarded_verbatim(self, tmp_path):
        cfg = self._secret_cfg(self._write_token(tmp_path))
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            build_llm(cfg)
        assert mock_cls.call_args.kwargs["extra_headers"] == self.HEADERS

    def test_default_headers_are_empty(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            build_llm(_cfg())
        assert mock_cls.call_args.kwargs["extra_headers"] == {}

    def test_env_key_still_works_without_secret(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        with patch("fabriek.engine.llm.LLM") as mock_cls:
            build_llm(_cfg())
        assert mock_cls.call_args.kwargs["api_key"] == "sk-test"


def _error_response(status_code: int) -> httpx.Response:
    request = httpx.Request("POST", "https://provider.test/v1/chat")
    return httpx.Response(status_code, request=request)


class TestProviderErrorRetryClassification:
    """The SDK retries only a closed exception tuple, so other provider
    errors (for example HTTP 499) fell through as generic APIError and were
    never retried. The engine inverts the check at the SDK retry boundary for
    provider errors: retry everything except deterministic client errors, and
    never retry non-provider exceptions."""

    def _llm(self, monkeypatch):
        monkeypatch.setenv(KEY, "sk-test")
        llm = build_llm(_cfg())
        llm.num_retries = 3
        llm.retry_multiplier = 0
        llm.retry_min_wait = 0
        llm.retry_max_wait = 0
        return llm

    def _messages(self):
        return [Message(role="user", content=[TextContent(text="hello")])]

    def _transport_raises(self, monkeypatch, exc):
        calls = []

        def _fail(_self, **kwargs):
            calls.append(kwargs)
            raise exc

        monkeypatch.setattr(
            "fabriek.engine.llm._ORIGINAL_TRANSPORT_CALL", _fail)
        return calls

    def test_unclassified_provider_error_is_retried_and_raised_unchanged(
            self, monkeypatch):
        err = APIError(
            status_code=499,
            message="Error code: 499 - request closed before completion",
            llm_provider="openai",
            model="deepseek-flash")
        llm = self._llm(monkeypatch)
        calls = self._transport_raises(monkeypatch, err)

        with pytest.raises(APIError) as excinfo:
            llm.completion(self._messages())

        assert len(calls) == 3
        assert excinfo.value is err
        assert "Error code: 499" in str(excinfo.value)

    @pytest.mark.parametrize("exc", [
        APIError(status_code=400, message="bad request",
                 llm_provider="openai", model="m"),
        APIError(status_code=405, message="method not allowed",
                 llm_provider="openai", model="m"),
        APIError(status_code=413, message="payload too large",
                 llm_provider="openai", model="m"),
        APIError(status_code=415, message="unsupported media type",
                 llm_provider="openai", model="m"),
        BadRequestError(message="invalid input", model="m",
                        llm_provider="openai"),
        ContextWindowExceededError(message="prompt is too long", model="m",
                                   llm_provider="openai"),
        AuthenticationError(message="bad credentials", llm_provider="openai",
                            model="m"),
        PermissionDeniedError(message="no permission", llm_provider="openai",
                              model="m", response=_error_response(403)),
        NotFoundError(message="missing model", model="m",
                      llm_provider="openai"),
        UnprocessableEntityError(message="unprocessable", model="m",
                                 llm_provider="openai",
                                 response=_error_response(422)),
    ], ids=[
        "api-error-400", "api-error-405", "api-error-413", "api-error-415",
        "bad-request", "context-window", "authentication", "permission-denied",
        "not-found", "unprocessable-entity",
    ])
    def test_deterministic_client_error_is_not_retried(self, monkeypatch, exc):
        llm = self._llm(monkeypatch)
        calls = self._transport_raises(monkeypatch, exc)

        with pytest.raises(Exception):
            llm.completion(self._messages())

        assert len(calls) == 1

    def test_bad_gateway_error_is_retried(self, monkeypatch):
        err = BadGatewayError(message="Bad Gateway", llm_provider="openai",
                              model="m")
        llm = self._llm(monkeypatch)
        calls = self._transport_raises(monkeypatch, err)

        with pytest.raises(BadGatewayError) as excinfo:
            llm.completion(self._messages())

        assert len(calls) == 3
        assert excinfo.value is err

    def test_non_provider_listed_exception_still_retried(self, monkeypatch):
        err = LLMNoResponseError("empty response")
        llm = self._llm(monkeypatch)
        calls = self._transport_raises(monkeypatch, err)

        with pytest.raises(LLMNoResponseError):
            llm.completion(self._messages())

        assert len(calls) == 3

    def test_sdk_retry_list_still_retries_rate_limit(self, monkeypatch):
        err = RateLimitError(message="slow down", llm_provider="openai",
                             model="m")
        llm = self._llm(monkeypatch)
        calls = self._transport_raises(monkeypatch, err)

        with pytest.raises(LLMRateLimitError):
            llm.completion(self._messages())

        assert len(calls) == 3

    def test_non_provider_exception_is_not_retried(self, monkeypatch):
        err = AssertionError("engine bug")
        llm = self._llm(monkeypatch)
        calls = self._transport_raises(monkeypatch, err)

        with pytest.raises(AssertionError) as excinfo:
            llm.completion(self._messages())

        assert len(calls) == 1
        assert excinfo.value is err

    def test_responses_path_retries_unclassified_provider_error(
            self, monkeypatch):
        err = APIError(
            status_code=499,
            message="Error code: 499 - request closed before completion",
            llm_provider="openai",
            model="deepseek-flash")
        llm = self._llm(monkeypatch)
        calls = []

        def _fail(**kwargs):
            calls.append(kwargs)
            raise err

        monkeypatch.setattr(
            "openhands.sdk.llm.llm.litellm_responses", _fail)

        with pytest.raises(APIError) as excinfo:
            llm.responses(self._messages())

        assert len(calls) == 3
        assert excinfo.value is err
