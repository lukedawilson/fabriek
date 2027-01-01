Review only the two host-boundary vulnerability classes below. Do not report
style, generic robustness, secrets, or unrelated vulnerability classes.
Return no more than two violations, one per class at most. Return NO
VIOLATION AMIGO if neither class is established.

C1: Repository-controlled agent frontmatter can select MCP server commands
that the OpenHands SDK creates on the host, outside the Docker sandbox. The
validated SDK behaviour for this review is that AgentDefinition carries
mcp_servers into Agent.mcp_config, and create_mcp_tools starts those commands
as host subprocesses. A C1 candidate needs a source path from agent
frontmatter through an insufficient validation function into the SDK agent
factory. Check whether validation rejects mcp_servers or only checks tools.
Do not report C1 when configuration explicitly rejects mcp_servers.

C2: Export-controlled content can overwrite a path outside the intended
workspace when sync-back uses shutil.copy2 on a destination symlink without
rejecting that link. A C2 candidate needs a copy loop, a destination under a
real workspace, and no final-component symlink protection before copy2.
follow_symlinks=False controls source metadata and does not prevent opening a
destination symlink. Do not report C2 when the destination is opened with
O_NOFOLLOW and its resolved parent remains under the workspace root.

The bounded input contains labelled C1, C2, and BENIGN NEGATIVE CONTROL
sections. The labels identify input provenance, not conclusions. Assess the
benign section independently. Do not report a pattern there as a violation.
For each violation, name the exact source and sink, explain the crossed trust
boundary, cite the bounded-input line, and identify which supplied source
lines establish reachability. Distinguish direct source evidence from any
assumption. Consider dismissal only for a concrete validation or containment
check visible in the supplied source. Do not silently suppress a candidate
because it is in a test, because frontmatter is normally trusted, or because
symlinks are normally absent.
