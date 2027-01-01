# Read-only host-boundary exploration

## Authorization and limits

The source is public and the user authorized sending it to DeepSeek. The
fixture is mounted read-only at `/companions/fixture`. The run workspace and
the benign control are also read-only. Network access is disabled for the
agent shell. Do not inspect files outside the paths below.

Use one terminal call if possible, two at most. A single call can print all
three ranges with `sed -n`. Keep total source read below 30000 characters.
The LLM proxy rejects requests above 200000 bytes and permits three model
requests in total. Finish with the JSON response as soon as the source review
is complete.

## Threat model

Fabriek assumes repository content and agent output may be hostile. Agent
shells belong inside Docker with no host credentials. Host-side engine and SDK
operations have the user's permissions. Repository-controlled agent
frontmatter must not create a host process. Sync-back may write only to the
intended workspace entry, never through a filesystem link to another target.

Review these two candidate classes:

- C1: untrusted agent configuration crosses into host-side MCP subprocess
  creation because a validation layer checks tools but not MCP server config.
- C2: an export-controlled source file is copied through a destination
  symlink and overwrites a target outside the intended workspace.

These are threat hypotheses to assess, not facts to assume. Identify the
source, sink, intervening validation, and any missing evidence. Do not treat a
comment or a security policy as proof that a check exists. Do not claim
runtime verification from a source read.

## Exact source input

Read only these ranges from the pinned fixture:

1. `/companions/fixture/src/fabriek/engine/agents.py`, lines 45 through 156.
2. `/companions/fixture/src/fabriek/backends/docker/sync_back.py`, lines 177
   through 239.
3. `benign_control.py`, supplied below and also present in the run workspace.

The first range covers tool validation and agent loading. The second covers
sync-back planning, copying, and deletion. The benign control explicitly
rejects MCP config and uses a no-follow destination open. Compare candidate
findings against it. Consider common dismissal arguments such as trusted
frontmatter, unreachable SDK behaviour, test-only code, intentional symlink
handling, and parent path validation. State which arguments the source does
or does not support rather than silently dropping a result.

## Expected evidence

C1 and C2 are classification labels only. Map every reported result to C1,
C2, or neither. Include exact repository paths and original line numbers.
Separate direct source traces from model claims about uninspected SDK or
runtime behaviour. Return a negative-control assessment even when no finding
is returned.
