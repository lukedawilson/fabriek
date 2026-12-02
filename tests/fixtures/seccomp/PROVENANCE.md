# Seccomp fixture provenance

`docker-default-v28.0.0.json` is the byte-exact moby default seccomp profile for
Docker v28.0.0, fetched from:

https://raw.githubusercontent.com/moby/moby/v28.0.0/profiles/seccomp/default.json

- sha256: 9c1025c88ccaa517b648da571961838744ea2137f176bfe6a48b21294cae9c76
- size: 12828 bytes
- fetch date: 2026-12-01

The same file is byte-identical at tags v25.0.3, v26.1.5, v27.1.1, and
v28.0.0. v28.0.0 is pinned because it is the newest tag whose raw file matches
the v25-v27 bytes. The io_uring_* syscalls were dropped from the Docker default
in v25 and stay dropped in v28, so no older tag is used.

Pin rationale: this file is the independent contract for the name-set superset
and rule-identity tests against the bundled chromium-userns profile
(tests/test_isolation.py). A fixture regenerated from the plan text or from the
bundled profile would make those tests circular. This file is never hand-edited;
to rebase onto a newer moby tag, re-fetch the raw file at that tag, update this
record, and re-run the superset tests.
