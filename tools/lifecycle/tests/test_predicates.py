"""Predicate DSL tests: one AST, two compilers."""

import pytest

from lifecycle_core.predicates import (
    PredicateSyntaxError,
    PredicateTypeError,
    compile_predicate,
)


FIELDS = {
    "lifecycle_state",
    "claim_uid",
    "claim_prepared",
    "claim_adopted",
    "observed_pvc_uid",
    "job_status",
    "unresolved_jobs",
    "writers",
    "archive_complete",
    "archive_entries",
    "expected_entries",
    "egress_accepted",
    "egress_global",
    "egress_address_count",
}


def _state(**overrides):
    base = {
        "lifecycle_state": "Empty",
        "claim_uid": "",
        "claim_prepared": 0,
        "claim_adopted": 0,
        "observed_pvc_uid": "",
        "job_status": "none",
        "unresolved_jobs": 0,
        "writers": 0,
        "archive_complete": 0,
        "archive_entries": 0,
        "expected_entries": 3,
        "egress_accepted": 0,
        "egress_global": 0,
        "egress_address_count": 0,
    }
    base.update(overrides)
    return base


def test_comparison_compiles_to_both_languages():
    predicate = compile_predicate("state.writers <= 1", FIELDS)
    assert predicate.evaluate(_state(writers=1)) is True
    assert predicate.evaluate(_state(writers=2)) is False
    assert predicate.to_tla() == "(writers =< 1)"


def test_boolean_and_membership_compile_to_tla():
    source = (
        'state.job_status in ("active", "unknown") '
        "and state.unresolved_jobs == 1"
    )
    predicate = compile_predicate(source, FIELDS)
    assert predicate.evaluate(_state(job_status="unknown", unresolved_jobs=1))
    assert not predicate.evaluate(_state(job_status="none", unresolved_jobs=1))
    assert predicate.to_tla() == (
        '((job_status \\in {"active", "unknown"}) '
        "/\\ (unresolved_jobs = 1))"
    )


def test_state_field_to_state_field_comparison():
    predicate = compile_predicate(
        "state.claim_uid == state.observed_pvc_uid", FIELDS
    )
    assert predicate.evaluate(
        _state(claim_uid="uid-old", observed_pvc_uid="uid-old")
    )
    assert not predicate.evaluate(
        _state(claim_uid="uid-old", observed_pvc_uid="uid-new")
    )
    assert predicate.to_tla() == "(claim_uid = observed_pvc_uid)"


def test_not_and_not_in_compile_to_tla():
    predicate = compile_predicate(
        'not (state.job_status in ("active", "unknown"))', FIELDS
    )
    assert predicate.evaluate(_state(job_status="gone"))
    assert not predicate.evaluate(_state(job_status="active"))
    assert predicate.to_tla() == '(~(job_status \\in {"active", "unknown"}))'

    not_in = compile_predicate(
        'state.job_status not in ("active", "unknown")', FIELDS
    )
    assert not_in.evaluate(_state(job_status="gone"))
    assert not_in.to_tla() == '(job_status \\notin {"active", "unknown"})'


def test_arithmetic_and_modulo_compile_to_tla():
    predicate = compile_predicate(
        "state.expected_entries > 0 "
        "and state.archive_entries == state.expected_entries",
        FIELDS,
    )
    assert predicate.evaluate(
        _state(expected_entries=3, archive_entries=3)
    )
    assert not predicate.evaluate(
        _state(expected_entries=3, archive_entries=2)
    )
    assert predicate.to_tla() == (
        "((expected_entries > 0) "
        "/\\ (archive_entries = expected_entries))"
    )

    arithmetic = compile_predicate(
        "state.expected_entries // 2 + state.expected_entries % 2",
        FIELDS,
        require_bool=False,
    )
    assert arithmetic.evaluate(_state(expected_entries=5)) == 3
    assert arithmetic.to_tla() == (
        "((expected_entries \\div 2) + (expected_entries % 2))"
    )


def test_boolean_constants_and_unary_minus():
    predicate = compile_predicate(
        "True and state.writers == 0", FIELDS
    )
    assert predicate.evaluate(_state(writers=0)) is True
    assert predicate.to_tla() == "(TRUE /\\ (writers = 0))"

    negative = compile_predicate("-state.expected_entries < 0", FIELDS)
    assert negative.evaluate(_state(expected_entries=3)) is True
    assert negative.to_tla() == "((-expected_entries) < 0)"


def test_prime_mode_switches_to_post_state_variables():
    predicate = compile_predicate("state.claim_prepared == 0", FIELDS)
    assert predicate.to_tla() == "(claim_prepared = 0)"
    assert predicate.to_tla(prime=True) == "(claim_prepared' = 0)"


def test_predicate_reads_object_attributes_too():
    class State:
        writers = 1

    predicate = compile_predicate("state.writers == 1", FIELDS)
    assert predicate.evaluate(State()) is True


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("len(state.writers) == 0", "function calls are not supported"),
        ("state.writers / 2 == 1", "true division is not supported"),
        ("state.writers[0] == 1", "subscripts are not supported"),
        ("state.claim.uid == 'x'", "nested field access is not supported"),
        ("state.unknown_field == 1", "unknown state field"),
        ("other.writers == 1", "unknown root name"),
        ("state.writers == 1 if True else False", "conditional expressions"),
        ("(lambda: 1)() == 1", "function calls are not supported"),
        ("state.writers == None", "None is not supported"),
    ],
)
def test_unsupported_syntax_is_rejected_with_a_clear_error(source, reason):
    with pytest.raises(PredicateSyntaxError) as excinfo:
        compile_predicate(source, FIELDS)
    message = str(excinfo.value)
    assert source in message
    assert reason in message


def test_non_boolean_guard_is_rejected_at_evaluation():
    predicate = compile_predicate("state.writers + 1", FIELDS)
    with pytest.raises(PredicateTypeError) as excinfo:
        predicate.evaluate(_state(writers=0))
    assert "boolean" in str(excinfo.value)


def test_missing_state_field_at_evaluation_is_reported():
    predicate = compile_predicate("state.writers == 0", FIELDS)
    with pytest.raises(PredicateSyntaxError) as excinfo:
        predicate.evaluate({})
    assert "writers" in str(excinfo.value)


def test_compile_predicate_reports_referenced_fields():
    predicate = compile_predicate(
        "state.writers == 0 and state.archive_complete == 0", FIELDS
    )
    assert predicate.references == ("writers", "archive_complete")
