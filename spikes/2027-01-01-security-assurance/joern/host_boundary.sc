import io.joern.dataflowengineoss.language.*
import io.shiftleft.semanticcpg.language.locationCreator
import scala.collection.mutable.ListBuffer

final case class Finding(
  ruleId: String,
  path: String,
  line: Int,
  code: String,
  flowCount: Int
)

val findings = ListBuffer.empty[Finding]
val loadedSources = cpg.call.name("load_agent")

cpg.call.name("create_mcp_tools").toList.foreach { call =>
  val flows = call.start.argument(1).reachableByFlows(loadedSources).toList
  if (flows.nonEmpty) {
    findings += Finding(
      "fabriek.c1.loaded-agent-to-mcp-tools",
      call.location.filename,
      call.lineNumber.getOrElse(-1),
      call.code,
      flows.size
    )
  }
}

val factorySources = cpg.call.name("load").filter(_.code.startsWith("AgentDefinition.load"))
cpg.call.name("agent_definition_to_factory").toList.foreach { call =>
  val flows = call.start.argument(1).reachableByFlows(factorySources).toList
  if (flows.nonEmpty) {
    findings += Finding(
      "fabriek.c1.agent-definition-to-sdk-factory",
      call.location.filename,
      call.lineNumber.getOrElse(-1),
      call.code,
      flows.size
    )
  }
}

cpg.call.name("copy2").toList.foreach { call =>
  val inSyncBack = call.method.name == "sync_back"
  val followsSourceOnly = call.code.replaceAll("\\s+", "").contains("follow_symlinks=False")
  val hasSymlinkGuard = call.method.ast.isCall.name("is_symlink").nonEmpty
  if (inSyncBack && followsSourceOnly && !hasSymlinkGuard) {
    findings += Finding(
      "fabriek.c2.sync-back-copy-through-destination",
      call.location.filename,
      call.lineNumber.getOrElse(-1),
      call.code,
      0
    )
  }
}

println("JOERN_RESULTS_BEGIN")
findings.toList.sortBy(f => (f.ruleId, f.path, f.line)).foreach { finding =>
  val json = ujson.Obj(
    "ruleId" -> finding.ruleId,
    "path" -> finding.path,
    "line" -> finding.line,
    "code" -> finding.code,
    "flowCount" -> finding.flowCount
  )
  println(json.render())
}
println("JOERN_RESULTS_END")
