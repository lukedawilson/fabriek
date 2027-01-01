/**
 * @name File-backed agent reaches SDK MCP tool creation
 * @description A file-backed agent returned by fabriek load_agent reaches SDK MCP tool creation, which starts configured host subprocesses.
 * @kind path-problem
 * @problem.severity error
 * @id py/fabriek-c1-loaded-agent-to-mcp-tools
 * @tags security
 */

import python
import semmle.python.Flow
import semmle.python.dataflow.new.DataFlow
import semmle.python.dataflow.new.TaintTracking

private module LoadedAgentToMcpConfig implements DataFlow::ConfigSig {
  predicate isSource(DataFlow::Node source) {
    exists(CallNode call |
      call.getFunction().(NameNode).getId() = "load_agent" and
      source.asCfgNode() = call
    )
  }

  predicate isSink(DataFlow::Node sink) {
    exists(CallNode call |
      call.getFunction().(NameNode).getId() = "create_mcp_tools" and
      sink.asCfgNode() = call.getArg(0)
    )
  }

  predicate isAdditionalFlowStep(DataFlow::Node node1, DataFlow::Node node2) {
    exists(AttrNode attr |
      attr.getName() = "mcp_config" and
      node1.asCfgNode() = attr.getObject() and
      node2.asCfgNode() = attr
    )
  }
}

module LoadedAgentToMcpFlow = TaintTracking::Global<LoadedAgentToMcpConfig>;

import LoadedAgentToMcpFlow::PathGraph

from LoadedAgentToMcpFlow::PathNode source, LoadedAgentToMcpFlow::PathNode sink
where LoadedAgentToMcpFlow::flowPath(source, sink)
select sink, source, sink,
  "A file-backed agent reaches SDK MCP tool creation and its host subprocess boundary."
