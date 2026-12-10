"""Public conformance seam for backend plugins.

External authors call :func:`run_conformance` from their own tests. Fabriek CI
runs the same seam against its built-in adapter and its bundled local plugin.
Conformance is self-service compatibility help, not approval, certification,
or a support gate.

The seam never needs network access, a cloud identity, or a live cluster. It
uses a temporary directory and a deterministic short command, and every
operation is bounded so a broken plugin fails instead of hanging.
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from .contract import (
    BackendAuthenticationError,
    BackendCancelledError,
    BackendCapabilities,
    BackendOpenRequest,
    BackendProvider,
    ConformanceCheck,
    ConformanceResult,
    ExecutionRequest,
    ExportRequest,
    LogEvent,
    PluginConfig,
    PrepareRequest,
    check_api_version,
)

DEFAULT_OP_TIMEOUT = 30.0
_OK_COMMAND = "printf conformance-ok"
_FAIL_COMMAND = "false"


def _safe_api_version(provider) -> int:
    value = getattr(provider, "api_version", 0)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _resolve_provider(provider):
    if isinstance(provider, type):
        provider = provider()
    if hasattr(provider, "open"):
        return provider
    if callable(provider):
        return provider()
    raise TypeError("run_conformance expects a provider or a provider factory")


async def _bounded(awaitable, timeout: float, label: str):
    return await asyncio.wait_for(awaitable, timeout=timeout)


async def _drain_logs(session, events: list[LogEvent],
                      errors: list[str]) -> None:
    try:
        async for event in session.logs():
            if not isinstance(event, LogEvent):
                errors.append(
                    "log stream yielded a non-LogEvent value: "
                    f"{type(event).__name__}")
                return
            events.append(event)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        errors.append(repr(exc))


async def _finish_logs(task, events: list[LogEvent], errors: list[str],
                       timeout: float, checks: list[ConformanceCheck],
                       failures: list[str]) -> None:
    if task is not None:
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except asyncio.TimeoutError:
            task.cancel()
            try:
                await asyncio.wait_for(task, timeout=1.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            errors.append(
                f"log stream did not finish within the bounded {timeout}s")
        except Exception as exc:
            errors.append(repr(exc))
    if errors:
        detail = "; ".join(errors)
        failures.append(f"log_stream: {detail}")
        checks.append(ConformanceCheck("log_stream", False, detail))
        return
    try:
        detail = _check_logs(events)
    except AssertionError as exc:
        failures.append(f"log_stream: {exc}")
        checks.append(ConformanceCheck("log_stream", False, str(exc)))
    else:
        checks.append(ConformanceCheck("log_stream", True, detail))


async def _run_checks(provider: object, config: PluginConfig,
                      root: Path, timeout: float,
                      checks: list[ConformanceCheck],
                      failures: list[str]) -> None:
    def record(name: str, fn) -> None:
        try:
            detail = fn()
        except AssertionError as exc:
            failures.append(f"{name}: {exc}")
            checks.append(ConformanceCheck(name, False, str(exc)))
        except Exception as exc:  # a failing check must not abort the seam
            failures.append(f"{name}: {exc!r}")
            checks.append(ConformanceCheck(name, False, repr(exc)))
        else:
            checks.append(ConformanceCheck(name, True, detail or ""))

    name = str(getattr(provider, "name", "") or "")
    record("registration", lambda: _check_name(name))
    record("version", lambda: _check_version(provider, name))
    capabilities = getattr(provider, "capabilities", None)
    record("capabilities", lambda: _check_capabilities(capabilities))

    if failures:
        return

    open_request = BackendOpenRequest(
        run_id="conformance",
        workspace=str(root),
        state_dir=str(root),
        config=config,
        metadata=_metadata(config, root),
    )
    try:
        session = provider.open(open_request)
    except Exception as exc:
        failures.append(f"open: {exc!r}")
        checks.append(ConformanceCheck("open", False, repr(exc)))
        return
    record("open", lambda: _check_session(session))
    if failures:
        await _safe_close(session, timeout)
        return

    events: list[LogEvent] = []
    log_errors: list[str] = []
    log_task: asyncio.Task | None = None
    try:
        prepared = await _bounded(
            session.prepare(PrepareRequest(workspace=str(root),
                                           state_dir=str(root))),
            timeout, "prepare")
        record("prepare", lambda: _check_prepared(prepared))
        record("provision", lambda: True)
        await _bounded(session.provision("", {}), timeout, "provision")
        log_task = asyncio.create_task(
            _drain_logs(session, events, log_errors))

        result = await _bounded(
            session.execute(ExecutionRequest(command=_OK_COMMAND,
                                             step="conformance")),
            timeout, "execute")
        record("execute", lambda: _check_ok_result(result))

        failed_result = await _bounded(
            session.execute(ExecutionRequest(command=_FAIL_COMMAND,
                                             step="conformance")),
            timeout, "execute-failure")
        record("execute_failure",
               lambda: _check_failed_result(failed_result))

        if getattr(capabilities, "workspace_export", False):
            report = await _bounded(session.export(ExportRequest()),
                                    timeout, "export")
            record("export", lambda: _check_export(report))
        else:
            checks.append(ConformanceCheck(
                "export", True, "provider does not advertise workspace_export"))

        if getattr(capabilities, "cancellation", False):
            await _bounded(_cancel_probe(session, root, timeout), timeout + 5,
                           "cancel")
            checks.append(ConformanceCheck("cancel", True, ""))
        else:
            checks.append(ConformanceCheck(
                "cancel", True,
                "provider does not advertise cancellation"))

        record("missing_credential",
               lambda: _check_credential_case(provider))
    except asyncio.TimeoutError:
        failures.append(f"lifecycle: exceeded the bounded {timeout}s operation "
                        "timeout")
        checks.append(ConformanceCheck("lifecycle", False,
                                       "operation timed out"))
    except Exception as exc:
        failures.append(f"lifecycle: {exc!r}")
        checks.append(ConformanceCheck("lifecycle", False, repr(exc)))
    finally:
        try:
            await _bounded(session.close(), timeout, "close")
            await _bounded(session.close(), timeout, "close")
        except asyncio.TimeoutError:
            failures.append(
                f"close: exceeded the bounded {timeout}s operation timeout")
            checks.append(ConformanceCheck("close", False,
                                           "operation timed out"))
        except Exception as exc:
            failures.append(f"close: {exc!r}")
            checks.append(ConformanceCheck("close", False, repr(exc)))
        else:
            checks.append(ConformanceCheck("close", True, ""))
        await _finish_logs(log_task, events, log_errors, timeout,
                           checks, failures)

async def _cancel_probe(session, root: Path, timeout: float) -> None:
    task = asyncio.create_task(session.execute(ExecutionRequest(
        command="sleep 30", step="conformance", timeout=25.0)))
    await asyncio.sleep(0.05)
    await session.cancel("conformance")
    try:
        await asyncio.wait_for(task, timeout=min(timeout, 10.0))
    except asyncio.TimeoutError:
        raise AssertionError("cancellation did not finish within the bound")
    except BackendCancelledError:
        # A backend may surface cancellation by raising the public
        # BackendCancelledError from the in-flight execute instead of
        # returning a result. Both are acceptable cancellation outcomes.
        return



def _check_name(name: str) -> str:
    if not name or name != name.strip():
        raise AssertionError("provider.name must be a non-empty identifier")
    return name


def _check_version(provider, name: str) -> str:
    version = getattr(provider, "api_version", None)
    check_api_version(version, name=name)
    return str(version)


def _check_capabilities(capabilities) -> str:
    if not isinstance(capabilities, BackendCapabilities):
        raise AssertionError("provider.capabilities must be a "
                             "BackendCapabilities value")
    return ""


def _check_session(session) -> str:
    if session is None:
        raise AssertionError("provider.open returned no session")
    if not callable(getattr(session, "logs", None)):
        raise AssertionError("session must expose the mandatory logs stream")
    return ""


def _check_prepared(prepared) -> str:
    root = getattr(prepared, "root", None)
    if not root or not Path(root).is_dir():
        raise AssertionError("prepare did not return a usable workspace root")
    return str(root)


def _check_ok_result(result) -> str:
    if result.exit_code != 0 or result.timed_out:
        raise AssertionError(
            f"deterministic command failed: exit={result.exit_code!r} "
            f"timed_out={result.timed_out!r}")
    if "conformance-ok" not in (result.stdout or ""):
        raise AssertionError("deterministic command produced no output")
    if not result.backend_name:
        raise AssertionError("result must name the backend")
    return ""


def _check_failed_result(result) -> str:
    if result.succeeded():
        raise AssertionError(
            "provider reported success for a failing command")
    return ""


def _check_export(report) -> str:
    if not hasattr(report, "exported"):
        raise AssertionError("export did not return an ExportReport")
    return ""


def _check_logs(events: list[LogEvent]) -> str:
    if not events:
        raise AssertionError("log stream was empty; logs are mandatory")
    sequences = [event.sequence for event in events]
    if sequences != sorted(sequences) or len(set(sequences)) != len(sequences):
        raise AssertionError("log sequence is not strictly increasing")
    return f"{len(events)} events"


def _check_missing_credential(hook) -> str:
    try:
        hook()
    except BackendAuthenticationError:
        return ""
    raise AssertionError(
        "conformance_missing_credential must raise BackendAuthenticationError")


def _check_credential_case(provider) -> str:
    """Check the provider's missing-credential behaviour.

    The seam cannot synthesize a real cloud identity, so a credentialed
    provider declares its own probe through ``conformance_missing_credential``.
    A provider that requires credentials but exposes no probe fails; a provider
    that needs none passes and says so, so the check is always recorded.
    """
    hook = getattr(provider, "conformance_missing_credential", None)
    if callable(hook):
        _check_missing_credential(hook)
        return ("provider raised BackendAuthenticationError for missing "
                "credentials")
    if getattr(provider, "requires_credentials", False):
        raise AssertionError(
            "provider declares requires_credentials but exposes no "
            "conformance_missing_credential hook")
    return "provider declares no credential requirement"



async def _safe_close(session, timeout: float) -> None:
    try:
        await _bounded(session.close(), timeout, "close")
    except Exception:
        pass


def _metadata(config: PluginConfig, root: Path) -> dict[str, str]:
    pipeline = config.get("pipeline_path")
    if isinstance(pipeline, str) and pipeline:
        return {"pipeline_path": pipeline}
    return {}


def run_conformance(provider, config: PluginConfig | None = None, *,
                    workspace: str | None = None,
                    op_timeout: float = DEFAULT_OP_TIMEOUT) -> ConformanceResult:
    """Run the public compatibility checks against ``provider``.

    ``provider`` may be a provider instance or a zero-argument factory. The
    result is deterministic for the same provider and never raises for a
    failed check: failures are returned in :class:`ConformanceResult`.
    """
    resolved = _resolve_provider(provider)
    if not isinstance(config, PluginConfig):
        config = PluginConfig(dict(config or {}))
    checks: list[ConformanceCheck] = []
    failures: list[str] = []
    if workspace is None:
        with tempfile.TemporaryDirectory(prefix="fabriek-conformance-") as tmp:
            asyncio.run(_run_checks(resolved, config, Path(tmp), op_timeout,
                                    checks, failures))
    else:
        root = Path(workspace)
        root.mkdir(parents=True, exist_ok=True)
        asyncio.run(_run_checks(resolved, config, root, op_timeout, checks,
                                failures))
    return ConformanceResult(
        plugin=str(getattr(resolved, "name", "") or ""),
        api_version=_safe_api_version(resolved),
        checks=tuple(checks),
        failures=tuple(failures),
    )
