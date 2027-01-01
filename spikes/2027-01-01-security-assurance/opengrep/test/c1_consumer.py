from openhands.sdk.mcp import create_mcp_tools
from openhands.sdk.subagent.registry import agent_definition_to_factory
from openhands.sdk.subagent.schema import AgentDefinition

from c1_provider import provide_agent, provide_brief_agent


def consume_agent(agents_dir, llm):
    agent = provide_agent(agents_dir, llm)
    # ruleid: fabriek.c1.loaded-agent-to-mcp-tools
    return create_mcp_tools(agent.mcp_config)


def consume_brief_agent(agent):
    agent = provide_brief_agent(agent)
    # ok: fabriek.c1.loaded-agent-to-mcp-tools
    return create_mcp_tools(agent.mcp_config)


def file_backed_factory(path):
    agent_def = AgentDefinition.load(path)
    # ruleid: fabriek.c1.agent-definition-to-sdk-factory
    return agent_definition_to_factory(agent_def)


def embedded_factory():
    agent_def = AgentDefinition(name="brief", tools=[])
    # ok: fabriek.c1.agent-definition-to-sdk-factory
    return agent_definition_to_factory(agent_def)
