/**
 * @name File-loaded AgentDefinition reaches SDK factory
 * @description A file-loaded AgentDefinition reaches the SDK agent factory without a fabriek MCP policy check.
 * @kind path-problem
 * @problem.severity warning
 * @id py/fabriek-c1-agent-definition-to-sdk-factory
 * @tags security
 */

import python
import semmle.python.Flow
import semmle.python.dataflow.new.DataFlow
import semmle.python.dataflow.new.TaintTracking

private module AgentDefinitionToFactoryConfig implements DataFlow::ConfigSig {
  predicate isSource(DataFlow::Node source) {
    exists(CallNode call |
      call.getFunction().(AttrNode).getName() = "load" and
      call.getFunction().(AttrNode).getObject().(NameNode).getId() = "AgentDefinition" and
      source.asCfgNode() = call
    )
  }

  predicate isSink(DataFlow::Node sink) {
    exists(CallNode call |
      call.getFunction().(NameNode).getId() = "agent_definition_to_factory" and
      sink.asCfgNode() = call.getArg(0)
    )
  }
}

module AgentDefinitionToFactoryFlow = TaintTracking::Global<AgentDefinitionToFactoryConfig>;

import AgentDefinitionToFactoryFlow::PathGraph

from AgentDefinitionToFactoryFlow::PathNode source, AgentDefinitionToFactoryFlow::PathNode sink
where AgentDefinitionToFactoryFlow::flowPath(source, sink)
select sink, source, sink,
  "A file-loaded AgentDefinition reaches the SDK factory without an MCP policy check."
