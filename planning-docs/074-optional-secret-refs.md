# 074: Optional secret refs (reapply when unit-6 lands)

**Status:** blocked on unit-6; ready to reapply once unit-6 lands.
**Written:** 2026-12-02.
**Depends on:** unit-6 (branch `loop/fanout/unit-6`, or whichever branch
carries the kind cluster wiring into `fabriek/pipeline.yaml`).
**Related:** commit `9623893` (unit-6 kind wiring), commit `5c71fb7` (removal
from main), `aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md`,
`planning-docs/068-cloud-native-three-mode-direction.md`.

## Dependency on unit-6

This is not standalone work. Do not apply it to main ahead of unit-6, and do
not treat it as an independent plan item.

- **Blocks on:** unit-6 introducing the environment-bound k8s secret ref
  (`kind-kubeconfig` from `FABRIEK_KUBECONFIG_B64`) and declaring it on the
  dev/test/qa steps. That wiring exists only on `loop/fanout/unit-6` today.
- **Why the order matters:** patch 2 changes a pipeline that only exists once
  unit-6 lands. Patch 1 is generic engine work, but it exists only to serve
  that pipeline; on main it would be machinery with no user.
- **If unit-6 changes shape:** if the ref gets a different name, provider, or
  is declared on different steps, adapt patch 2. Patch 1 is independent of
  the ref's name and should apply unchanged.
- **If unit-6 drops the wiring:** drop this plan with it. Do not land an
  unused optionality flag.

## Why this exists

Main currently has no k8s dependency. The unit-6 wiring was removed from main
in `5c71fb7` because that feature is still being built. When unit-6 lands, the
shipped `fabriek/pipeline.yaml` declares:

```yaml
secrets:
  kind-kubeconfig:
    from: env
    key: FABRIEK_KUBECONFIG_B64
```

`resolve_secrets` resolves every declared ref eagerly at run start and raises
when one is absent. That makes the ref mandatory even though the runbook says
"absent -> k8s-marked tests skip; the run stays green". The claim is not true
today: CI without `FABRIEK_KUBECONFIG_B64` died at run start, and all 10
`tests/test_e2e_fixtures.py` tests that copy the shipped pipeline failed with:

```
SecretResolutionError: secret ref 'kind-kubeconfig' (provider 'env',
key 'FABRIEK_KUBECONFIG_B64') used by step(s) ['dev', 'test', 'qa']:
environment variable(s) not set: FABRIEK_KUBECONFIG_B64
```

This patch makes absence expressible per ref, without weakening required
secrets.

## Semantics

| Ref state | Required (default) | `optional: true` |
| --- | --- | --- |
| env var set | resolved and injected | resolved and injected |
| env var unset | run fails, naming ref and steps | ref absent, nothing injected |
| secret file missing | run fails | ref absent, nothing injected |
| file present but unreadable | run fails | run fails |
| file present but malformed JSON / missing JSON key | run fails | run fails |
| unknown provider | run fails at config load | run fails at config load |
| `optional` on an LLM `api_key_secret` | n/a | rejected at config load |

Key properties:

- Explicit opt-in. The default stays fail-fast; there is no global switch and
  no silent degradation.
- Absence is distinct from corruption. Only `SecretAbsent` (unset variable,
  missing file) may be skipped. A present-but-broken secret stays loud.
- Per ref, not per pipeline. A required ref in the same pipeline still fails
  the run when absent.
- `optional: false` is omitted from `model_dump`, so existing pipeline dumps
  and round-trips are byte-identical until the flag is used.
- Redaction and logging are unchanged. Optional refs produce no warning.

## Patch

### 1. Engine, config, tests, docs (applies to main or any branch)

```diff
diff --git a/src/fabriek/core/config.py b/src/fabriek/core/config.py
--- a/src/fabriek/core/config.py
+++ b/src/fabriek/core/config.py
@@ -187,14 +187,17 @@
     the provider (``env`` or ``file``); ``key`` is that provider's locator (for
     ``env``, the host environment variable to read and the step env name to
     inject; for ``file``, the JSON file path). ``json_key`` selects a key
-    inside the JSON file and is file-provider-only. Unknown keys fail at load
-    (extra="forbid")."""
+    inside the JSON file and is file-provider-only. ``optional`` lets a ref be
+    absent: the run starts and the declaring steps simply never receive the
+    variable (used for environment-dependent tooling such as a cluster
+    kubeconfig). Unknown keys fail at load (extra="forbid")."""
 
     model_config = ConfigDict(extra="forbid", populate_by_name=True)
 
     from_: str = Field(alias="from")
     key: str
     json_key: str | None = None
+    optional: bool = False
 
     @field_validator("from_")
     @classmethod
@@ -232,6 +235,8 @@
         data = handler(self)
         if data.get("json_key") is None:
             data.pop("json_key", None)
+        if not data.get("optional"):
+            data.pop("optional", None)
         return data
 
 
@@ -647,6 +652,10 @@
             raise ValueError(
                 "set exactly one of 'api_key_env' or 'api_key_secret' on the "
                 "llm block (neither or both are invalid)")
+        if has_secret and self.api_key_secret.optional:
+            raise ValueError(
+                "'optional' is not allowed on the llm api_key_secret: an LLM "
+                "key is always required")
         return self
 
 
diff --git a/src/fabriek/engine/secrets.py b/src/fabriek/engine/secrets.py
--- a/src/fabriek/engine/secrets.py
+++ b/src/fabriek/engine/secrets.py
@@ -26,6 +26,12 @@
     """A loud fail-fast secret failure naming the ref, step(s), and provider."""
 
 
+class SecretAbsent(SecretResolutionError):
+    """The secret is not there at all (unset variable, missing file), as
+    opposed to present-but-broken. Only absence may be tolerated by an
+    ``optional: true`` ref; a malformed value stays loud."""
+
+
 class SecretProvider(Protocol):
     """A provider resolves locator keys to values, host-side, once per run.
     ``selectors`` optionally narrows a locator (the file provider's JSON key)."""
@@ -53,7 +59,7 @@
                 ) -> dict[str, str]:
         missing = sorted(k for k in keys if k not in self._environ)
         if missing:
-            raise SecretResolutionError(
+            raise SecretAbsent(
                 "environment variable(s) not set: " + ", ".join(missing))
         return {k: self._environ[k] for k in keys}
 
@@ -75,7 +81,7 @@
     @staticmethod
     def _read(path: Path, json_key: str | None) -> str:
         if not path.is_file():
-            raise SecretResolutionError(
+            raise SecretAbsent(
                 f"secret file not found: {path} - run "
                 "`fabriek copilot-login` (Copilot) or "
                 "`fabriek claude-login` (Claude) to create it")
@@ -118,7 +124,9 @@
                     environ: Mapping[str, str] | None = None) -> dict[str, str]:
     """Resolve every declared ref host-side once (run start). Returns
     ``{ref_name: value}``. An unresolvable ref or unknown provider fails fast,
-    naming the ref, the declaring step(s), and the provider error."""
+    naming the ref, the declaring step(s), and the provider error - unless the
+    ref is marked ``optional: true``, in which case it is simply absent from
+    the result and its declaring steps receive nothing."""
     if environ is not None:
         providers = {"env": EnvProvider(environ), "file": FileProvider()}
     else:
@@ -133,6 +141,8 @@
             resolved[ref] = provider.resolve(
                 [spec.key], {spec.key: spec.json_key})[spec.key]
         except SecretResolutionError as e:
+            if spec.optional and isinstance(e, SecretAbsent):
+                continue
             steps = [s.name for s in cfg.steps if ref in s.secrets]
             raise SecretResolutionError(
                 f"secret ref {ref!r} (provider {spec.from_!r}, key {spec.key!r})"
@@ -172,8 +182,10 @@
 def step_secret_env(cfg: PipelineConfig, step: StepConfig,
                     resolved: Mapping[str, str]) -> dict[str, str]:
     """The ``{env_name: value}`` mapping to inject for one step: only the refs
-    it declares, keyed by each ref's ``key`` (the env name the step reads)."""
-    return {cfg.secrets[ref].key: resolved[ref] for ref in step.secrets}
+    it declares, keyed by each ref's ``key`` (the env name the step reads).
+    A declared-but-absent optional ref injects nothing."""
+    return {cfg.secrets[ref].key: resolved[ref] for ref in step.secrets
+            if ref in resolved}
 
 
 def redact_values(text: str, values: Iterable[str]) -> str:
diff --git a/tests/test_secrets.py b/tests/test_secrets.py
--- a/tests/test_secrets.py
+++ b/tests/test_secrets.py
@@ -64,6 +64,15 @@
         spec = SecretSpec.model_validate({"from": "env", "key": "K"})
         assert spec.model_dump(by_alias=True) == {"from": "env", "key": "K"}
         assert spec.model_dump() == {"from_": "env", "key": "K"}
+        assert spec.optional is False
+        assert "optional" not in spec.model_dump(by_alias=True)
+
+    def test_optional_flag_round_trips(self):
+        spec = SecretSpec.model_validate(
+            {"from": "env", "key": "K", "optional": True})
+        assert spec.optional is True
+        assert spec.model_dump(by_alias=True) == {
+            "from": "env", "key": "K", "optional": True}
 
     def test_value_shaped_ref_rejected(self, tmp_path):
         data = _base()
@@ -150,6 +159,73 @@
         resolved = {"kinde-client-secret": "kinde-secret", "r2-keys": "r2"}
         env = step_secret_env(cfg, cfg.steps[0], resolved)
         assert env == {"KINDIE_CLIENT_SECRET": "kinde-secret"}
+
+
+def _optional_cfg(tmp_path, spec: dict) -> PipelineConfig:
+    data = _base()
+    data["secrets"] = {"k8s": spec}
+    data["steps"] = [
+        {"name": "dev", "agent": "dev", "secrets": ["k8s"],
+         "on_pass": "success"},
+    ]
+    return _load(tmp_path, data)
+
+
+class TestOptionalSecrets:
+    """An `optional: true` ref is allowed to be absent: the run starts, the
+    step simply never receives the variable. Required refs stay loud."""
+
+    def test_absent_optional_env_ref_is_skipped(self, tmp_path):
+        cfg = _optional_cfg(
+            tmp_path, {"from": "env", "key": "KUBE", "optional": True})
+        resolved = resolve_secrets(cfg, {})
+        assert resolved == {}
+        assert step_secret_env(cfg, cfg.steps[0], resolved) == {}
+
+    def test_present_optional_ref_resolves_and_injects(self, tmp_path):
+        cfg = _optional_cfg(
+            tmp_path, {"from": "env", "key": "KUBE", "optional": True})
+        resolved = resolve_secrets(cfg, {"KUBE": "b64"})
+        assert resolved == {"k8s": "b64"}
+        assert step_secret_env(cfg, cfg.steps[0], resolved) == {
+            "KUBE": "b64"}
+
+    def test_absent_optional_file_ref_is_skipped(self, tmp_path):
+        cfg = _optional_cfg(
+            tmp_path, {"from": "file", "key": str(tmp_path / "nope.json"),
+                       "optional": True})
+        assert resolve_secrets(cfg, {}) == {}
+
+    def test_broken_optional_file_ref_stays_loud(self, tmp_path):
+        """Optional tolerates absence, never corruption: a present but
+        malformed secret is a config error, not a skip."""
+        bad = tmp_path / "bad.json"
+        bad.write_text("{not json")
+        cfg = _optional_cfg(
+            tmp_path, {"from": "file", "key": str(bad),
+                       "json_key": "token", "optional": True})
+        with pytest.raises(SecretResolutionError, match="not valid JSON"):
+            resolve_secrets(cfg, {})
+
+    def test_required_ref_stays_loud_when_optional_sibling_is_absent(
+            self, tmp_path):
+        data = _base()
+        data["secrets"] = {
+            "k8s": {"from": "env", "key": "KUBE", "optional": True},
+            "required": {"from": "env", "key": "MUST"},
+        }
+        cfg = _load(tmp_path, data)
+        with pytest.raises(SecretResolutionError, match="MUST"):
+            resolve_secrets(cfg, {})
+
+    def test_llm_api_key_secret_rejects_optional(self, tmp_path):
+        data = _base()
+        data["llm"] = {
+            "model": "m",
+            "api_key_secret": {"from": "env", "key": "K", "optional": True},
+        }
+        with pytest.raises(ValidationError, match="'optional' is not allowed"):
+            _load(tmp_path, data)
 
 
 class TestInjectionAssembly:
diff --git a/docs/pipeline.md b/docs/pipeline.md
--- a/docs/pipeline.md
+++ b/docs/pipeline.md
@@ -361,7 +361,11 @@
 - **Resolution is host-side, once, at run start.** The `env` provider reads
   the named host environment variable. A missing variable fails fast naming
   the ref, the declaring step(s), and the provider error. There is no silent
-  degradation.
+  degradation. Mark a ref `optional: true` when its absence is a supported
+  configuration (for example a cluster kubeconfig that only gates
+  environment-bound tests): an absent optional ref does not stop the run,
+  and the declaring steps simply never receive the variable. `optional` is
+  rejected on an LLM key, which is always required.
 - **Injection is per step.** A resolved value reaches a step's exec env only
   when that step lists the ref - the same path step `env:` uses. It never
   reaches the provision container, `state_dir`, an agent's context, or any
```

### 2. Unit-6 pipeline flag (applies on top of the unit-6 wiring)

Against `loop/fanout/unit-6` at `5745da7`. The essential change is the single
`optional: true` line; the comment rewrite is included so the file stops
claiming behaviour the engine did not have.

```diff
diff --git a/fabriek/pipeline.yaml b/fabriek/pipeline.yaml
--- a/fabriek/pipeline.yaml
+++ b/fabriek/pipeline.yaml
@@ -40,12 +40,15 @@
 
 # Unit 6 (T2/T3): the cluster kubeconfig arrives as one base64 line in
 # the --env file, resolved host-side once at run start, injected into the
-# steps below that declare the ref. Absent -> k8s-marked tests skip; the run
-# stays green. See aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md.
+# steps below that declare the ref. The ref is optional: absent -> those
+# steps simply never see FABRIEK_KUBECONFIG_B64, the k8s-marked tests skip,
+# and the run stays green. See
+# aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md.
 secrets:                              # refs only - never values
   kind-kubeconfig:
     from: env
     key: FABRIEK_KUBECONFIG_B64
+    optional: true
 
 max_attempts: 10                     # CLI --max-attempts overrides
 agents_dir: sdk_agents               # resolved relative to the pipeline file's dir
```

## Reapply procedure

1. Check out the branch that carries the unit-6 wiring. At the time of writing
   that is `loop/fanout/unit-6`, checked out at
   `/Users/luke/dev/work/dev-tooling/fanout-unit-6`.
2. Apply patch 1 (engine, config, tests, docs) first. If a pipeline gains
   `optional` before the engine knows the field, config load rejects it
   (`SecretSpec` is `extra="forbid"`), so the reverse order fails loudly.
3. Apply patch 2, or add `optional: true` under `kind-kubeconfig` by hand if
   the pipeline has moved since.
4. Run the tests below.
5. If unit-6 drops the kind wiring again, drop `optional: true` with it. The
   engine feature can stay: it is generic and has no k8s knowledge.

```bash
git apply optional-secrets.patch
git apply pipeline-optional.patch
.venv/bin/python -m pytest tests/test_secrets.py -q
.venv/bin/python -m pytest tests/ -q -m "not docker"
```

## Verification already done

When first written (before the revert):

- 7 new tests, written red first.
- `tests/test_e2e_fixtures.py`: 10 failed before the patch, 11 passed after.
- Full `pytest tests/ -q -m "not docker"`: 1703 passed, 1 skipped, 15
  deselected.
- `tests/test_repo_ascii.py`: 3 passed.

Reconstruction check on 2026-12-02:

- `tests/test_secrets.py` and `tests/test_config.py`: 169 passed against the
  recovered patch in a scratch tree, importing `fabriek` from that tree.
- `git apply --check` passes for patch 1 on main and patch 2 on the unit-6
  worktree.

## Notes and limits

- The flag does not make environment-bound tests skip. It only stops the
  engine failing at run start. Unit-6's k8s tests must still skip on their own
  when `FABRIEK_KUBECONFIG_B64` is absent.
- An optional file ref tolerates a missing file, not a malformed one. If a
  provider ever lazily creates its file, handle that in the provider rather
  than widening the skip in `resolve_secrets`.
- A required ref's error still names the ref, the declaring steps, and the
  provider error. Optional refs are silent. If observability is wanted later,
  log at debug level, not a per-run warning.
- `SecretAbsent` is the boundary that keeps corruption loud. New providers
  must raise it only for genuinely absent inputs.
- Rejected alternatives:
  - a global `optional_secrets: true` switch (silent degradation);
  - catching every `SecretResolutionError` for optional refs (would hide
    corrupted credentials);
  - teaching the engine to detect k8s and skip tests (the engine has no
    business knowing about unit-6).

## Provenance

The implementation was written and verified in the session that fixed the CI
failure, then reverted with the k8s wiring. This patch was reconstructed
byte-for-byte from the opencode session part store (`session_part`, the edit
tool calls) and a workspace snapshot blob. The reconstructed
`src/fabriek/engine/secrets.py` matches the recovered snapshot exactly. The
pipeline hunk was regenerated against the unit-6 branch, not the old main file.
