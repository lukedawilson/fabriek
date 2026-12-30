"""Contract tests for the domain-contract design rules and schema.

The domain contract is a normative design artifact checked by stage review:
there is no executable validator in this repo yet, so the schema and the
rule/prompt wording must stay coherent and must not claim builder-specific
mechanical checks that do not exist here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "tools" / "domain-contract.schema.json"
RULES = ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details"
DOMAIN_STANDARDS = RULES / "extensions/design/domain-standards/domain-standards.md"
FUNCTIONAL_DESIGN = RULES / "construction/functional-design.md"
CODE_GENERATION = RULES / "construction/code-generation.md"
FD_PROFILE = RULES / "extensions/review/stage-review/profiles/functional-design.md"
CG_PROFILE = RULES / "extensions/review/stage-review/profiles/code-generation.md"
STAGE_REVIEW_COMMAND = ROOT / ".opencode/commands/stage-review.md"
DEV_AGENT = ROOT / "fabriek/sdk_agents/dev.agent.md"
REVIEW_AGENT = ROOT / "fabriek/sdk_agents/review.agent.md"
DEV_TEMPLATE = ROOT / "src/fabriek/engine/onboarding/templates/dev.agent.md"
REVIEW_TEMPLATE = ROOT / "src/fabriek/engine/onboarding/templates/review.agent.md"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_schema_declares_contract_fields_and_semantics():
    schema = json.loads(_text(SCHEMA))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {
        "schemaVersion",
        "unit",
        "status",
        "scope",
        "types",
        "relationships",
        "operations",
        "callSurface",
        "counts",
    }
    props = schema["properties"]
    assert props["schemaVersion"] == {"const": 1}
    assert props["status"]["enum"] == ["design", "implemented"]
    assert props["unit"]["pattern"] == "^unit-[0-9]+$"

    file_pattern = props["scope"]["properties"]["files"]["items"]["pattern"]
    assert file_pattern.endswith(r"\.py$")
    assert re.fullmatch(file_pattern, "src/fabriek/engine/example.py")
    assert not re.fullmatch(file_pattern, "src/fabriek/engine/example.cs")
    assert not re.fullmatch(file_pattern, "aidlc-docs/notes.py")

    type_props = props["types"]["items"]["properties"]
    assert type_props["role"]["enum"] == [
        "entity",
        "value-object",
        "domain-service",
        "application-service",
        "interface",
        "static-helper",
        "enum",
    ]
    assert set(props["types"]["items"]["required"]) == {
        "fullName",
        "file",
        "role",
        "properties",
        "methods",
    }
    assert set(type_props["methods"]["items"]["required"]) == {"name", "arity"}
    assert type_props["methods"]["items"]["properties"]["arity"]["type"] == "integer"

    rel_props = props["relationships"]["items"]["properties"]
    assert rel_props["cardinality"]["enum"] == ["1", "0..1", "1..*", "0..*"]
    assert set(props["relationships"]["items"]["required"]) == {
        "from",
        "to",
        "cardinality",
        "label",
    }

    op_props = props["operations"]["items"]["properties"]
    assert set(props["operations"]["items"]["required"]) == {
        "name",
        "owner",
        "kind",
        "placement",
        "targetEntities",
        "entryPoints",
        "entityPlacementAttempt",
        "cohesionViolation",
    }
    assert op_props["kind"]["enum"] == [
        "entity-behaviour",
        "value-object-behaviour",
        "domain-service",
        "application-service",
    ]
    assert op_props["placement"]["type"] == "integer"
    assert set(op_props["entityPlacementAttempt"]["required"]) == {"type", "member"}

    assert set(props["callSurface"]["items"]["required"]) == {"from", "to"}
    assert set(props["counts"]["required"]) == {
        "entities",
        "valueObjects",
        "domainServices",
        "applicationServices",
        "interfaces",
        "staticHelpers",
        "enums",
        "methods",
    }


def test_rules_reference_contract_schema_blocks_and_review_checks():
    fd = _text(FUNCTIONAL_DESIGN)
    for phrase in (
        "domain-contract.json",
        "tools/domain-contract.schema.json",
        "domain-contract:entity-inventory",
        "domain-contract:erd",
        "domain-contract:ownership",
        "Stage Review Gate",
    ):
        assert phrase in fd, phrase

    cg = _text(CODE_GENERATION)
    for phrase in (
        "domain-contract.json",
        "## Domain contract scope",
        "scope.files",
        "domain-contract:entity-inventory",
        "domain-contract:erd",
        "domain-contract:ownership",
        "implemented",
    ):
        assert phrase in cg, phrase

    ds = _text(DOMAIN_STANDARDS)
    assert "There is no mechanical scan" not in ds
    for phrase in (
        "domain-contract.json",
        "tools/domain-contract.schema.json",
        "domain-contract:entity-inventory",
        "domain-contract:erd",
        "domain-contract:ownership",
        "no executable domain-contract validator",
        "legacy pre-extension units",
    ):
        assert phrase in ds, phrase

    fd_profile = _text(FD_PROFILE)
    for phrase in (
        "domain-contract.json",
        "domain-contract:entity-inventory",
        "domain-contract:erd",
        "domain-contract:ownership",
    ):
        assert phrase in fd_profile, phrase

    cg_profile = _text(CG_PROFILE)
    for phrase in (
        "domain-contract.json",
        "## Domain contract scope",
        "status: implemented",
    ):
        assert phrase in cg_profile, phrase

    command = _text(STAGE_REVIEW_COMMAND)
    for phrase in (
        "domain-contract.json",
        "domain-contract:entity-inventory",
        "domain-contract:erd",
        "domain-contract:ownership",
        "no executable domain-contract validator",
    ):
        assert phrase in command, phrase


def test_changed_rules_prompts_do_not_claim_builder_specific_tooling():
    texts = {
        path: _text(path)
        for path in (
            DOMAIN_STANDARDS,
            FUNCTIONAL_DESIGN,
            CODE_GENERATION,
            FD_PROFILE,
            CG_PROFILE,
            STAGE_REVIEW_COMMAND,
            DEV_AGENT,
            REVIEW_AGENT,
            DEV_TEMPLATE,
            REVIEW_TEMPLATE,
        )
    }
    forbidden = (
        "FF18",
        "FF19",
        "FF20",
        "Roslyn",
        "--validate-domain-contract",
        "--render-domain-contract",
        "DomainContract.cs",
        "System.Text.Json",
        "Newtonsoft",
        ".cs",
    )
    for path, text in texts.items():
        for token in forbidden:
            assert token not in text, f"{path}: {token}"


def test_agent_prompts_carry_domain_contract_obligations():
    for dev_text in (_text(DEV_AGENT), _text(DEV_TEMPLATE)):
        for phrase in (
            "domain-contract.json",
            "## Domain contract scope",
            "domain-contract:entity-inventory",
            "domain-contract:erd",
            "domain-contract:ownership",
            "never silently rewrite approved design semantics",
        ):
            assert phrase.lower() in dev_text.lower(), phrase
        assert "no executable domain-contract validator" in dev_text

    for review_text in (_text(REVIEW_AGENT), _text(REVIEW_TEMPLATE)):
        for phrase in (
            "domain-contract.json",
            "domain-entities.md",
            "erd.md",
            "entityPlacementAttempt",
            "cohesionViolation",
            "service/entity balance",
            "no executable domain-contract validator",
        ):
            assert phrase in review_text, phrase

    dev_template_text = _text(DEV_TEMPLATE)
    assert "{{SANDBOX_NOTES}}" in dev_template_text
    assert "{{IMPOSSIBLE_SET}}" in dev_template_text
