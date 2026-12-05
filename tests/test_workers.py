"""Worker lifecycle tests against the real API and store (unit 6, step 4)."""

from __future__ import annotations

import http.client

import pytest

from fabriek.cluster.api import serve_api
from fabriek.cluster.auth import Identity, TokenMap
from fabriek.cluster.run_store import (RunState, RunStore, StepState,
                                       CLAIMABLE_STATES)
from fabriek.cluster.workers import (ApiClient, StepSpec, Worker,
                                     pending_steps, step_request,
                                     step_specs_from_overrides)

WORKER = Identity("worker", "t", "", "worker")
TOKENS = TokenMap({WORKER.token: WORKER})


@pytest.fixture()
def api(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, thread = serve_api(store, 0, token_map=TOKENS)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield store, ApiClient(base, token=WORKER.token)
    httpd.shutdown()
    store.close()


def _run(store, *, steps=(), **extra):
    overrides = {"submission_version": 2, "steps": list(steps)}
    overrides.update(extra)
    return store.submit_run(
        tenant_id="t", owner_id="o", repo_url="u", git_ref="main",
        overrides=overrides)


def _drive(store, run_id, *states):
    for state in states:
        store.transition(run_id, state)


def _to_running(store, run_id):
    _drive(store, run_id, RunState.CLONING, RunState.PROVISIONING,
           RunState.READY, RunState.RUNNING)


def test_zero_step_run_fails_loud_instead_of_false_success(api):
    store, client = api
    run = _run(store)
    worker = Worker(client, worker_id="w1")
    assert worker.run_once()["state"] == "FAILED"
    assert store.get_run(run.run_id).state is RunState.FAILED
    events = store.events_for_run(run.run_id)
    assert events[-1]["detail"].startswith("StepExecutionError")
    assert "no steps" in events[-1]["detail"]


def test_resume_skips_passed_steps_without_a_backend(api):
    store, client = api
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}])
    store.record_step(run_id=run.run_id, step_name="dev",
                      state=StepState.PASSED)

    def must_not_be_called(_run):
        raise AssertionError("backend created for an already-complete run")

    worker = Worker(client, worker_id="w1", backend_factory=must_not_be_called)
    result = worker.process({"run_id": run.run_id, "overrides": {
        "submission_version": 2,
        "steps": [{"name": "dev", "argv": ["true"]}]}})
    assert result["state"] == "COMPLETED"


def test_failing_step_marks_run_failed(api, fake_sandbox):
    store, client = api
    run = _run(store, steps=[{"name": "dev", "argv": ["false"]}])
    fake_sandbox.script(lambda _request: (1, "", False))
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox)
    assert worker.run_once()["state"] == "FAILED"
    assert store.get_run(run.run_id).state is RunState.FAILED
    step = store.step(run.run_id, "dev")
    assert step.state is StepState.FAILED


def test_retry_reruns_a_failed_step_as_a_new_attempt(api, fake_sandbox):
    store, client = api
    calls = {"n": 0}

    def handler(_request):
        calls["n"] += 1
        return (1 if calls["n"] == 1 else 0, "", False)

    fake_sandbox.script(handler)
    run = _run(store, steps=[{"name": "dev", "argv": ["true"], "retry": True,
                              "on_fail": "dev"}], max_attempts=2)
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox)
    assert worker.run_once()["state"] == "COMPLETED"
    dev = [step for step in store.steps_for_run(run.run_id)
           if step.step_name == "dev"]
    assert [(step.attempt, step.state) for step in dev] == [
        (0, StepState.FAILED), (1, StepState.PASSED)]


def test_failed_gate_verdict_fails_the_run(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "VERDICT: NEEDS CHANGES", False))
    run = _run(store, steps=[{
        "name": "review", "argv": ["true"],
        "verdicts": {"pass": "APPROVED", "fail": "NEEDS CHANGES"}}])
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox)
    assert worker.run_once()["state"] == "FAILED"
    assert store.get_run(run.run_id).state is RunState.FAILED


def test_passing_gate_verdict_is_recorded(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "VERDICT: APPROVED", False))
    run = _run(store, steps=[{
        "name": "review", "argv": ["true"],
        "verdicts": {"pass": "APPROVED", "fail": "NEEDS CHANGES"}}])
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox)
    assert worker.run_once()["state"] == "COMPLETED"
    assert store.step(run.run_id, "review").gate_verdict == "APPROVED"


def test_secret_refs_are_resolved_into_step_env(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "", False))
    run = _run(store, steps=[{"name": "deploy", "argv": ["true"],
                              "secrets": ["tenant-token"]}],
               secrets={"tenant-token": {"from": "kubernetes",
                                         "key": "tenant/token"}})
    resolved: dict[str, list[str]] = {}

    class Provider:
        def resolve(self, keys, selectors=None):
            resolved["keys"] = list(keys)
            return {"tenant/token": "s3cret"}

    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox,
                    secret_provider_factory=lambda _run: Provider())
    assert worker.run_once()["state"] == "COMPLETED"
    # The locator is never the env name; the ref name is.
    assert resolved["keys"] == ["tenant/token"]
    assert fake_sandbox.requests[-1].env["tenant-token"] == "s3cret"


def test_commit_runs_only_after_gates_and_pr_and_notify_fire(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "", False))
    run = _run(store, steps=[{"name": "test", "argv": ["true"]}], slug="s")
    order: list[str] = []
    posts: list[dict] = []

    class Notifier:
        def notify(self, *, event_type, run, viz_url=None):
            order.append(event_type)

    class GitHub:
        pass

    worker = Worker(
        client, worker_id="w1",
        backend_factory=lambda _run: fake_sandbox,
        committer=lambda _run, branch: order.append(f"commit:{branch}"),
        github_factory=lambda _run: GitHub(),
        notifier_factory=lambda _run: Notifier())
    import fabriek.cluster.workers as workers_mod

    original = workers_mod.post_report if hasattr(workers_mod, "post_report") else None
    try:
        import fabriek.cluster.github_client as gh
        saved = gh.post_report
        gh.post_report = lambda **kwargs: posts.append(kwargs)
        try:
            assert worker.run_once()["state"] == "COMPLETED"
        finally:
            gh.post_report = saved
    finally:
        if original is not None:
            workers_mod.post_report = original
    assert order[0] == "commit:loop/fanout/s"
    assert "run_completed" in order
    assert posts and posts[0]["branch"] == "loop/fanout/s"
    assert "## fabriek run" in posts[0]["body"]
    assert "Outcome: `COMPLETED`" in posts[0]["body"]


def test_inflight_states_are_claimable_for_readoption(api):
    store, _client = api
    for state in (RunState.CLONING, RunState.PROVISIONING, RunState.SYNC_BACK,
                  RunState.COMMIT, RunState.PR_OPEN, RunState.PR_COMMENT):
        assert state in CLAIMABLE_STATES
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}])
    _to_running(store, run.run_id)
    store.claim_run("dead-worker", now=0.0)
    readopted = store.claim_run("worker-2", now=10_000.0)
    assert readopted.run_id == run.run_id
    assert readopted.worker_id == "worker-2"


def test_readoption_notes_and_resumes_from_the_last_passed_step(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "", False))
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]},
                             {"name": "test", "argv": ["true"]}])
    _to_running(store, run.run_id)
    store.claim_run("dead-worker", now=0.0)
    store.record_step(run_id=run.run_id, step_name="dev",
                      state=StepState.PASSED)
    worker = Worker(client, worker_id="worker-2",
                    backend_factory=lambda _run: fake_sandbox)
    assert worker.run_once()["state"] == "COMPLETED"
    details = [event.get("detail") for event in
               store.events_for_run(run.run_id)]
    assert "re-adopted; resuming" in details
    assert [request.step for request in fake_sandbox.requests] == ["test"]


def test_submit_derives_identity_from_the_worker_token(api):
    store, client = api
    run = client.submit(owner_id="o", repo_url="https://example.test/repo.git",
                        git_ref="main",
                        overrides={"submission_version": 2,
                                   "pipeline_relpath": "fabriek/pipeline.yaml"})
    assert (run["tenant_id"], run["owner_id"]) == ("t", "o")


def test_step_specs_parse_command_shapes():
    specs = step_specs_from_overrides({"steps": [
        {"name": "a", "command": "pytest -q"},
        {"name": "b", "argv": ["echo", "hi"], "cwd": "/workspace"},
    ]})
    assert specs[0].argv == ("pytest", "-q")
    assert specs[1].argv == ("echo", "hi")
    assert step_request(specs[1], "run-1").step == "b"


def test_step_specs_carry_routing_verdicts_and_secrets():
    specs = step_specs_from_overrides({"steps": [{
        "name": "review", "kind": "command", "argv": ["x"],
        "on_pass": "qa", "on_fail": "dev", "retry": True,
        "verdicts": {"pass": "APPROVED", "fail": "NEEDS CHANGES"},
        "secrets": ["tenant/pat"]}]})
    spec = specs[0]
    assert spec.on_pass == "qa"
    assert spec.on_fail == "dev"
    assert spec.retry is True
    assert spec.verdicts == {"pass": "APPROVED", "fail": "NEEDS CHANGES"}
    assert spec.secrets == ("tenant/pat",)


def test_pending_steps_filters_completed():
    specs = [StepSpec("a", ("true",)), StepSpec("b", ("true",))]
    assert [spec.name for spec in pending_steps(specs, ["a"])] == ["b"]


def test_invalid_step_entry_fails_loud():
    with pytest.raises(ValueError):
        step_specs_from_overrides({"steps": [{"argv": ["true"]}]})


DIGEST = ("ghcr.io/lukedawilson/fabriek/dev@sha256:"
          "029ee8ba6dec2be26828e3a145e1b13068195f5fd0d32c21e133af16b17ecbfe")


def test_backend_from_run_builds_a_k8s_backend():
    from fabriek.cluster.k8s_backend import K8sBackend
    from fabriek.cluster.workers import _backend_from_run

    backend = _backend_from_run({
        "run_id": "r1", "tenant_id": "t", "owner_id": "o",
        "overrides": {"isolation": {"image": DIGEST, "memory": "2g",
                                    "cpus": 1.0}}})
    assert isinstance(backend, K8sBackend)
    assert backend.config.image == DIGEST
    assert backend.config.namespace == "fabriek-sandbox"
    assert backend.config.workspace_pvc == "workspace-r1"


def test_backend_from_run_requires_a_digest_image():
    from fabriek.cluster.workers import StepExecutionError, _backend_from_run

    with pytest.raises(StepExecutionError, match="isolation.image"):
        _backend_from_run({"run_id": "r1", "tenant_id": "t", "owner_id": "o",
                           "overrides": {}})


def test_on_pass_routes_forward_to_a_later_step(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "", False))
    run = _run(store, steps=[
        {"name": "brief", "argv": ["true"], "on_pass": "commit"},
        {"name": "dev", "argv": ["true"]},
        {"name": "commit", "argv": ["true"]}])
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox)
    assert worker.run_once()["state"] == "COMPLETED"
    assert [request.step for request in fake_sandbox.requests] == [
        "brief", "commit"]


def test_step_request_carries_the_resolved_mount_and_profile():
    specs = step_specs_from_overrides({"steps": [{
        "name": "x", "argv": ["true"],
        "mounts": [{"path": ".", "mode": "rw"}, {"path": "src", "mode": "ro"}],
        "egress_profile": "package-registries"}]})
    request = step_request(specs[0], "run-1")
    assert request.mount_set.to_dict() == [
        {"path": ".", "mode": "rw"}, {"path": "src", "mode": "ro"}]
    assert request.egress_profile == "package-registries"
    assert request.egress_policy is None


def test_raw_cluster_egress_is_rejected():
    import pytest

    with pytest.raises(ValueError, match="raw egress"):
        step_specs_from_overrides({"steps": [{
            "name": "x", "argv": ["true"],
            "egress": {"class": "allowlist", "targets": ["example.test:443"]}}]})


def test_readoption_from_sync_back_never_replays_cloning(api):
    store, client = api
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}], slug="s")
    store.record_step(run_id=run.run_id, step_name="dev",
                      state=StepState.PASSED)
    _drive(store, run.run_id, RunState.CLONING, RunState.PROVISIONING,
           RunState.READY, RunState.RUNNING, RunState.SYNC_BACK)
    store.set_branch(run.run_id, "loop/fanout/s")
    store.claim_run("dead-worker", now=0.0)
    worker = Worker(client, worker_id="worker-2")
    assert worker.run_once()["state"] == "COMPLETED"
    states = [event["state"] for event in store.events_for_run(run.run_id)]
    after_sync = states[states.index("SYNC_BACK"):]
    assert "CLONING" not in after_sync
    assert "RUNNING" not in after_sync


def test_no_executable_steps_but_valid_graph_does_not_need_a_backend(api):
    """A run whose only step is the control-plane commit action completes
    without a sandbox backend; the worker's commit phase owns it."""
    store, client = api
    run = _run(store, steps=[{"name": "commit", "kind": "action",
                              "action": "commit"}], slug="s")
    worker = Worker(client, worker_id="w1")
    assert worker.run_once()["state"] == "COMPLETED"
    assert store.step(run.run_id, "commit").state is StepState.PASSED


def test_default_report_uses_the_completion_outcome():
    from fabriek.cluster.workers import _default_report

    body = _default_report(
        {"run": {"run_id": "r1", "state": "COMMIT"}, "steps": []},
        outcome="COMPLETED", viz_url="http://viz/run/r1")
    assert "Outcome: `COMPLETED`" in body
    assert "http://viz/run/r1" in body


def test_worker_passes_mounts_and_profile_to_the_backend(api, fake_sandbox):
    store, client = api
    seen: dict = {}

    def handler(request):
        seen["mounts"] = request.mount_set.to_dict()
        seen["profile"] = request.egress_profile
        return (0, "", False)

    fake_sandbox.script(handler)
    run = _run(store, steps=[{
        "name": "dev", "argv": ["true"],
        "mounts": [{"path": ".", "mode": "rw"}],
        "egress_profile": "package-registries"}], slug="s")
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox)
    assert worker.run_once()["state"] == "COMPLETED"
    assert seen["mounts"] == [{"path": ".", "mode": "rw"}]
    assert seen["profile"] == "package-registries"


def test_worker_runs_sync_back_then_commit_through_the_wired_hooks(
        api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "", False))
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}], slug="s")
    calls: list[tuple[str, str]] = []
    worker = Worker(
        client, worker_id="w1",
        backend_factory=lambda _run: fake_sandbox,
        syncer=lambda _run, branch: calls.append(("sync", branch)),
        committer=lambda _run, branch: calls.append(("commit", branch)))
    assert worker.run_once()["state"] == "COMPLETED"
    assert calls == [("sync", "loop/fanout/s"), ("commit", "loop/fanout/s")]


def test_commit_is_not_called_when_a_gate_fails(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (1, "", False))
    run = _run(store, steps=[{"name": "test", "argv": ["false"]}], slug="s")
    committed: list[str] = []
    worker = Worker(
        client, worker_id="w1",
        backend_factory=lambda _run: fake_sandbox,
        committer=lambda _run, branch: committed.append(branch))
    assert worker.run_once()["state"] == "FAILED"
    assert committed == []


def test_heartbeat_fires_while_a_long_step_runs(api, fake_sandbox):
    import time

    store, client = api
    beats: list[float] = []

    class CountingClient(ApiClient):
        def heartbeat(self, run_id, worker_id, *, fencing_token=None):
            beats.append(time.monotonic())
            return super().heartbeat(run_id, worker_id,
                                     fencing_token=fencing_token)

    def slow_step(_request):
        time.sleep(0.35)
        return (0, "", False)

    fake_sandbox.script(slow_step)
    run = _run(store, steps=[{"name": "slow", "argv": ["true"]}])
    worker = Worker(CountingClient(client.base_url, token=WORKER.token),
                    worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox,
                    heartbeat_interval=0.05)
    assert worker.run_once()["state"] == "COMPLETED"
    # One beat at the step boundary plus the background keeper: a step that
    # outlives the 30s lease never leaves the lease stale (NFR-6.4).
    assert len(beats) >= 3


def test_worker_exports_then_imports_the_workspace(api, fake_sandbox):
    store, client = api
    calls: list[tuple[str, str]] = []
    fake_sandbox.export_workspace = lambda root: calls.append(
        ("export", str(root)))
    fake_sandbox.import_workspace = lambda root: calls.append(
        ("import", str(root)))
    fake_sandbox.script(lambda _r: (0, "", False))
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}])
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox,
                    workspace_factory=lambda _run: "/tmp/run-workspace")
    assert worker.run_once()["state"] == "COMPLETED"
    assert calls == [("export", "/tmp/run-workspace"),
                     ("import", "/tmp/run-workspace")]


def test_worker_invokes_every_provisioning_hook_and_destroys(api, fake_sandbox):
    store, client = api
    calls: list[str] = []
    for name in ("ensure_workspace_pvc",):
        setattr(fake_sandbox, name, lambda _n=name: calls.append(_n))
    fake_sandbox.export_workspace = lambda _root: calls.append("export")
    fake_sandbox.import_workspace = lambda _root: calls.append("import")
    fake_sandbox.destroy = lambda: calls.append("destroy")
    fake_sandbox.script(lambda _r: (0, "", False))
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}])
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox,
                    workspace_factory=lambda _run: "/tmp/run-workspace")
    assert worker.run_once()["state"] == "COMPLETED"
    assert calls == ["ensure_workspace_pvc", "export", "import", "destroy"]


def test_a_gate_records_gate_review_and_notifies_waiting(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "VERDICT: APPROVED", False))
    run = _run(store, steps=[{
        "name": "review", "argv": ["true"],
        "verdicts": {"pass": "APPROVED", "fail": "NEEDS CHANGES"}}])
    events: list[str] = []

    class Notifier:
        def notify(self, *, event_type, run, viz_url=None):
            events.append(event_type)

    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox,
                    notifier_factory=lambda _run: Notifier())
    assert worker.run_once()["state"] == "COMPLETED"
    assert events.index("gate_waiting_review") < events.index("run_completed")
    states = [row.state.value for row in
              store.step_history(run.run_id, "review")]
    assert "GATE_REVIEW" in states


KUBECONFIG = __import__("os").environ.get("FABRIEK_KUBECONFIG_B64")


def _cluster_ready() -> bool:
    import importlib.util
    return bool(KUBECONFIG) and importlib.util.find_spec("kubernetes") is not None


@pytest.mark.k8s
@pytest.mark.skipif(not _cluster_ready(),
                    reason="needs a prepared cluster and FABRIEK_KUBECONFIG_B64")
def test_worker_provisions_and_runs_a_step_on_a_real_cluster(tmp_path):
    from fabriek.cluster.k8s_backend import (K8sBackend, K8sBackendConfig,
                                             decode_kubeconfig)
    from tests.conftest import k8s_test_namespace

    kubeconfig = decode_kubeconfig(KUBECONFIG)
    namespace, manage_namespace = k8s_test_namespace()
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_api(store, 0, token_map=TOKENS)
    client = ApiClient(f"http://127.0.0.1:{httpd.server_address[1]}",
                       token=WORKER.token)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "hello.txt").write_text("hello from the clone\n",
                                         encoding="utf-8")
    (workspace / "fabriek").mkdir()
    (workspace / "fabriek" / "pipeline.yaml").write_text(
        "name: live\n"
        "max_attempts: 1\n"
        "deps_policy: open\n"
        "llm:\n"
        "  model: openai/test-model\n"
        "  api_key_env: OPENAI_API_KEY\n"
        "steps:\n"
        "  - name: read\n"
        "    command: cat /workspace/hello.txt\n"
        "    on_pass: success\n",
        encoding="utf-8")
    from fabriek.cluster.submit import pipeline_overrides

    overrides = pipeline_overrides(workspace / "fabriek" / "pipeline.yaml",
                                   repo_root=workspace)
    overrides["sandbox_namespace"] = namespace
    run = store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                           git_ref="main", overrides=overrides)

    def backend_factory(_run):
        config = K8sBackendConfig(
            namespace=namespace, image=DIGEST, workspace_pvc="workspace",
            run_id=run.run_id, tenant_id="t", owner_id="o",
            audit_path=tmp_path / "audit.jsonl", kubeconfig=kubeconfig,
            timeout=300.0)
        return K8sBackend(config)

    worker = Worker(client, worker_id="w1", backend_factory=backend_factory,
                    workspace_factory=lambda _run: workspace,
                    syncer=lambda _run, _branch: None,
                    committer=lambda _run, _branch: None)
    try:
        assert worker.run_once()["state"] == "COMPLETED"
        step = store.step(run.run_id, "read")
        assert step.state is StepState.PASSED
        assert step.exit_code == 0
    finally:
        httpd.shutdown()
        store.close()
        from kubernetes import client as k8s_client
        from kubernetes import config as k8s_config
        k8s_config.load_kube_config_from_dict(kubeconfig)
        if manage_namespace:
            try:
                k8s_client.CoreV1Api().delete_namespace(namespace)
            except Exception:
                pass


_DIGEST = ("ghcr.io/lukedawilson/fabriek/dev@sha256:"
           "029ee8ba6dec2be26828e3a145e1b13068195f5fd0d32c21e133af16b17ecbfe")


def test_backend_from_run_defaults_the_audit_path_to_the_run_workspace(
        tmp_path, monkeypatch):
    from fabriek.cluster.workers import _backend_from_run

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run = {"run_id": "run-1", "tenant_id": "t", "owner_id": "o",
           "overrides": {"isolation": {"image": _DIGEST}}}
    backend = _backend_from_run(run)
    assert backend.config.audit_path == tmp_path / "run-1" / "audit.jsonl"


def test_worker_records_pod_identity_and_log_ref(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "ok", False))
    fake_sandbox.pod_name_for = lambda _step: "pod-dev"
    fake_sandbox.log_ref_for = lambda _step: "/tmp/dev.log"
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}])
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox)

    assert worker.run_once()["state"] == "COMPLETED"

    step = store.step(run.run_id, "dev")
    assert step.state is StepState.PASSED
    assert step.pod_name == "pod-dev"
    assert step.log_ref == "/tmp/dev.log"


def test_default_report_carries_outstanding_issues_from_failed_steps():
    from fabriek.cluster.workers import _default_report

    detail = {
        "run": {"run_id": "run-1", "state": "FAILED"},
        "steps": [
            {"step_name": "review", "attempt": 0, "state": "FAILED",
             "gate_verdict": "NEEDS CHANGES"},
        ],
        "events": [],
    }
    body = _default_report(detail)
    assert "### Outstanding questions / issues" in body
    assert "None reported." not in body
    assert "review: FAILED" in body


def test_default_report_ignores_a_failed_attempt_that_later_passed():
    from fabriek.cluster.workers import _default_report

    detail = {
        "run": {"run_id": "run-1", "state": "COMPLETED"},
        "steps": [
            {"step_name": "dev", "attempt": 0, "state": "FAILED"},
            {"step_name": "dev", "attempt": 1, "state": "PASSED"},
        ],
        "events": [],
    }
    body = _default_report(detail)
    assert "None reported." in body


def test_default_report_includes_pod_audit_from_the_run_path(tmp_path,
                                                             monkeypatch):
    import json

    from fabriek.cluster.workers import _default_report

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    audit = tmp_path / "run-1" / "audit.jsonl"
    audit.parent.mkdir(parents=True)
    audit.write_text(json.dumps({
        "event": "step_pod", "pod": "fabriek-dev-x", "step": "dev",
        "state": "finished:Succeeded"}) + "\n", encoding="utf-8")

    body = _default_report({"run": {"run_id": "run-1", "state": "COMPLETED"},
                            "steps": [], "events": []})

    assert "### Pod audit" in body
    assert "fabriek-dev-x" in body


def test_unverifiable_follows_on_unverifiable_route(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "VERDICT: UNKNOWN", False))
    run = _run(store, steps=[
        {"name": "qa", "argv": ["true"],
         "verdicts": {"pass": "OK", "fail": "BAD",
                      "unverifiable": "UNKNOWN"},
         "on_unverifiable": "cleanup", "on_pass": "success"},
        {"name": "cleanup", "argv": ["true"], "on_pass": "success"},
    ])
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox)
    assert worker.run_once()["state"] == "COMPLETED"
    assert [request.step for request in fake_sandbox.requests] == [
        "qa", "cleanup"]


def test_retry_reset_clears_passed_rows(api):
    store, client = api
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]},
                             {"name": "test", "argv": ["true"]}],
               max_attempts=3)
    for name in ("dev", "test"):
        store.record_step(run_id=run.run_id, step_name=name,
                          state=StepState.PASSED)
    worker = Worker(client, worker_id="w1")
    worker._reset_retry(
        run.run_id,
        [StepSpec(name="dev"), StepSpec(name="test")],
        {"dev": 0, "test": 1}, "dev", {"dev", "test"})
    states = {(step.step_name, step.state)
              for step in store.steps_for_run(run.run_id)}
    assert states == set()


def test_readoption_keeps_the_pvc_and_does_not_re_export(api, fake_sandbox):
    store, client = api
    fake_sandbox.script(lambda _r: (0, "", False))
    calls = {"export": 0, "import": 0}

    class TrackingSandbox(type(fake_sandbox)):
        def export_workspace(self, workspace):
            calls["export"] += 1

        def import_workspace(self, workspace):
            calls["import"] += 1

    backend = TrackingSandbox()
    backend.script(lambda _r: (0, "", False))
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]},
                             {"name": "test", "argv": ["true"]}])
    _to_running(store, run.run_id)
    store.claim_run("dead-worker", now=0.0)
    store.record_step(run_id=run.run_id, step_name="dev",
                      state=StepState.PASSED)
    worker = Worker(client, worker_id="worker-2",
                    backend_factory=lambda _run: backend,
                    workspace_factory=lambda _run: "/tmp/clone")
    assert worker.run_once()["state"] == "COMPLETED"
    assert calls["export"] == 0
    assert calls["import"] == 1


def test_pod_output_reaches_the_run_log_while_the_step_runs(
        api, tmp_path, monkeypatch):
    store, client = api
    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path / "data"))

    class StreamingSandbox:
        def provision(self, *_a, **_k):
            return None

        def stream_logs(self, step_name):
            yield "starting\n"
            yield "working\n"

        def run_step(self, request):
            import time
            time.sleep(0.05)
            from fabriek.engine.isolation import SandboxExecutionResult
            return SandboxExecutionResult(
                exit_code=0, stdout="done\n", stderr="",
                duration_seconds=0.01, backend="fake")

        def destroy(self):
            return None

    backend = StreamingSandbox()
    run = _run(store, steps=[{"name": "build", "argv": ["true"]}])
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: backend)
    assert worker.run_once()["state"] == "COMPLETED"
    log = (tmp_path / "data" / run.run_id / "logs" / "build.log")
    assert log.is_file()
    assert "starting" in log.read_text()
    assert "working" in log.read_text()
    step = store.step(run.run_id, "build")
    assert step.log_ref == str(log)


def test_docs_and_invocation_reach_the_step_runner(api, fake_sandbox):
    store, client = api
    seen: dict[str, Any] = {}

    class Provider:
        def resolve(self, keys, selectors=None):
            return {"tenant/token": "s3cret"}

    def runner(spec, run_id, env):
        seen["spec"] = spec
        seen["env"] = env
        from fabriek.cluster.step_runner import EngineStepResult
        return EngineStepResult(exit_code=0, stdout="", stderr="")

    run = _run(
        store,
        steps=[{"name": "dev", "kind": "agent", "secrets": ["tenant-token"]}],
        invocation=["--aidlc-unit", "unit-3"],
        aidlc_unit="unit-3", doc_paths=["plan.md"], subject="unit 3",
        secrets={"tenant-token": {"from": "kubernetes",
                                  "key": "tenant/token"}})
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox,
                    secret_provider_factory=lambda _run: Provider(),
                    step_runner=runner)
    result = worker.run_once()
    assert result["state"] == "COMPLETED", store.events_for_run(run.run_id)[-1]
    assert seen["spec"].name == "dev"
    assert seen["env"] == {"tenant-token": "s3cret"}
    record = store.get_run(run.run_id)
    assert record.overrides["subject"] == "unit 3"
    assert record.overrides["aidlc_unit"] == "unit-3"


def test_a_run_without_a_github_ref_completes(api, fake_sandbox):
    """The PR path is optional: a run with no github_token_ref must not fail
    after committing (the factory returns None and PR states are skipped)."""
    from fabriek.cluster.workers import _github_from_run

    store, client = api
    fake_sandbox.script(lambda _r: (0, "", False))
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}], slug="s")
    worker = Worker(
        client, worker_id="w1",
        backend_factory=lambda _run: fake_sandbox,
        committer=lambda _run, _branch: "c0ffee",
        github_factory=_github_from_run)
    assert worker.run_once()["state"] == "COMPLETED"
    states = [event["state"] for event in store.events_for_run(run.run_id)]
    assert "PR_OPEN" not in states and "PR_COMMENT" not in states
    assert store.get_run(run.run_id).commit_sha == "c0ffee"


def _fake_provider(values):
    class Provider:
        def resolve(self, keys, selectors=None):
            return {key: values.get(key, "v") for key in keys}
    return Provider()


def test_runner_secrets_are_keyed_by_ref_name(monkeypatch):
    """The stage nodes index Runtime.secrets by ref name; the worker must not
    hand them an env-name-keyed map (ref != key otherwise KeyErrors)."""
    import fabriek.cluster.workers as workers_mod

    monkeypatch.setattr(workers_mod, "_secret_provider_from_run",
                        lambda _run: _fake_provider({"tenant/KINDIE": "v"}))
    run = {"run_id": "r", "overrides": {"secrets": {
        "kinde-client-secret": {"from": "kubernetes",
                                "key": "tenant/KINDIE"}}}}
    assert workers_mod.Worker._resolved_runner_secrets(run) == {
        "kinde-client-secret": "v"}


def test_engine_unverifiable_is_not_a_failure():
    from fabriek.cluster.step_runner import EngineStepResult

    spec = StepSpec(name="qa", verdicts={"pass": "OK", "fail": "BAD",
                                         "unverifiable": "UNK"})
    result = EngineStepResult(exit_code=0, stdout="", stderr="", gate_ok=True,
                              gate_verdict="UNK", decision="unverifiable")
    ok, gate, decision = Worker._evaluate(spec, result)
    assert ok is True
    assert gate == "UNK"
    assert decision == "unverifiable"


def test_readoption_resets_the_failed_step_and_later_passes(api, fake_sandbox):
    """Re-adoption applies the retry reset before resuming: the first
    non-passed step and every later PASSED row re-run."""
    store, client = api
    fake_sandbox.script(lambda _r: (0, "", False))
    run = _run(store, steps=[
        {"name": "dev", "argv": ["true"], "on_pass": "test"},
        {"name": "test", "argv": ["true"], "on_pass": "review"},
        {"name": "review", "argv": ["true"], "on_pass": "success"}])
    _to_running(store, run.run_id)
    store.claim_run("dead-worker", now=0.0)
    store.record_step(run_id=run.run_id, step_name="dev",
                      state=StepState.PASSED)
    store.record_step(run_id=run.run_id, step_name="test",
                      state=StepState.FAILED)
    store.record_step(run_id=run.run_id, step_name="review",
                      state=StepState.PASSED)
    worker = Worker(client, worker_id="worker-2",
                    backend_factory=lambda _run: fake_sandbox)
    assert worker.run_once()["state"] == "COMPLETED"
    assert [request.step for request in fake_sandbox.requests] == [
        "test", "review"]
    # The persisted LoopState reset is queued for the lazily built runner.
    assert worker._runner_resets.get(run.run_id) == ["test", "review"]


def test_a_token_ref_resolves_through_the_pipeline_secret_spec(monkeypatch):
    import fabriek.cluster.workers as workers_mod

    monkeypatch.setattr(workers_mod, "_secret_provider_from_run",
                        lambda _run: _fake_provider({"tenant/GIT": "tok"}))
    run = {"run_id": "r", "overrides": {
        "git_token_ref": "git-token",
        "secrets": {"git-token": {"from": "kubernetes",
                                  "key": "tenant/GIT"}}}}
    assert workers_mod._resolve_secret(run, "git_token_ref") == "tok"


def test_agent_step_injects_a_ref_keyed_secret(tmp_path, monkeypatch):
    """An agent step's secret env resolves by ref name even when the provider
    key differs (the local stage nodes index Runtime.secrets by ref)."""
    from fabriek.core.config import load_config
    from fabriek.engine.secrets import step_secret_env

    pipeline = tmp_path / "pipeline.yaml"
    pipeline.write_text("""\
name: secret-loop
agents_dir: sdk_agents
deps_policy: open
llm:
  model: openai/test
  base_url: https://example.test
  api_key_env: TEST_KEY
secrets:
  kinde-client-secret:
    from: kubernetes
    key: tenant/KINDIE
steps:
  - name: dev
    agent: dev
    secrets: [kinde-client-secret]
    on_pass: success
""")
    import fabriek.cluster.workers as workers_mod

    monkeypatch.setattr(workers_mod, "_secret_provider_from_run",
                        lambda _run: _fake_provider({"tenant/KINDIE": "v"}))
    cfg = load_config(pipeline)
    resolved = workers_mod.Worker._resolved_runner_secrets(
        {"run_id": "r", "overrides": {"secrets": {
            "kinde-client-secret": {"from": "kubernetes",
                                    "key": "tenant/KINDIE"}}}})
    assert step_secret_env(cfg, cfg.steps[0], resolved) == {
        "kinde-client-secret": "v"}


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self):
        return self._payload


def test_client_retries_a_refused_connection_for_any_method(monkeypatch):
    import urllib.error

    from fabriek.cluster import workers

    calls: list = []

    def fake_urlopen(_request, timeout=None):
        calls.append(timeout)
        if len(calls) == 1:
            raise urllib.error.URLError(ConnectionRefusedError())
        return _FakeResponse(b'{"run_id": "r1"}')

    monkeypatch.setattr(workers.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(workers.time, "sleep", lambda _seconds: None)
    client = ApiClient("http://api.test")
    assert client.submit(repo_url="https://example.test/r",
                         git_ref="main")["run_id"] == "r1"
    assert len(calls) == 2


@pytest.mark.parametrize("exc_type", [ConnectionResetError,
                                      http.client.RemoteDisconnected])
def test_a_reset_on_a_post_is_not_retried(monkeypatch, exc_type):
    from fabriek.cluster import workers

    calls: list = []

    def fake_urlopen(request, timeout=None):
        calls.append(request)
        raise exc_type("connection reset")

    monkeypatch.setattr(workers.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(workers.time, "sleep", lambda _seconds: None)
    client = ApiClient("http://api.test")
    with pytest.raises(workers.ApiClientTransportError) as excinfo:
        client.submit(repo_url="https://example.test/r", git_ref="main")
    assert excinfo.value.maybe_sent is True
    # A mutating reset is never replayed: one attempt, never a duplicate run.
    assert len(calls) == 1


@pytest.mark.parametrize("exc_type", [ConnectionResetError,
                                      http.client.RemoteDisconnected])
def test_a_reset_on_a_get_is_retried(monkeypatch, exc_type):
    from fabriek.cluster import workers

    calls: list = []

    def fake_urlopen(_request, timeout=None):
        calls.append(_request)
        if len(calls) == 1:
            raise exc_type("connection reset")
        return _FakeResponse(b'{"run": {"run_id": "r1"}}')

    monkeypatch.setattr(workers.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(workers.time, "sleep", lambda _seconds: None)
    client = ApiClient("http://api.test")
    assert client.get_run("r1")["run"]["run_id"] == "r1"
    assert len(calls) == 2


def test_record_step_reconciles_a_lost_reset_without_duplicating(api):
    from fabriek.cluster.workers import ApiClientTransportError

    store, client = api
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}])

    class ResetAfterRecord(ApiClient):
        applied = False

        def record_step(self, run_id, **fields):
            result = super().record_step(run_id, **fields)
            if not self.applied:
                type(self).applied = True
                raise ApiClientTransportError("lost response",
                                              maybe_sent=True)
            return result

    worker = Worker(ResetAfterRecord(client.base_url, token=WORKER.token),
                    worker_id="w1")
    step = worker._record_step(run.run_id, step_name="dev",
                               state=StepState.PASSED, attempt=0)
    assert step["state"] == "PASSED"
    passed = [row for row in store.step_history(run.run_id, "dev")
              if row.state is StepState.PASSED]
    assert len(passed) == 1


def test_transition_reconciles_a_lost_reset_without_duplicating(api):
    from fabriek.cluster.workers import ApiClientTransportError

    store, client = api
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}])

    class ResetAfterTransition(ApiClient):
        applied = False

        def transition(self, run_id, state, detail=None, **kwargs):
            result = super().transition(run_id, state, detail, **kwargs)
            if not self.applied:
                type(self).applied = True
                raise ApiClientTransportError("lost response",
                                              maybe_sent=True)
            return result

    worker = Worker(ResetAfterTransition(client.base_url,
                                         token=WORKER.token),
                    worker_id="w1")
    current = worker._transition(run.run_id, RunState.CLONING, "go")
    assert current["state"] == "CLONING"
    states = [event["state"] for event in
              store.events_for_run(run.run_id)]
    assert states.count("CLONING") == 1


def test_claim_reconciles_a_lost_reset(api):
    from fabriek.cluster.workers import ApiClientTransportError

    store, client = api
    run = _run(store, steps=[{"name": "dev", "argv": ["true"]}])

    class ResetAfterClaim(ApiClient):
        applied = False

        def claim(self, worker_id):
            result = super().claim(worker_id)
            if not self.applied:
                type(self).applied = True
                raise ApiClientTransportError("lost response",
                                              maybe_sent=True)
            return result

    worker = Worker(ResetAfterClaim(client.base_url, token=WORKER.token),
                    worker_id="w1")
    claimed = worker._claim()
    assert claimed["run_id"] == run.run_id
    assert store.get_run(run.run_id).worker_id == "w1"


def test_loop_backs_off_on_an_exhausted_claim_instead_of_exiting(api):
    from fabriek.cluster.workers import ApiClientTransportError

    class Unreachable:
        def claim(self, _worker_id):
            raise ApiClientTransportError("no route", maybe_sent=False)

    worker = Worker(Unreachable(), worker_id="w1")
    sleeps: list[float] = []

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 3:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        worker.loop(sleep=sleep)
    assert len(sleeps) == 3


def test_annotate_pod_deletion_cost_sets_and_clears():
    from fabriek.cluster.workers import (POD_DELETION_COST,
                                         annotate_pod_deletion_cost)

    patches: list[dict] = []

    class Api:
        def patch_namespaced_pod(self, name, namespace, body):
            patches.append(body)

    assert annotate_pod_deletion_cost(pod_name="pod-w1", namespace="ns",
                                      cost=POD_DELETION_COST, api=Api())
    assert annotate_pod_deletion_cost(pod_name="pod-w1", namespace="ns",
                                      cost=0, api=Api())
    annotation = "controller.kubernetes.io/pod-deletion-cost"
    assert patches[0]["metadata"]["annotations"][annotation] == str(
        POD_DELETION_COST)
    assert patches[1]["metadata"]["annotations"][annotation] == "0"


def test_annotate_pod_deletion_cost_warns_and_never_raises(caplog):
    from fabriek.cluster.workers import annotate_pod_deletion_cost

    class Api:
        def patch_namespaced_pod(self, *_args, **_kwargs):
            raise RuntimeError("forbidden")

    with caplog.at_level("WARNING"):
        ok = annotate_pod_deletion_cost(pod_name="pod-w1", namespace="ns",
                                        cost=1, api=Api())
    assert ok is False
    assert "pod-deletion-cost" in caplog.text


def test_backend_from_run_fails_loudly_on_an_outside_audit_path(
        tmp_path, monkeypatch):
    from fabriek.cluster.workers import _backend_from_run

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run = {"run_id": "run-1", "tenant_id": "t", "owner_id": "o",
           "overrides": {"isolation": {"image": _DIGEST},
                         "audit_path": str(tmp_path / "elsewhere"
                                           / "audit.jsonl")}}
    with pytest.raises(ValueError, match="outside the run workspace"):
        _backend_from_run(run)


def test_backend_from_run_accepts_a_contained_audit_path(tmp_path,
                                                         monkeypatch):
    from fabriek.cluster.workers import _backend_from_run

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run_dir = tmp_path / "run-1"
    run_dir.mkdir()
    audit = run_dir / "audit.jsonl"
    run = {"run_id": "run-1", "tenant_id": "t", "owner_id": "o",
           "overrides": {"isolation": {"image": _DIGEST},
                         "audit_path": str(audit)}}
    backend = _backend_from_run(run)
    assert backend.config.audit_path == audit.resolve()


def test_backend_from_run_ignores_submitted_namespace_overrides(
        tmp_path, monkeypatch):
    from fabriek.cluster.workers import _backend_from_run

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run = {"run_id": "run-1", "tenant_id": "t", "owner_id": "o",
           "sandbox_namespace": "attacker-ns",
           "overrides": {"isolation": {"image": _DIGEST},
                         "manage_namespace": False,
                         "workspace_pvc": "shared"}}
    backend = _backend_from_run(run)
    assert backend.config.namespace == "fabriek-sandbox"
    assert backend.config.workspace_pvc == "workspace-run-1"


def test_default_report_falls_back_to_the_contained_audit_path(
        tmp_path, monkeypatch):
    import json as _json

    from fabriek.cluster.workers import _default_report

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run_dir = tmp_path / "run-2"
    run_dir.mkdir(parents=True)
    (run_dir / "audit.jsonl").write_text(_json.dumps({
        "event": "step_pod", "pod": "contained-pod", "step": "dev",
        "state": "finished:Succeeded"}) + "\n", encoding="utf-8")
    outside = tmp_path.parent / "outside-report.jsonl"
    outside.write_text(_json.dumps({
        "event": "step_pod", "pod": "outside-pod", "step": "dev",
        "state": "finished:Succeeded"}) + "\n", encoding="utf-8")
    body = _default_report({
        "run": {"run_id": "run-2", "state": "COMPLETED",
                "overrides": {"audit_path": str(outside)}},
        "steps": [], "events": []})
    assert "contained-pod" in body
    assert "outside-pod" not in body


def test_cleanup_uses_a_non_strict_backend_so_deletion_always_proceeds(
        tmp_path, monkeypatch):
    import fabriek.cluster.workers as workers_mod

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    captured: dict = {}

    class Backend:
        def cleanup_run(self):
            captured["cleaned"] = True

        def destroy(self):
            captured["destroyed"] = True

    def fake_backend_from_run(_run, *, strict=True):
        captured["strict"] = strict
        return Backend()

    monkeypatch.setattr(workers_mod, "_backend_from_run",
                        fake_backend_from_run)
    run = {"run_id": "run-1", "tenant_id": "t", "owner_id": "o",
           "overrides": {"submission_version": 2,
                         "audit_path": str(tmp_path / "outside.jsonl")}}
    workers_mod.cleanup_run_resources(run)
    assert captured["strict"] is False
    assert captured["cleaned"] is True
    assert captured["destroyed"] is True


def test_lease_keeper_marks_and_clears_its_own_pod(monkeypatch):
    import fabriek.cluster.workers as workers_mod

    calls: list[tuple[str, str, int]] = []

    def record(*, pod_name, namespace, cost):
        calls.append((pod_name, namespace, cost))
        return True

    monkeypatch.setattr(workers_mod, "annotate_pod_deletion_cost", record)
    monkeypatch.setenv("FABRIEK_WORKER_ID", "worker-pod-1")
    monkeypatch.setenv("FABRIEK_POD_NAMESPACE", "fabriek-system")

    class Client:
        def heartbeat(self, *_args, **_kwargs):
            return True

    worker = Worker(Client(), worker_id="w1", heartbeat_interval=60.0)
    with worker._lease_keeper("run-1"):
        pass
    assert calls == [
        ("worker-pod-1", "fabriek-system", workers_mod.POD_DELETION_COST),
        ("worker-pod-1", "fabriek-system", 0),
    ]


def test_lease_keeper_skips_annotation_without_a_pod_namespace(monkeypatch):
    import fabriek.cluster.workers as workers_mod

    calls: list = []
    monkeypatch.setattr(workers_mod, "annotate_pod_deletion_cost",
                        lambda **_kwargs: calls.append(True))
    monkeypatch.setenv("FABRIEK_WORKER_ID", "worker-pod-1")
    monkeypatch.delenv("FABRIEK_POD_NAMESPACE", raising=False)

    class Client:
        def heartbeat(self, *_args, **_kwargs):
            return True

    worker = Worker(Client(), worker_id="w1", heartbeat_interval=60.0)
    with worker._lease_keeper("run-1"):
        pass
    assert calls == []


def test_cleanup_removes_run_data_only_after_kubernetes_succeeds(
        tmp_path, monkeypatch):
    import fabriek.cluster.workers as workers_mod

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run_dir = tmp_path / "run-shared"
    (run_dir / "repo").mkdir(parents=True)

    class FailingBackend:
        def cleanup_run(self):
            raise RuntimeError("pod still terminating")

        def destroy(self):
            pass

    run = {"run_id": "run-shared", "tenant_id": "t", "owner_id": "o",
           "overrides": {"submission_version": 2}}
    with pytest.raises(RuntimeError):
        workers_mod.cleanup_run_resources(
            run, backend_factory=lambda _run: FailingBackend())
    assert run_dir.exists()

    class Backend:
        def cleanup_run(self):
            pass

        def destroy(self):
            pass

    workers_mod.cleanup_run_resources(
        run, backend_factory=lambda _run: Backend())
    assert not run_dir.exists()


def test_worker_paths_never_mutate_network_policies():
    import inspect

    import fabriek.cluster.k8s_backend as backend_mod
    import fabriek.cluster.workers as workers_mod

    forbidden = (
        "create_namespaced_network_policy",
        "replace_namespaced_network_policy",
        "patch_namespaced_network_policy",
        "delete_namespaced_network_policy",
        "delete_collection_namespaced_network_policy",
        "NetworkingV1Api",
    )
    for module in (workers_mod, backend_mod):
        source = inspect.getsource(module)
        for name in forbidden:
            assert name not in source, (
                f"{module.__name__} still references {name}")


_PIPELINE_FOR_VERIFY = """name: verify
max_attempts: 2
deps_policy: open
agents_dir: agents
llm:
  model: openai/test-model
  api_key_env: OPENAI_API_KEY
  api_key_secret:
    from: kubernetes
    key: tenant/OPENAI_API_KEY
steps:
  - name: dev
    command: "true"
    mounts: [{path: ".", mode: rw}]
    on_pass: success
"""


def _committed_overrides(tmp_path):
    from fabriek.cluster.submit import pipeline_overrides

    workspace = tmp_path / "clone"
    (workspace / "fabriek").mkdir(parents=True)
    pipeline = workspace / "fabriek" / "pipeline.yaml"
    pipeline.write_text(_PIPELINE_FOR_VERIFY, encoding="utf-8")
    return workspace, pipeline_overrides(pipeline, repo_root=workspace)


def test_worker_never_claims_a_non_current_row(api):
    store, client = api
    run = store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                           git_ref="main",
                           overrides={"steps": [{"name": "dev",
                                                 "argv": ["true"]}]})
    calls: list[object] = []
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _r: calls.append(_r),
                    workspace_factory=lambda _r: calls.append(_r))
    assert worker.run_once() is None
    assert store.get_run(run.run_id).state is RunState.SUBMITTED
    assert calls == []
    # The version gate still runs before any work if a row somehow reaches
    # process(); it never marks the run FAILED or notifies.
    with pytest.raises(Exception):
        worker.process({"run_id": run.run_id,
                        "overrides": {"submission_version": 1}})
    assert store.get_run(run.run_id).state is RunState.SUBMITTED
    assert calls == []


def test_worker_rejects_forged_executable_overrides_before_a_pod(
        api, tmp_path):
    import copy

    def forge_steps(o):
        o["steps"][0]["command"] = "rm -rf /"
        o["steps"][0]["argv"] = ["rm", "-rf", "/"]

    def forge_verdicts(o):
        o["steps"][0]["verdicts"] = {"pass": "OK", "fail": "NO"}

    mutators = {
        "steps": forge_steps,
        "routing": lambda o: o["steps"][0].__setitem__("on_pass", "failure"),
        "retry": lambda o: o["steps"][0].__setitem__("retry", True),
        "verdicts": forge_verdicts,
        "mounts": lambda o: o["steps"][0].__setitem__("mounts", []),
        "egress_profile": lambda o: o["steps"][0].__setitem__(
            "egress_profile", "evil-profile"),
        "isolation": lambda o: o["isolation"].__setitem__("memory", "8g"),
        "image": lambda o: o["isolation"].__setitem__(
            "image", "registry.example/evil@sha256:" + "0" * 64),
        "cpus": lambda o: o["isolation"].__setitem__("cpus", 8),
        "action": lambda o: o["steps"][0].__setitem__("action", "commit"),
        "shell": lambda o: o["steps"][0].__setitem__("shell", True),
        "timeout": lambda o: o["steps"][0].__setitem__("timeout", 1.0),
        "secrets": lambda o: o["secrets"].__setitem__(
            "pat", {"from": "kubernetes", "key": "tenant/GIT_PAT"}),
        "llm_auth": lambda o: o["llm_auth"]["default"].__setitem__(
            "api_key_env", "SOMEONE_ELSE"),
    }
    store, client = api
    for label, mutate in mutators.items():
        workspace, overrides = _committed_overrides(tmp_path / label)
        forged = copy.deepcopy(overrides)
        mutate(forged)
        run = store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                               git_ref="main", overrides=forged)
        calls: list[object] = []
        worker = Worker(client, worker_id=f"w-{label}",
                        backend_factory=lambda _r: calls.append(_r),
                        workspace_factory=lambda _r, w=workspace: w)
        result = worker.run_once()
        assert result["state"] == "FAILED", label
        assert "differs from the committed pipeline" in (
            store.events_for_run(run.run_id)[-1]["detail"]), label
        assert calls == [], label


def test_worker_rejects_submitted_specs_without_a_clone(api, tmp_path):
    store, client = api
    _workspace, overrides = _committed_overrides(tmp_path)
    run = store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                           git_ref="main", overrides=overrides)
    calls: list[object] = []
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _r: calls.append(_r))
    result = worker.run_once()
    assert result["state"] == "FAILED"
    assert "worker clone is absent" in (
        store.events_for_run(run.run_id)[-1]["detail"])
    assert calls == []


def test_worker_honours_a_permitted_max_attempts_override(api, tmp_path,
                                                          fake_sandbox):
    from fabriek.cluster.submit import pipeline_overrides

    store, client = api
    workspace = tmp_path / "clone"
    (workspace / "fabriek").mkdir(parents=True)
    pipeline = workspace / "fabriek" / "pipeline.yaml"
    pipeline.write_text(
        "name: budget\nmax_attempts: 1\ndeps_policy: open\nagents_dir: agents\n"
        "llm:\n  model: openai/test-model\n  api_key_env: OPENAI_API_KEY\n"
        "  api_key_secret:\n    from: kubernetes\n"
        "    key: tenant/OPENAI_API_KEY\n"
        "steps:\n  - name: dev\n    command: \"false\"\n"
        "    mounts: [{path: \".\", mode: rw}]\n"
        "    on_fail: {goto: dev, retry: true}\n    on_pass: success\n",
        encoding="utf-8")
    overrides = pipeline_overrides(pipeline, repo_root=workspace)
    # A CLI --max-attempts is a permitted execution parameter, not forged
    # pipeline content: it must run with the overridden budget.
    overrides["max_attempts"] = 2
    fake_sandbox.script(lambda _request: (1, "", False))
    run = store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                           git_ref="main", overrides=overrides)
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox,
                    workspace_factory=lambda _run: workspace)
    result = worker.run_once()
    assert result["state"] == "FAILED"
    assert "exhausted its 2 attempt(s)" in (
        store.events_for_run(run.run_id)[-1]["detail"])


def test_worker_uses_the_committed_budget_when_the_override_is_omitted(
        api, tmp_path, fake_sandbox):
    from fabriek.cluster.submit import pipeline_overrides

    store, client = api
    workspace = tmp_path / "clone"
    (workspace / "fabriek").mkdir(parents=True)
    pipeline = workspace / "fabriek" / "pipeline.yaml"
    pipeline.write_text(
        "name: budget\nmax_attempts: 2\ndeps_policy: open\n"
        "agents_dir: agents\n"
        "llm:\n  model: openai/test-model\n  api_key_env: OPENAI_API_KEY\n"
        "  api_key_secret:\n    from: kubernetes\n"
        "    key: tenant/OPENAI_API_KEY\n"
        "steps:\n  - name: dev\n    command: \"false\"\n"
        "    mounts: [{path: \".\", mode: rw}]\n"
        "    on_fail: {goto: dev, retry: true}\n    on_pass: success\n",
        encoding="utf-8")
    overrides = pipeline_overrides(pipeline, repo_root=workspace)
    # A direct API submission may omit max_attempts entirely; the worker must
    # still apply the committed pipeline's budget, never a silent default of 1.
    overrides.pop("max_attempts")
    fake_sandbox.script(lambda _request: (1, "", False))
    run = store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                           git_ref="main", overrides=overrides)
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox,
                    workspace_factory=lambda _run: workspace)
    result = worker.run_once()
    assert result["state"] == "FAILED"
    assert "exhausted its 2 attempt(s)" in (
        store.events_for_run(run.run_id)[-1]["detail"])


def test_worker_rejects_a_committed_pipeline_with_companions(api, tmp_path):
    from fabriek.cluster.submit import executable_overrides
    from fabriek.core.config import load_config

    store, client = api
    workspace = tmp_path / "clone"
    (workspace / "fabriek").mkdir(parents=True)
    pipeline = workspace / "fabriek" / "pipeline.yaml"
    pipeline.write_text(
        "name: with-companions\ndeps_policy: open\nagents_dir: agents\n"
        "llm:\n  model: openai/test-model\n  api_key_env: OPENAI_API_KEY\n"
        "  api_key_secret:\n    from: kubernetes\n"
        "    key: tenant/OPENAI_API_KEY\n"
        "companions:\n  platform: {path: /tmp/platform}\n"
        "steps:\n  - name: dev\n    command: \"true\"\n"
        "    mounts: [{path: \".\", mode: rw}]\n    on_pass: success\n",
        encoding="utf-8")
    # A direct API caller could persist this payload even though the CLI
    # refuses companions; the worker must reject it before any pod.
    overrides = executable_overrides(load_config(pipeline))
    overrides["pipeline_relpath"] = "fabriek/pipeline.yaml" 
    run = store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                           git_ref="main", overrides=overrides)
    calls: list[object] = []
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _r: calls.append(_r),
                    workspace_factory=lambda _run: workspace)
    result = worker.run_once()
    assert result["state"] == "FAILED"
    assert "companions" in store.events_for_run(run.run_id)[-1]["detail"]
    assert calls == []


_RUN_SCOPED_CALLS = [
    ("get_run", ()),
    ("heartbeat", ("w1",)),
    ("transition", (RunState.RUNNING,)),
    ("record_step", ()),
    ("clear_steps", (["dev"],)),
    ("set_branch", ("loop/fanout/s",)),
    ("set_commit_sha", ("abc123",)),
    ("cancel", ()),
    ("delete_run", ()),
]


@pytest.mark.parametrize("method,args", _RUN_SCOPED_CALLS)
def test_api_client_rejects_pathlike_run_ids(monkeypatch, method, args):
    from fabriek.cluster import workers

    calls: list = []
    monkeypatch.setattr(workers.urllib.request, "urlopen",
                        lambda request, timeout=None: calls.append(request))
    client = ApiClient("http://api.test")
    for bad in ("../claim", "..", "a/b", "a%2fb", "a?x=1", "a#f", "a\r\nb",
                "", ".hidden"):
        with pytest.raises(workers.InvalidRunIdError):
            getattr(client, method)(bad, *args)
    assert calls == []


def test_api_client_keeps_a_valid_run_id_path(monkeypatch):
    from fabriek.cluster import workers

    seen: list = []

    def fake_urlopen(request, timeout=None):
        seen.append(request)
        return _FakeResponse(b'{"run": {"run_id": "viewer-a"}}')

    monkeypatch.setattr(workers.urllib.request, "urlopen", fake_urlopen)
    client = ApiClient("http://api.test")
    client.get_run("viewer-a")
    assert seen[-1].full_url == "http://api.test/runs/viewer-a"


def test_run_api_store_invalid_run_id_is_not_found(monkeypatch):
    from fabriek.cluster import workers
    from fabriek.cluster.api_client import RunApiStore

    calls: list = []
    monkeypatch.setattr(workers.urllib.request, "urlopen",
                        lambda request, timeout=None: calls.append(request))

    store = RunApiStore(ApiClient("http://api.test"))
    assert store.get_run("../claim") is None
    assert calls == []

    bad = RunApiStore(ApiClient("not-a-url"))
    with pytest.raises(ValueError):
        bad.get_run("viewer-a")


def test_notify_setup_failure_does_not_log_the_exception_text(caplog):
    import logging

    sentinel = "SENTINEL-WEBHOOK-do-not-log"

    def explode(_run):
        raise RuntimeError(f"cannot read secret {sentinel}")

    worker = Worker(ApiClient("http://api.test"), worker_id="w1",
                    notifier_factory=explode)
    run = {"run_id": "r1",
           "overrides": {"teams_webhook_ref": "tenant/teams"}}
    with caplog.at_level(logging.ERROR):
        worker._notify(run, "run_completed")
    assert sentinel not in caplog.text
    assert "teams_webhook_ref" in caplog.text
    assert "RuntimeError" in caplog.text


def test_notify_delivery_failure_does_not_log_the_exception_text(caplog):
    import logging

    sentinel = "SENTINEL-WEBHOOK-do-not-log"

    class Notifier:
        def notify(self, *, event_type, run, viz_url=None):
            raise RuntimeError(f"webhook {sentinel} failed")

    worker = Worker(ApiClient("http://api.test"), worker_id="w1",
                    notifier_factory=lambda _run: Notifier())
    with caplog.at_level(logging.ERROR):
        worker._notify({"run_id": "r1", "overrides": {}}, "run_completed")
    assert sentinel not in caplog.text
    assert "RuntimeError" in caplog.text


# ---------------------------------------------------------------------------
# 084 run-scoped profile propagation and the current-version claim filter
# ---------------------------------------------------------------------------

def test_claim_excludes_non_current_versions(api):
    store, client = api
    store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                     git_ref="main",
                     overrides={"submission_version": 1,
                                "steps": [{"name": "dev", "argv": ["true"]}]})
    store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                     git_ref="main",
                     overrides={"steps": [{"name": "dev", "argv": ["true"]}]})
    worker = Worker(client, worker_id="w1")
    assert worker.run_once() is None


def test_provision_receives_the_run_profile(api, fake_sandbox):
    store, client = api
    seen: list = []
    fake_sandbox.provision = lambda setup, **kwargs: seen.append(kwargs)
    fake_sandbox.script(lambda _r: (0, "", False))
    run = _run(store, steps=[{
        "name": "dev", "argv": ["true"], "setup": "true",
        "egress_profile": "package-registries"}])
    worker = Worker(client, worker_id="w1",
                    backend_factory=lambda _run: fake_sandbox)
    assert worker.run_once()["state"] == "COMPLETED"
    assert seen == [{"egress_profile": "package-registries"}]


def test_engine_runner_receives_the_run_profile(api, fake_sandbox, monkeypatch):
    import fabriek.cluster.step_runner as step_runner_mod

    store, client = api
    captured: dict = {}

    class DummyRunner:
        def reset_steps(self, *_names):
            return None

    def fake_for_run(run, **kwargs):
        captured.update(kwargs)
        return DummyRunner()

    monkeypatch.setattr(step_runner_mod.EngineStepRunner, "for_run",
                        staticmethod(fake_for_run))
    worker = Worker(client, worker_id="w1")
    worker._engine_runner(
        {"run_id": "r1", "overrides": {"steps": [
            {"name": "dev", "egress_profile": "llm-gateway"}]}},
        fake_sandbox, "/tmp/workspace")
    assert captured["egress_profile"] == "llm-gateway"


def test_backend_config_carries_the_run_profile(monkeypatch):
    import fabriek.cluster.workers as workers_mod

    run = {
        "run_id": "r1", "tenant_id": "t", "owner_id": "o",
        "overrides": {
            "submission_version": 2,
            "isolation": {"image": "img@sha256:" + "a" * 64},
            "steps": [{"name": "dev", "egress_profile": "package-registries"}],
        },
    }
    backend = workers_mod._backend_from_run(run)
    assert backend.config.egress_profile == "package-registries"


def test_run_egress_profile_is_run_scoped():
    from fabriek.cluster.workers import run_egress_profile

    overrides = {"steps": [{"name": "a", "egress_profile": None},
                           {"name": "b", "egress_profile": "pkg"},
                           {"name": "c"}]}
    assert run_egress_profile(overrides) == "pkg"
    assert run_egress_profile({"steps": []}) is None
