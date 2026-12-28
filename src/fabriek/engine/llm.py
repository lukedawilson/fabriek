"""LLM construction from pipeline config. Fail fast on a missing key -
never fall back to another env var (no silent fallbacks)."""

import os

from litellm.exceptions import (
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    PermissionDeniedError,
    UnprocessableEntityError,
)
from openai import APIError as ProviderAPIError
from openhands.sdk import LLM
from openhands.sdk.llm.utils import retry_mixin
from tenacity import retry_if_exception

from fabriek.core.config import LlmConfig
from fabriek.engine.provider_wire import (adapter_for,
                                                   merge_choices,
                                                   validate_response_shape,
                                                   validate_string_tool_results,
                                                   validate_tool_call_pairing)
from fabriek.engine.secrets import (
    SecretResolutionError, resolve_secret_spec)

# 054 (D8): reasoning passback is config-gated, never name-list-gated. The
# SDK gates reasoning_content passback on a closed model-name list
# (SEND_REASONING_CONTENT_MODELS) the engine never consults; instead each
# LLM instance carries the engine-resolved effort on
# ``_fabriek_reasoning_effort`` and the serializer below gates
# passback on it. Gate on = the effort is set and not "none"; gate off =
# reasoning is stripped and, when history still carries reasoning_content,
# a clear engine error fires before the doomed request is sent (D12).
_ORIGINAL_FORMAT_MESSAGES = LLM.format_messages_for_llm


def _reasoning_gate_on(llm: LLM) -> bool:
    """The engine-configured effort for this instance, if any. The SDK's own
    ``reasoning_effort`` field defaults to "high", so a direct (non-engine)
    instance would read as gate-on; the dedicated attribute is only set by
    ``build_llm``, keeping absent effort = reasoning off."""
    effort = getattr(llm, "_fabriek_reasoning_effort", None)
    return effort is not None and effort != "none"


def _reasoning_stripped_error(llm: LLM) -> RuntimeError:
    """054 (D12): gate off while the conversation still carries
    reasoning_content - a request that strips it would 400 at the provider."""
    effort = getattr(llm, "_fabriek_reasoning_effort", None)
    return RuntimeError(
        f"model {llm.model!r} is configured with reasoning off "
        f"(reasoning_effort={effort!r}) but the conversation history carries "
        "reasoning_content that would be stripped from the request. Set "
        "'reasoning_effort' (low/medium/high/xhigh) on the step or its llm "
        "profile, use 'none' only where the provider honors it, or use a "
        "non-thinking model."
    )


def _with_billing_prefix(llm: LLM, out: list[dict]) -> list[dict]:
    """Claude subscription policy (provider_wire.py): the gateway demands an
    ``x-anthropic-billing-header`` entry in the FIRST system text block of
    every request (else 429). The adapter-carried prefix lands as its own
    system dict at index 0, ahead of the pipeline's real system prompt;
    litellm preserves system-message order into the Messages API body."""
    prefix = getattr(llm, "_fabriek_system_prefix", None)
    if prefix:
        out.insert(0, {"role": "system", "content": prefix})
    return out


if not getattr(_ORIGINAL_FORMAT_MESSAGES, "_fabriek_reasoning_repair", False):
    def _config_gated_reasoning_serializer(self, messages: list) -> list[dict]:
        """The engine-owned reasoning passback serializer (054 D8).

        Gate on: every assistant message that carries reasoning_content
        writes it back (the SDK only does so for listed models and only on
        the first message of a split tool-call turn), and a tool-call
        message without its own reasoning borrows the turn's last reasoning
        (reset on user turns). Gate off: reasoning is stripped from the
        outgoing request and, if history still carries reasoning_content,
        the D12 error fires instead of sending a doomed request.
        """
        out = _ORIGINAL_FORMAT_MESSAGES(self, messages)
        if not _reasoning_gate_on(self):
            for d in out:
                d.pop("reasoning_content", None)
            if any(getattr(m, "reasoning_content", None) for m in messages):
                raise _reasoning_stripped_error(self)
            validate_string_tool_results(
                messages, out, forced=bool(self.force_string_serializer))
            return _with_billing_prefix(self, out)

        last = None
        for msg, d in zip(messages, out):
            if msg.role == "user":
                last = None
                continue
            if msg.role != "assistant":
                continue
            rc = getattr(msg, "reasoning_content", None)
            if msg.tool_calls:
                if rc is not None:
                    last = rc
                if last is not None:
                    d["reasoning_content"] = last
            elif rc:
                d["reasoning_content"] = rc
        validate_string_tool_results(
            messages, out, forced=bool(self.force_string_serializer))
        return _with_billing_prefix(self, out)

    _config_gated_reasoning_serializer._fabriek_reasoning_repair = True
    LLM.format_messages_for_llm = _config_gated_reasoning_serializer


_ORIGINAL_COMPLETION = LLM.completion
_ORIGINAL_RESPONSES = LLM.responses


def _wire_checked_completion(self, messages, *args, **kwargs):
    """D-2 before the request, D-1 on the surfaced response (chat path)."""
    validate_tool_call_pairing(messages)
    response = _ORIGINAL_COMPLETION(self, messages, *args, **kwargs)
    validate_response_shape(response)
    return response


def _wire_checked_responses(self, messages, *args, **kwargs):
    """D-2 before the request; D-1 where the Responses shape exposes it."""
    validate_tool_call_pairing(messages)
    response = _ORIGINAL_RESPONSES(self, messages, *args, **kwargs)
    validate_response_shape(response)
    return response


if not getattr(LLM.completion, "_fabriek_wire_checked", False):
    _wire_checked_completion._fabriek_wire_checked = True
    LLM.completion = _wire_checked_completion

if not getattr(LLM.responses, "_fabriek_wire_checked", False):
    _wire_checked_responses._fabriek_wire_checked = True
    LLM.responses = _wire_checked_responses


# The Copilot gateway splits Anthropic-model turns across multiple choices
# (narration-only choice + one choice per tool call); the SDK reads only
# choices[0] inside LLM.completion, so the merge must happen BEFORE that read,
# at the _transport_call boundary where the litellm ModelResponse is built.
_ORIGINAL_TRANSPORT_CALL = LLM._transport_call


def _merge_checked_transport_call(self, **kwargs):
    ret = _ORIGINAL_TRANSPORT_CALL(self, **kwargs)
    if getattr(self, "_fabriek_merge_choices", False):
        merge_choices(ret)
    return ret


if not getattr(LLM._transport_call, "_fabriek_merge_checked", False):
    _merge_checked_transport_call._fabriek_merge_checked = True
    LLM._transport_call = _merge_checked_transport_call


# The SDK retries only a closed exception tuple (LLM_RETRY_EXCEPTIONS), so
# provider failures that litellm does not map to a listed type (for example
# HTTP 499, which becomes a generic APIError) fail immediately instead of
# being retried. Invert the check at the SDK retry boundary, scoped to
# provider errors: every provider API error is retried unless it is a
# deterministic client error. Non-provider exceptions and the SDK's existing
# retry tuple keep their original classification. See COMPAT-SHIMS.md.
_NON_RETRYABLE_PROVIDER_ERRORS = (
    # BadRequestError covers ContextWindowExceededError and
    # ContentPolicyViolationError.
    BadRequestError,
    AuthenticationError,
    PermissionDeniedError,
    NotFoundError,
    UnprocessableEntityError,
)
_NON_RETRYABLE_HTTP_STATUS_CODES = frozenset(
    {400, 401, 403, 404, 405, 413, 415, 422})


def _is_retryable_provider_error(exc: BaseException) -> bool:
    # litellm's provider exceptions all subclass openai.APIError (the generic
    # litellm.exceptions.APIError is one of them, and status-mapped errors
    # such as BadGatewayError subclass openai.APIStatusError directly).
    if not isinstance(exc, ProviderAPIError):
        return False
    if isinstance(exc, _NON_RETRYABLE_PROVIDER_ERRORS):
        return False
    status_code = getattr(exc, "status_code", None)
    if (isinstance(status_code, int)
            and status_code in _NON_RETRYABLE_HTTP_STATUS_CODES):
        return False
    return True


_ORIGINAL_RETRY_IF_EXCEPTION_TYPE = retry_mixin.retry_if_exception_type


def _fabriek_retry_if_exception_type(exception_types):
    def _predicate(exc: BaseException) -> bool:
        return (isinstance(exc, exception_types)
                or _is_retryable_provider_error(exc))

    return retry_if_exception(_predicate)


if not getattr(retry_mixin.retry_if_exception_type,
               "_fabriek_provider_error_retry", False):
    _fabriek_retry_if_exception_type._fabriek_provider_error_retry = True
    retry_mixin.retry_if_exception_type = _fabriek_retry_if_exception_type


def resolve_api_key(cfg: LlmConfig, environ=None) -> str:
    """Resolve the configured host-side key: the existing env mechanism, or
    the file-backed secret spec. Missing values fail fast naming the fix."""
    if cfg.api_key_secret is not None:
        try:
            return resolve_secret_spec(cfg.api_key_secret, environ)
        except SecretResolutionError as e:
            raise SecretResolutionError(f"llm api_key_secret: {e}") from e
    api_key = os.environ.get(cfg.api_key_env)
    if not api_key:
        raise SecretResolutionError(
            f"{cfg.api_key_env} environment variable is required")
    return api_key


def build_llm(cfg: LlmConfig, reasoning_effort: str | None = None) -> LLM:
    api_key = resolve_api_key(cfg)
    # 054 (D6): a step's value wins, else the effective profile's value, else
    # off. reasoning_effort is always passed (None when unset) so the SDK
    # "high" default cannot engage; absent effort = reasoning off.
    effort = reasoning_effort if reasoning_effort is not None else cfg.reasoning_effort
    # Gateway policy (provider_wire.py): the Copilot gateway silently drops
    # ARRAY-encoded tool-result content, so Copilot-configured instances
    # force the SDK's documented string content serializer. The Claude
    # subscription endpoint keeps the SDK default (None = auto-detect by
    # model registry) and carries the billing-header system prefix instead.
    adapter = adapter_for(cfg.base_url)
    llm = LLM(
        model=cfg.model,
        api_key=api_key,
        base_url=cfg.base_url,
        timeout=cfg.timeout,  # policy: no LLM timeout unless explicitly set
        reasoning_effort=effort,
        extra_headers=dict(cfg.headers),
        force_string_serializer=adapter.force_string_serializer if adapter else None,
    )
    llm._fabriek_reasoning_effort = effort
    llm._fabriek_merge_choices = (
        adapter.merge_choices if adapter else False)
    llm._fabriek_system_prefix = (
        adapter.system_prefix if adapter else None)
    return llm
