# Copilot streaming: escaping the 16k non-streaming output cap

Status: stub. No decision, no implementation. Captured 2026-12-03 after a
live probe. Related: `planning-docs/2026-12-02-empty-choices-output-ceiling.md`
(P6).

## What the live probe established

`GET https://api.githubcopilot.com/models` with the `gh` CLI OAuth token
returned, for both `claude-opus-5.5` and `claude-sonnet-5.5`:

| field | value |
|---|---|
| `max_context_window_tokens` | 328000 |
| `max_prompt_tokens` | 200000 |
| `max_output_tokens` | 128000 |
| `max_non_streaming_output_tokens` | 16000 |
| `reasoning_effort` | low, medium, high, xhigh, max |

Consequences:

1. The 16,000 `completion_tokens` observed in the 2026-12-02 empty-choices
   failure is the gateway's declared non-streaming ceiling, not the engine
   and not the model's maximum.
2. Fabriek never streams, so every Copilot request is non-streaming and hits
   that ceiling.
3. A 209k prompt is over `max_prompt_tokens` (200,000) even though it fits
   the 328,000 context window. The window is 200k prompt plus 128k output.
4. `high` is listed as supported for `claude-opus-5.5`. The effort lists in
   `docs/llm-providers.md` reflect probe coverage, not rejection. `max` is
   also listed.

## Current streaming support

None for LLM traffic.

- `build_llm` never passes `stream` (`src/fabriek/engine/llm.py:182-190`).
- No `on_token` reference in `src/fabriek`; `Conversation` is constructed
  without `token_callbacks` (`src/fabriek/engine/stages.py:216-219`).
- `LlmConfig` has no stream field and `extra="forbid"`
  (`src/fabriek/core/config.py:684-710`).
- The SDK default is `stream=False` (`openhands/sdk/llm/llm.py:303-310`).

Unrelated streams exist (`graph.stream` for the viz, the SSE `/events`
endpoint, fanout child-process output). None of them affect model requests.

## Minimum change to enable streaming

1. Add `stream: bool = False` to `LlmConfig`. Because `llm:` and every
   `llms:` profile share that model, a pipeline could then stream one
   profile and leave another non-streaming.
2. Pass `stream=cfg.stream` in `build_llm`.
3. Pass `token_callbacks` to `Conversation` in `stages.py`. A no-op callback
   is enough for this purpose: `_transport_call` drains the stream and
   rebuilds a full `ModelResponse` with `litellm.stream_chunk_builder`
   (`openhands/sdk/llm/llm.py:1151-1157`), so deltas are not needed for the
   output-cap workaround.

## What survives

Because `_transport_call` returns a rebuilt `ModelResponse`, the Copilot
`merge_choices` shim and the response-shape checks still operate on a normal
response. No new wire adapter is obviously required, but that is unverified
against live streamed traffic.

## Open probes before shipping

- A streamed maxed-out turn: does it return `finish_reason='length'` with
  partial content instead of zero choices?
- Does the Copilot multi-choice split still occur under streaming? If so,
  does `merge_choices` still assemble correctly?
- Tool calls over a streamed response with the existing shims.
- Whether streaming changes reasoning passback or serializer behavior.

## Also captured

- The engine's client asks for `max_completion_tokens` 64000 (litellm
  metadata) while the gateway applies `max_non_streaming_output_tokens`
  16000.
- Authentication for `/models`: the `gh` CLI keyring token works directly.
  The `GITHUB_PERSONAL_ACCESS_TOKEN` in `~/.zshrc` is rejected with
  "Personal Access Tokens are not supported for this endpoint".
- No completion request was needed; the metadata field settles the cap
  question.

## Decision log

| Date | Decision | Why |
|---|---|---|
| 2026-12-03 | None. Stub only. | For later consideration. |
