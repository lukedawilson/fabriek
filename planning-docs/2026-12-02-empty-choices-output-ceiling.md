# Empty-choices responses on the Copilot gateway (output ceiling)

Status: investigation notes plus proposal outlines. No decision taken, no
implementation started. Captured 2026-12-02 during a consumer run; the run
was killed manually and the review step's reasoning effort was dropped.

## What was observed

A consumer pipeline, review step, `openai/claude-opus-5.5` through the
Copilot gateway (`https://api.githubcopilot.com`), `reasoning_effort: xhigh`.
Two log lines, in order. The first is wrapped for width and has the ids
elided; every other field is as logged.

```
ERROR    Response choices is less than 1. Response: ModelResponse(
  id='msg_...', model='claude-opus-5.5', object='chat.completion',
  choices=[], usage=Usage(completion_tokens=16000, prompt_tokens=190024,
  total_tokens=206024, ... completion_tokens_details=None,
  prompt_tokens_details=PromptTokensDetailsWrapper(cached_tokens=188817)),
  copilot_usage={'token_details': [
    {'model': 'claude-opus-5.5', 'token_type': 'input', 'token_count': 2},
    {'model': 'claude-opus-5.5', 'token_type': 'cache_read', 'token_count': 188817},
    {'model': 'claude-opus-5.5', 'token_type': 'cache_write', 'token_count': 1205},
    {'model': 'claude-opus-5.5', 'token_type': 'output', 'token_count': 16000}],
   'total_nano_aiu': 36379640000}). Attempt #1 | You can customize retry values in the configuration.

WARNING  LLMNoResponseError with temperature=0, setting temperature to 1.0 for next attempt.
```

The gateway answered HTTP 200 with a well-formed body carrying `usage` and
`copilot_usage`, and zero choices.

## Evidence (each fact with how it was established)

| Fact | Source |
|---|---|
| The error is raised by the OpenHands SDK, not litellm or fabriek: `if not resp.get("choices") or len(resp["choices"]) < 1: raise LLMNoResponseError(...)` | read `.venv/lib/python3.12/site-packages/openhands/sdk/llm/llm.py:833-838` |
| The raise sits inside the SDK's retry boundary, and `LLMNoResponseError` is a retried class | `llm.py:109-116` (`LLM_RETRY_EXCEPTIONS`), `llm.py:804-810` (decorator) |
| Retries default to 5 attempts, multiplier 8.0, min wait 8s, max wait 64s, so ~8/16/32/64s of sleeping across 4 retries | `llm.py:220-223`; `tenacity.wait_exponential` usage in `openhands/sdk/llm/utils/retry_mixin.py:75-85` |
| The `Attempt #1` wording is the SDK's own `log_retry_attempt` | `retry_mixin.py:124-128` |
| The temperature bump mutates `retry_state.kwargs`, which is empty because `_one_attempt()` is called with no kwargs, so `kwargs.get("temperature", 0)` always reads 0 and the retry then merges `temperature=1.0` over the call kwargs | `retry_mixin.py:58-73`; `llm.py:815-816` (`final_kwargs = {**call_kwargs, **retry_kwargs}`) |
| For this model the original request carries no temperature at all: `select_chat_options` pops it for reasoning models that are not Gemini | `openhands/sdk/llm/options/chat_options.py:36-46` |
| Probed outgoing options for `openai/claude-opus-5.5` + `xhigh` against the Copilot base URL: `{'max_completion_tokens': 64000, 'reasoning_effort': 'xhigh'}`, `max_output_tokens 64000`, `max_input_tokens 200000`, `num_retries 5` | probe script in "Probe commands" below |
| The 16000 output ceiling therefore came from the gateway, not the client budget: the client asked for 64000 | same probe plus the logged `usage` |
| fabriek does not override retries or temperature: `build_llm` passes only model, key, base_url, timeout, reasoning_effort, extra_headers, force_string_serializer | `src/fabriek/engine/llm.py:170-196` |
| `LlmConfig` has no output-token field and `extra="forbid"`, so a pipeline cannot raise the ceiling | `src/fabriek/core/config.py:624-650` |
| The engine's response check never sees this response: `_wire_checked_completion` calls `_ORIGINAL_COMPLETION` first, so `validate_response_shape` only runs on a successful return | `src/fabriek/engine/llm.py:112-117` |
| The Copilot multi-choice merge cannot manufacture an empty response (it returns early below 2 choices) | `src/fabriek/engine/provider_wire.py`, `merge_choices` |
| After the SDK's retries are exhausted the exception leaves `conv.run()`, `stages.py` catches it, redacts the traceback, writes `last-error.md` and returns `AgentResult(ok=False)` | `src/fabriek/engine/stages.py:269-283` |
| A step that fails lands on its `on_fail` route: a retry route consumes a pipeline attempt (`max_attempts` default 3) and re-runs the step from scratch | `src/fabriek/core/config.py:672`; `src/fabriek/core/failure.py:1-7` |
| The failed attempt's usage is reported to telemetry before the raise, so every attempt is billed even though the turn produced nothing | `llm.py:829` (`self._telemetry.on_response(resp)`) before the length check |
| Billed per failed attempt: `total_nano_aiu` 36,379,640,000 for one attempt (16000 output + 188817 cache-read + 1205 cache-write + 2 input) | observed log line |
| The SDK ships a condenser and a force-condense entry point, but fabriek configures none and the agent factory is the SDK's `agent_definition_to_factory` | `local_conversation.py:957`; `src/fabriek/engine/agents.py:70-106` |

## Causal model

1. The review step's history is 190,024 prompt tokens against a 200,000
   context window, so about 10k of headroom remains.
2. The client asks for up to 64,000 output tokens and `xhigh` reasoning.
3. The gateway answers with exactly 16,000 completion tokens and no choice
   at all, which means no narration, no tool call, and nothing the SDK can
   turn into a `Message`.
4. Exactly 16,000, a round number, with the client asking 64,000, reads as a
   gateway-side output ceiling, not a natural stop. The whole budget was
   spent before any visible content was produced, which at `xhigh` on a
   190k-token prompt is most consistent with the turn dying inside thinking.
5. The SDK treats this as the Gemini empty-response case: it retries with the
   same 64,000-token request and `temperature` forced to 1.0. Temperature
   does not create output headroom, and the gateway ceiling is unchanged, so
   the retry has the same chance of dying in thinking as the first attempt.

Not established: whether the gateway drops the choice because thinking
consumed the cap, because its own internal streaming buffer broke, or
because it clamps the requested 64k to 16k and then fails to assemble a
choice. Distinguishing these needs a probe (below).

## Why the current failure is expensive

- Up to 5 attempts per turn, each billed a full output budget (~36.4k
  nano-AIU per attempt in the observed log), before the step fails.
- The SDK's five attempts present as one opaque error line whose message
  embeds the entire response repr, so the consumer sees 190k-token noise
  instead of a diagnosable cause.
- When the retries do exhaust, the step fails structurally and the pipeline
  either re-runs the whole step (rebuilding a 190k context) or stops.

## Constraints on any fix

- The response is raised away before fabriek's D-1 checks (`validate_response_shape`)
  ever see it, so any detection has to happen at `_transport_call` or later
  after the exception is raised.
- The client already requests 64,000 output tokens. Raising the request
  ceiling cannot help. Lowering it cannot help either, since the model used
  all 16,000.
- Temperature-based recovery is a no-op for this shape and is not even part
  of the original request for reasoning models.
- Any capability claim about the gateway (streaming behaviour, per-model
  ceiling, another model avoiding the shape) is unverified until probed
  against the live endpoint, consistent with the repo's validated-model rule.

## Proposal outlines

These are options, not decisions. Each states where it would live, what it
costs, and what is still unproven.

### Fail early

**P1. Detect the doomed shape at the transport seam, stop the loop.**
The `_transport_call` wrapper already exists for the Copilot multi-choice
merge (`src/fabriek/engine/llm.py:141-153`), so the empty `ModelResponse`
with its `usage` is visible there. Detect "zero choices, no finish shape,
`completion_tokens` at or near the requested or observed ceiling", then
raise an engine exception that tenacity does not retry (it is not in
`LLM_RETRY_EXCEPTIONS`). Registered in `COMPAT-SHIMS.md` with a canary.
Cost: one more shim, one more canary test. Unproven: that a non-SDK
exception raised from the transport seam propagates cleanly through
`LLM.completion` without the SDK's exception mapping rewrapping it.

**P2. A typed failure class and a useful message.**
Extend `FailureClass` (`src/fabriek/core/failure.py:14-21`) with something
like `OUTPUT_CEILING`, and write the structural report with model, effort,
prompt tokens, cached tokens, completion tokens and the ceiling, instead of
the SDK's stringification of the whole response. Today the class vocabulary
is completion-shape oriented (`no_actions`, `no_verdict_tool`,
`invalid_verdict_value`, `conflicting_verdict`, `wire_shape`), so this would
be its first transport-level class. Cost: small. Risk: none beyond naming,
but it does mean the failure halts rather than retries.

**P3. Load-time or pre-request warning.**
Flag a thinking model at `xhigh` on a gateway with a known output ceiling.
Weak, because the dangerous variable (prompt size) is only known at runtime.
Possible shape: before a turn, compare prompt tokens against the input
window and warn or fail when headroom falls under a threshold. That is a
context-overflow guard, not this failure's guard, and it would not have
caught this run (10k headroom was fine for input).

### Self-heal

**P4. Effort ladder on this error.**
Retry the turn at the next lower effort (`xhigh` -> `high` -> `medium`)
instead of retrying at temperature 1.0. Reasoning length is the variable that
consumed the budget, and effort is the knob that moves it. The engine
already owns effort on the instance (`llm._fabriek_reasoning_effort`,
`src/fabriek/engine/llm.py:191`), and the D12 passback gate stays on for a
still-thinking model, so the retry does not trip the stripped-reasoning
error. Unproven: that effort lowering reliably brings thinking below the
gateway ceiling for a 190k-token prompt; that is empirical and needs runs,
not a probe.

**P5. Compact, then retry.**
Call `Conversation.condense()` on this error, then retry once. Shrinking the
history reduces what the model reasons over. Blocked on fabriek configuring
a condenser at all: the agent factory currently passes none, and it is
unverified that adding one composes with the factory path used in
`src/fabriek/engine/agents.py`.

**P6. Stream the request.**
Streamed responses are assembled differently, and a maxed-out streamed turn
may surface as a `length` stop with partial content rather than an empty
choice. If so, the existing D-1 finish-shape check can classify it, and the
turn may even be salvageable. Unproven against this gateway: probe first,
design second. Note the SDK requires an `on_token` callback when streaming is
enabled, and fabriek currently never streams.

**P7. Prompt nudge on retry.**
Re-issue the turn with an instruction to answer without preamble. Cheap to
try, but it patches the symptom and adds a hidden prompt to every retry. Not
recommended as the primary mechanism.

### Do not do

- Raise `max_completion_tokens`: already 64,000 against a 16,000 ceiling.
- Lean on the temperature bump: it targets a different failure mode and is
  absent from the original request.
- Retry this shape five times: each attempt is a full output-budget charge
  for a turn that produced nothing.

## Probe commands used

```python
from openhands.sdk import LLM
from openhands.sdk.llm.options.chat_options import select_chat_options
llm = LLM(model='openai/claude-opus-5.5', api_key='x',
          base_url='https://api.githubcopilot.com', reasoning_effort='xhigh',
          timeout=None)
print(llm.max_output_tokens, llm.max_input_tokens, llm.num_retries,
      llm.retry_min_wait, llm.retry_max_wait, llm.retry_multiplier)
print(select_chat_options(llm, {}, has_tools=True))
```

Output: `64000 200000 5 8 64 8.0` and
`{'max_completion_tokens': 64000, 'reasoning_effort': 'xhigh'}`.

## Open questions and probes

1. Is 16,000 a hard per-model ceiling for `claude-opus-5.5` on the Copilot
   gateway, or a plan-level cap? Probe: a request whose answer must exceed
   16k output tokens, and the gateway's model metadata.
2. Does a streamed request for the same prompt produce `choices: []`, a
   `length` stop with partial content, or something else?
3. Can the transport seam raise a non-retryable exception without the SDK
   rewrapping it? Probe with a stub response and a real `LLM.completion`.
4. Does dropping `xhigh` -> `high` or `medium` actually keep thinking under
   the ceiling for prompts of this size? Empirical, needs repeated runs.
5. Can a condenser be attached through
   `agent_definition_to_factory` without changing agent behaviour?
6. Is the temperature injection on retry (1.0 over an absent value) a
   correctness problem for any currently used model? Recorded because the
   retry path skips the reasoning-model temperature stripping that the first
   attempt applies.

## Recommendation

Deferred. The cheapest high-value pair looks like P1 plus P4: detect the
shape at the seam, stop paying for five identical attempts, then retry once
at the next lower effort and fall through to the existing `on_fail` route if
that also fails. Probe questions 1, 2 and 3 before committing to that
design; question 1 also fixes the number the detection threshold should use.

## Decision log

| Date | Decision | Why |
|---|---|---|
| 2026-12-02 | None yet. Consumer run killed; review step effort dropped to unblock. | Unblocking only, not a fix. |
