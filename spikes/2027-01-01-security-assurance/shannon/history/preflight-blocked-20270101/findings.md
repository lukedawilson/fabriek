# Shannon findings

Shannon produced no source-analysis or exploitation findings. It stopped in
mandatory preflight after validating the model endpoint and rejecting the
intentionally absent target URL. Zero agents ran.

| Tool result | Mapping | Evidence and disposition |
| --- | --- | --- |
| Repository, configuration, and code-path checks passed. | Neither | `worker-output.txt` records repository OK, configuration OK, and all code-path rules matched. These checks do not analyse C1 or C2. |
| The custom DeepSeek endpoint passed validation. | Neither | `worker-output.txt` records `custom endpoint ... OK` at 15:14:29.258Z. This proves provider connectivity, not vulnerability coverage. |
| `http://127.0.0.1:9/` failed reachability with `InvalidTargetError`. | Neither | `worker-output.txt`, `session.json`, and `workflow.txt` record the preflight failure. No synthetic application was created to pass this check. |
| Agentic SAST, web/API exploitation, and report agents did not start. | C1 and C2 unassessed | `session.json` has empty `agents` and `phases`, `exploit: false`, and zero turns. There is no result to map to either vulnerability and no dynamic detection. |

## False positives and coverage

There are no reported findings to classify as false positives. C1 and C2 are
unassessed rather than missed by a completed analysis. The web/API exploit leg
has no coverage because fabriek has no matching running web or API target.
The source-analysis leg is also blocked by the same mandatory reachability
check, despite `agentic_sast.enabled: "true"` and `exploit: "false"`.
