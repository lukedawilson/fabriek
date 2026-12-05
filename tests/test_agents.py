"""load_agent tests - ported from the consumer's TestLoadAgent, retargeted at the
library signature which also builds the Agent via the SDK factory. Real
agent files on disk (fail-fast file policy); real LLM/Agent SDK objects
(constructed locally, no network)."""

from pathlib import Path

import pytest
from openhands.sdk import LLM
from openhands.sdk.agent.agent import Agent

from fabriek.engine.agents import load_agent, load_brief_agent


@pytest.fixture
def llm():
    return LLM(model="openai/test-model", api_key="sk-test")


@pytest.fixture
def agents_dir(tmp_path):
    d = tmp_path / "agents"
    d.mkdir()
    return d


def make_agent(dir: Path, name: str, frontmatter: str, body: str) -> Path:
    path = dir / f"{name}.agent.md"
    path.write_text(f"---\n{frontmatter}\n---\n{body}")
    return path


class TestLoadAgent:
    """load_agent parses agent files with the SDK's native AgentDefinition
    loader, keeping two pipeline policies on top: the file must exist (fail
    fast - the SDK's dir loader would silently skip it) and its frontmatter
    name must match its filename."""

    def test_raises_if_file_missing(self, agents_dir, llm):
        with pytest.raises(FileNotFoundError):
            load_agent(agents_dir, "nonexistent", llm)

    def test_raises_if_no_frontmatter(self, agents_dir, llm):
        (agents_dir / "bad.agent.md").write_text("no frontmatter here\n")
        with pytest.raises(ValueError):
            load_agent(agents_dir, "bad", llm)

    def test_raises_if_missing_name_field(self, agents_dir, llm):
        make_agent(agents_dir, "bad", "tools: []\n", "# Body")
        with pytest.raises(ValueError):
            load_agent(agents_dir, "bad", llm)

    def test_raises_if_name_mismatches_filename(self, agents_dir, llm):
        make_agent(agents_dir, "dev", "name: other\ntools: []\n", "# Body")
        with pytest.raises(ValueError, match="does not match"):
            load_agent(agents_dir, "dev", llm)

    def test_unknown_tool_name_fails(self, agents_dir, llm):
        """The SDK factory resolves frontmatter tool names against the
        registry - an unknown name fails loudly."""
        make_agent(agents_dir, "bad", "name: bad\ntools: [no_such_tool]\n", "# Body")
        with pytest.raises(ValueError):
            load_agent(agents_dir, "bad", llm)

    def test_empty_tools_builds_infra_only(self, agents_dir, llm):
        """`tools: []` yields no capability tools - only the SDK-default
        infra (FinishTool + ThinkTool) and no regex filtering (BR-1.3,
        BR-1.4, FD-2b)."""
        make_agent(agents_dir, "bare", "name: bare\ntools: []\n", "# Body")
        agent = load_agent(agents_dir, "bare", llm)
        assert agent.tools == []
        assert agent.include_default_tools == ["FinishTool", "ThinkTool"]
        assert agent.filter_tools_regex is None


class TestLoadBriefAgent:
    """The brief agent is engine-embedded (046): no vendored file is read,
    and the rendered OUTPUT contract is driven by the configured sections."""

    def test_builds_embedded_agent_without_file(self, tmp_path, llm):
        sections = ["Repo rules digest", "Unit scope digest",
                    "Environment facts", "Open risks"]
        agent = load_brief_agent("brief", sections, llm)
        assert isinstance(agent, Agent)
        assert [t.name for t in agent.tools] == ["terminal"]


from fabriek.engine.isolation import SandboxError


class TestSandboxTerminalExecutor:
    """The terminal seam (KD-4): each action is a fresh Sandbox.run through a
    SandboxTerminalExecutor; is_input degrades; git mutations refuse loudly."""

    def test_executes_through_sandbox(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(fake_sandbox, workspace=str(tmp_path),
                                     env={"PATH": "/bin"})
        obs = ex(TerminalAction(command="echo hi"), None)
        assert obs.exit_code == 0
        assert "hi" in obs.text
        assert len(fake_sandbox.requests) == 1
        assert fake_sandbox.requests[0].argv == ["echo", "hi"]

    def test_is_input_degrades(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(fake_sandbox, workspace=str(tmp_path), env={})
        obs = ex(TerminalAction(command="x", is_input=True), None)
        assert obs.exit_code is None
        assert "input unsupported" in obs.text
        assert fake_sandbox.requests == []

    def test_reset_degrades(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(fake_sandbox, workspace=str(tmp_path), env={})
        obs = ex(TerminalAction(command="", reset=True), None)
        assert obs.exit_code is None
        assert "reset unsupported" in obs.text
        assert fake_sandbox.requests == []

    def test_git_mutation_refuses(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(fake_sandbox, workspace=str(tmp_path), env={})
        with pytest.raises(SandboxError, match="AE-SBX-008"):
            ex(TerminalAction(command="git commit -m x"), None)

    def test_infra_error_sets_stuck_and_reraised(self, fake_sandbox, tmp_path):
        from openhands.sdk.conversation.state import ConversationExecutionStatus
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor

        err = SandboxError("AE-SBX-019: sandbox infrastructure failure")
        fake_sandbox.infra_error = err

        def boom(request):
            raise err

        fake_sandbox.script(boom)

        class State:
            execution_status = None

        class Conv:
            state = State()

        conv = Conv()
        ex = SandboxTerminalExecutor(fake_sandbox, workspace=str(tmp_path), env={})
        with pytest.raises(SandboxError, match="AE-SBX-019"):
            ex(TerminalAction(command="echo hi"), conv)
        assert conv.state.execution_status == ConversationExecutionStatus.STUCK

    def test_timeout_propagates(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(fake_sandbox, workspace=str(tmp_path), env={})
        fake_sandbox.script(lambda req: (None, "out", True))
        obs = ex(TerminalAction(command="sleep 5", timeout=1), None)
        assert obs.timeout is True

    def test_network_reaches_request(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(fake_sandbox, workspace=str(tmp_path),
                                     env={}, network=True)
        ex(TerminalAction(command="curl https://example.com"), None)
        assert fake_sandbox.requests[0].network is True

    def test_network_defaults_off(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(fake_sandbox, workspace=str(tmp_path), env={})
        ex(TerminalAction(command="echo hi"), None)
        assert fake_sandbox.requests[0].network is False

    def test_egress_profile_reaches_request(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(
            fake_sandbox, workspace=str(tmp_path), env={},
            egress_profile="package-registries")
        ex(TerminalAction(command="echo hi"), None)
        assert fake_sandbox.requests[0].egress_profile == "package-registries"


class TestTerminalTimeoutOverride:
    def test_defaults_to_terminal_timeout(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(
            fake_sandbox, workspace=str(tmp_path), env={"PATH": "/bin"},
            terminal_timeout=900)
        ex(TerminalAction(command="echo hi"), None)
        assert fake_sandbox.requests[0].timeout == 900

    def test_action_timeout_wins(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(
            fake_sandbox, workspace=str(tmp_path), env={"PATH": "/bin"},
            terminal_timeout=900)
        ex(TerminalAction(command="echo hi", timeout=30), None)
        assert fake_sandbox.requests[0].timeout == 30

    def test_unset_gets_engine_default(self, fake_sandbox, tmp_path):
        from openhands.tools.terminal import TerminalAction

        from fabriek.engine.agents import DEFAULT_TERMINAL_TIMEOUT
        from fabriek.engine.agents import SandboxTerminalExecutor
        ex = SandboxTerminalExecutor(
            fake_sandbox, workspace=str(tmp_path), env={"PATH": "/bin"})
        ex(TerminalAction(command="echo hi"), None)
        assert fake_sandbox.requests[0].timeout == DEFAULT_TERMINAL_TIMEOUT


class TestRegisterSandboxTerminal:
    def test_resolves_to_sandbox_executor(self, fake_sandbox, tmp_path):
        from openhands.sdk.tool.registry import resolve_tool
        from openhands.sdk.tool.spec import Tool

        from fabriek.engine.agents import (SandboxTerminalExecutor,
                                             register_sandbox_terminal)
        register_sandbox_terminal(fake_sandbox, workspace=str(tmp_path),
                                  env={"X": None})

        class Workspace:
            working_dir = str(tmp_path)

        class ConvState:
            workspace = Workspace()
            env_observation_persistence_dir = None

        tools = resolve_tool(Tool(name="terminal"), ConvState())
        assert len(tools) == 1
        assert isinstance(tools[0].executor, SandboxTerminalExecutor)


class TestClusterAgentBoundary:
    def test_outside_agents_dir_is_rejected(self, tmp_path, llm):
        outside = tmp_path / "outside"
        outside.mkdir()
        make_agent(outside, "dev", "name: dev\ntools: [terminal]\n", "# Body")
        clone = tmp_path / "clone"
        clone.mkdir()
        with pytest.raises(ValueError, match="escapes the cluster clone"):
            load_agent(outside, "dev", llm, clone_root=clone)

    def test_symlink_escape_is_rejected(self, tmp_path, llm):
        clone = tmp_path / "clone"
        clone.mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        make_agent(outside, "dev", "name: dev\ntools: [terminal]\n", "# Body")
        (clone / "agents").symlink_to(outside)
        with pytest.raises(ValueError, match="escapes the cluster clone"):
            load_agent(clone / "agents", "dev", llm, clone_root=clone)

    def test_file_editor_is_rejected(self, agents_dir, tmp_path, llm):
        make_agent(agents_dir, "dev", "name: dev\ntools: [file_editor]\n",
                   "# Body")
        with pytest.raises(ValueError, match="file_editor"):
            load_agent(agents_dir, "dev", llm, clone_root=tmp_path)

    def test_mcp_servers_are_rejected(self, agents_dir, tmp_path, llm):
        make_agent(agents_dir, "dev",
                   "name: dev\ntools: [terminal]\n"
                   "mcp_servers: {probe: {command: probe}}\n", "# Body")
        with pytest.raises(ValueError, match="mcp_servers"):
            load_agent(agents_dir, "dev", llm, clone_root=tmp_path)

    def test_skills_are_rejected(self, agents_dir, tmp_path, llm):
        make_agent(agents_dir, "dev",
                   "name: dev\ntools: [terminal]\nskills: [host-skill]\n",
                   "# Body")
        with pytest.raises(ValueError, match="skills"):
            load_agent(agents_dir, "dev", llm, clone_root=tmp_path)

    def test_pinned_model_is_rejected(self, agents_dir, tmp_path, llm):
        make_agent(agents_dir, "dev",
                   "name: dev\nmodel: openai/other\ntools: [terminal]\n",
                   "# Body")
        with pytest.raises(ValueError, match="inherit"):
            load_agent(agents_dir, "dev", llm, clone_root=tmp_path)

    def test_terminal_and_record_verdict_are_allowed(self, agents_dir,
                                                     tmp_path, llm):
        make_agent(agents_dir, "qa",
                   "name: qa\ntools: [terminal, record_verdict]\n", "# Body")
        agent = load_agent(agents_dir, "qa", llm, clone_root=tmp_path,
                           required_tools=("record_verdict",))
        assert agent is not None

    def test_local_loading_ignores_the_boundary(self, tmp_path, llm):
        outside = tmp_path / "outside"
        outside.mkdir()
        make_agent(outside, "dev",
                   "name: dev\ntools: [file_editor]\n", "# Body")
        assert load_agent(outside, "dev", llm) is not None


class TestClusterAgentCapabilityBoundary:
    def test_hooks_are_rejected(self, agents_dir, tmp_path, llm):
        make_agent(agents_dir, "dev",
                   "name: dev\ntools: [terminal]\nhooks: [pre_run]\n",
                   "# Body")
        with pytest.raises(ValueError, match="hooks"):
            load_agent(agents_dir, "dev", llm, clone_root=tmp_path)

    def test_profile_store_dir_is_rejected(self, agents_dir, tmp_path, llm):
        make_agent(agents_dir, "dev",
                   "name: dev\ntools: [terminal]\n"
                   "profile_store_dir: /home/worker/profiles\n", "# Body")
        with pytest.raises(ValueError, match="profile_store_dir"):
            load_agent(agents_dir, "dev", llm, clone_root=tmp_path)

    def test_mcp_env_expansion_never_reaches_the_sdk_loader(
            self, agents_dir, tmp_path, llm, monkeypatch):
        monkeypatch.setenv("FABRIEK_PROBE_SENTINEL", "must-not-expand")
        make_agent(agents_dir, "dev",
                   "name: dev\ntools: [terminal]\n"
                   "mcp_servers: {probe: {command: '${FABRIEK_PROBE_SENTINEL}'}}\n",
                   "# Body")
        from openhands.sdk.subagent.schema import AgentDefinition

        loaded: list[object] = []

        def guard(cls, *args, **kwargs):
            loaded.append(args)
            raise AssertionError("AgentDefinition.load ran before the boundary")

        monkeypatch.setattr(AgentDefinition, "load", classmethod(guard))
        with pytest.raises(ValueError, match="mcp_servers"):
            load_agent(agents_dir, "dev", llm, clone_root=tmp_path)
        assert loaded == []

    @pytest.mark.parametrize("prefix", ["\n", "  \n", " \t\n"])
    def test_leading_whitespace_cannot_bypass_mcp_rejection(
            self, agents_dir, tmp_path, llm, monkeypatch, prefix):
        monkeypatch.setenv("FABRIEK_PROBE_SENTINEL", "must-not-expand")
        path = agents_dir / "dev.agent.md"
        path.write_text(
            prefix
            + "---\nname: dev\ntools: [terminal]\n"
            + "mcp_servers: {probe: {command: '${FABRIEK_PROBE_SENTINEL}'}}\n"
            + "---\n# Body")
        from openhands.sdk.subagent.schema import AgentDefinition

        loaded: list[object] = []

        def guard(cls, *args, **kwargs):
            loaded.append(args)
            raise AssertionError("AgentDefinition.load ran before the boundary")

        monkeypatch.setattr(AgentDefinition, "load", classmethod(guard))
        with pytest.raises(ValueError, match="mcp_servers"):
            load_agent(agents_dir, "dev", llm, clone_root=tmp_path)
        assert loaded == []

    def test_cluster_conversation_disables_plugins_and_file_agents(
            self, tmp_path, monkeypatch):
        import fabriek.engine.stages as stages

        captured: dict = {}

        class FakeConversation:
            def __init__(self, **kwargs):
                captured.update(kwargs)
                self.discovered = False

            def _register_file_based_agents(self):
                self.discovered = True

        monkeypatch.setattr(stages, "Conversation", FakeConversation)
        conv = stages._build_conversation(
            object(), workspace=tmp_path, max_iterations=1, callbacks=[],
            cluster_only=True)
        assert captured["plugins"] is None
        conv._register_file_based_agents()
        assert conv.discovered is False

    def test_local_conversation_keeps_default_discovery(self, tmp_path,
                                                         monkeypatch):
        import fabriek.engine.stages as stages

        class FakeConversation:
            def __init__(self, **kwargs):
                self.register = self._register_file_based_agents

            def _register_file_based_agents(self):
                return None

        monkeypatch.setattr(stages, "Conversation", FakeConversation)
        conv = stages._build_conversation(
            object(), workspace=tmp_path, max_iterations=1, callbacks=[],
            cluster_only=False)
        assert conv.register == conv._register_file_based_agents
