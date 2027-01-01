from fabriek.engine.agents import load_agent


def provide_agent(agents_dir, llm):
    return load_agent(agents_dir, "probe", llm)


def provide_brief_agent(agent):
    return agent
