"""A deliberately small predicate DSL with Python and TLA+ compilers.

The DSL supports only the operators named in the lifecycle proposal:

* boolean ``and``, ``or``, ``not``;
* equality and ordering comparisons;
* membership in finite sets;
* integer addition, subtraction, multiplication, floor division, and modulo;
* field access rooted at one state parameter (``state.field``).

Anything else is rejected with :class:`PredicateSyntaxError` that names the
source expression and the unsupported construct. There are no function calls,
loops, comprehensions, subscripts, lambdas, or side effects.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping


class PredicateSyntaxError(ValueError):
    """The predicate is outside the supported DSL."""


class PredicateTypeError(TypeError):
    """The predicate evaluated to a value of the wrong type."""


_COMPARE_OPS = {
    ast.Eq: "=",
    ast.NotEq: "#",
    ast.Lt: "<",
    ast.LtE: "=<",
    ast.Gt: ">",
    ast.GtE: ">=",
    ast.In: "\\in",
    ast.NotIn: "\\notin",
}

_BIN_OPS = {
    ast.Add: "+",
    ast.Sub: "-",
    ast.Mult: "*",
    ast.FloorDiv: "\\div",
    ast.Mod: "%",
}


@dataclass(frozen=True)
class Predicate:
    """One parsed expression that compiles to Python and TLA+."""

    source: str
    references: tuple[str, ...]
    _tree: ast.Expression = field(repr=False, compare=False)
    _parameter: str = field(repr=False, compare=False)
    _fields: frozenset[str] = field(repr=False, compare=False)
    _require_bool: bool = field(repr=False, compare=False, default=True)

    def evaluate(self, state: Any) -> Any:
        value = _Evaluator(self, state).evaluate(self._tree.body)
        if self._require_bool and not isinstance(value, bool):
            raise PredicateTypeError(
                f"predicate {self.source!r} must evaluate to boolean, "
                f"got {type(value).__name__}"
            )
        return value

    def to_tla(self, *, prime: bool = False) -> str:
        return _TlaCompiler(self, prime=prime).compile(self._tree.body)

    def as_python(self) -> Callable[[Any], bool]:
        def predicate(state: Any) -> bool:
            return self.evaluate(state)

        predicate.__name__ = "predicate"
        return predicate


def compile_predicate(
    source: str,
    fields: Iterable[str] | Mapping[str, Any],
    *,
    parameter: str = "state",
    require_bool: bool = True,
) -> Predicate:
    """Parse and validate ``source`` against the declared state fields."""

    if not isinstance(source, str) or not source.strip():
        raise PredicateSyntaxError("predicate source must be a non-empty string")
    field_names = frozenset(fields.keys() if isinstance(fields, Mapping) else fields)
    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as error:
        raise PredicateSyntaxError(
            f"invalid predicate {source!r}: {error.msg}"
        ) from error
    validator = _Validator(source, parameter, field_names)
    validator.validate(tree.body)
    return Predicate(
        source=source,
        references=tuple(validator.references),
        _tree=tree,
        _parameter=parameter,
        _fields=field_names,
        _require_bool=require_bool,
    )


class _Validator:
    def __init__(
        self, source: str, parameter: str, fields: frozenset[str]
    ) -> None:
        self.source = source
        self.parameter = parameter
        self.fields = fields
        self.references: list[str] = []

    def fail(self, reason: str) -> None:
        raise PredicateSyntaxError(
            f"invalid predicate {self.source!r}: {reason}"
        )

    def validate(self, node: ast.AST) -> None:
        method = getattr(self, f"_validate_{type(node).__name__}", None)
        if method is None:
            self.fail(f"{_describe(node)} is not supported")
        method(node)

    def _validate_Constant(self, node: ast.Constant) -> None:
        if node.value is None:
            self.fail("None is not supported")
        if isinstance(node.value, float):
            self.fail("float constants are not supported")
        if not isinstance(node.value, (bool, int, str)):
            self.fail(f"constant {node.value!r} is not supported")

    def _validate_BoolOp(self, node: ast.BoolOp) -> None:
        if not isinstance(node.op, (ast.And, ast.Or)):
            self.fail(f"boolean operator {type(node.op).__name__} is not supported")
        for value in node.values:
            self.validate(value)

    def _validate_UnaryOp(self, node: ast.UnaryOp) -> None:
        if not isinstance(node.op, (ast.Not, ast.USub, ast.UAdd)):
            self.fail(f"unary operator {type(node.op).__name__} is not supported")
        self.validate(node.operand)

    def _validate_BinOp(self, node: ast.BinOp) -> None:
        if type(node.op) not in _BIN_OPS:
            if isinstance(node.op, ast.Div):
                self.fail("true division is not supported")
            self.fail(f"binary operator {type(node.op).__name__} is not supported")
        self.validate(node.left)
        self.validate(node.right)

    def _validate_Compare(self, node: ast.Compare) -> None:
        for operator in node.ops:
            if type(operator) not in _COMPARE_OPS:
                self.fail(
                    f"comparison operator {type(operator).__name__} "
                    "is not supported"
                )
        self.validate(node.left)
        for comparator in node.comparators:
            self.validate(comparator)

    def _validate_Attribute(self, node: ast.Attribute) -> None:
        if not isinstance(node.value, ast.Name):
            self.fail("nested field access is not supported")
        if node.value.id != self.parameter:
            self.fail(
                f"unknown root name {node.value.id!r}; "
                f"only {self.parameter!r} is allowed"
            )
        if node.attr not in self.fields:
            allowed = ", ".join(sorted(self.fields))
            self.fail(
                f"unknown state field {node.attr!r}; allowed fields: {allowed}"
            )
        if node.attr not in self.references:
            self.references.append(node.attr)

    def _validate_Name(self, node: ast.Name) -> None:
        if node.id in {"True", "False"}:
            return
        self.fail(
            f"unknown root name {node.id!r}; only {self.parameter!r} is allowed"
        )

    def _validate_Tuple(self, node: ast.Tuple) -> None:
        for element in node.elts:
            self.validate(element)

    def _validate_List(self, node: ast.List) -> None:
        for element in node.elts:
            self.validate(element)

    def _validate_Set(self, node: ast.Set) -> None:
        for element in node.elts:
            self.validate(element)

    def _validate_Subscript(self, node: ast.Subscript) -> None:
        self.fail("subscripts are not supported")

    def _validate_Call(self, node: ast.Call) -> None:
        self.fail("function calls are not supported")

    def _validate_Lambda(self, node: ast.Lambda) -> None:
        self.fail("lambdas are not supported")

    def _validate_IfExp(self, node: ast.IfExp) -> None:
        self.fail("conditional expressions are not supported")

    def _validate_Dict(self, node: ast.Dict) -> None:
        self.fail("dictionaries are not supported")

    def _validate_ListComp(self, node: ast.ListComp) -> None:
        self.fail("comprehensions are not supported")

    def _validate_SetComp(self, node: ast.SetComp) -> None:
        self.fail("comprehensions are not supported")

    def _validate_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        self.fail("comprehensions are not supported")

    def _validate_JoinedStr(self, node: ast.JoinedStr) -> None:
        self.fail("f-strings are not supported")

    def _validate_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.fail("assignment expressions are not supported")

    def _validate_Starred(self, node: ast.Starred) -> None:
        self.fail("starred expressions are not supported")


def _describe(node: ast.AST) -> str:
    return type(node).__name__


class _TlaCompiler:
    def __init__(self, predicate: Predicate, *, prime: bool) -> None:
        self.predicate = predicate
        self.prime = prime
        self.parameter = predicate._parameter

    def compile(self, node: ast.AST, *, as_set: bool = False) -> str:
        method = getattr(self, f"_tla_{type(node).__name__}", None)
        if method is None:
            raise AssertionError(
                f"validated predicate contains unsupported node {type(node).__name__}"
            )
        return method(node, as_set=as_set)

    def _tla_Constant(self, node: ast.Constant, *, as_set: bool = False) -> str:
        del as_set
        if isinstance(node.value, bool):
            return "TRUE" if node.value else "FALSE"
        if isinstance(node.value, str):
            if '"' in node.value:
                raise PredicateSyntaxError(
                    f"invalid predicate {self.predicate.source!r}: "
                    "string constants containing a double quote are not supported"
                )
            return f'"{node.value}"'
        return str(node.value)

    def _tla_Attribute(self, node: ast.Attribute, *, as_set: bool = False) -> str:
        del as_set
        name = node.attr
        return f"{name}'" if self.prime else name

    def _tla_Name(self, node: ast.Name, *, as_set: bool = False) -> str:
        del as_set
        if node.id == "True":
            return "TRUE"
        if node.id == "False":
            return "FALSE"
        raise AssertionError(f"unvalidated name {node.id}")

    def _tla_BoolOp(self, node: ast.BoolOp, *, as_set: bool = False) -> str:
        del as_set
        operator = " /\\ " if isinstance(node.op, ast.And) else " \\/ "
        rendered = [self.compile(value) for value in node.values]
        return "(" + operator.join(rendered) + ")"

    def _tla_UnaryOp(self, node: ast.UnaryOp, *, as_set: bool = False) -> str:
        del as_set
        if isinstance(node.op, ast.Not):
            return f"(~{self.compile(node.operand)})"
        if isinstance(node.op, ast.USub):
            return f"(-{self.compile(node.operand)})"
        return self.compile(node.operand)

    def _tla_BinOp(self, node: ast.BinOp, *, as_set: bool = False) -> str:
        del as_set
        operator = _BIN_OPS[type(node.op)]
        return f"({self.compile(node.left)} {operator} {self.compile(node.right)})"

    def _tla_Compare(self, node: ast.Compare, *, as_set: bool = False) -> str:
        del as_set
        parts: list[str] = []
        left = node.left
        for operator, right in zip(node.ops, node.comparators):
            symbol = _COMPARE_OPS[type(operator)]
            right_text = self.compile(right, as_set=True)
            parts.append(f"({self.compile(left)} {symbol} {right_text})")
            left = right
        if len(parts) == 1:
            return parts[0]
        return "(" + " /\\ ".join(parts) + ")"

    def _tla_Tuple(self, node: ast.Tuple, *, as_set: bool = False) -> str:
        return self._sequence(node.elts, as_set=as_set)

    def _tla_List(self, node: ast.List, *, as_set: bool = False) -> str:
        return self._sequence(node.elts, as_set=as_set)

    def _tla_Set(self, node: ast.Set, *, as_set: bool = False) -> str:
        del as_set
        return "{" + ", ".join(self.compile(element) for element in node.elts) + "}"

    def _sequence(self, elements: list[ast.AST], *, as_set: bool) -> str:
        rendered = ", ".join(self.compile(element) for element in elements)
        if as_set:
            return "{" + rendered + "}"
        return "<<" + rendered + ">>"


class _Evaluator:
    def __init__(self, predicate: Predicate, state: Any) -> None:
        self.predicate = predicate
        self.state = state

    def evaluate(self, node: ast.AST) -> Any:
        method = getattr(self, f"_eval_{type(node).__name__}", None)
        if method is None:
            raise AssertionError(
                f"validated predicate contains unsupported node {type(node).__name__}"
            )
        return method(node)

    def _fail(self, detail: str) -> None:
        raise PredicateSyntaxError(
            f"invalid predicate {self.predicate.source!r}: {detail}"
        )

    def _type_fail(self, detail: str) -> None:
        raise PredicateTypeError(
            f"predicate {self.predicate.source!r}: {detail}"
        )

    def _eval_Constant(self, node: ast.Constant) -> Any:
        return node.value

    def _eval_Attribute(self, node: ast.Attribute) -> Any:
        if node.attr not in self.predicate._fields:
            self._fail(f"unknown state field {node.attr!r}")
        if isinstance(self.state, Mapping):
            if node.attr not in self.state:
                self._fail(f"state has no field {node.attr!r}")
            return self.state[node.attr]
        if not hasattr(self.state, node.attr):
            self._fail(f"state has no field {node.attr!r}")
        return getattr(self.state, node.attr)

    def _eval_Name(self, node: ast.Name) -> bool:
        if node.id == "True":
            return True
        if node.id == "False":
            return False
        raise AssertionError(f"unvalidated name {node.id}")

    def _eval_BoolOp(self, node: ast.BoolOp) -> bool:
        values = [self.evaluate(value) for value in node.values]
        for value in values:
            if not isinstance(value, bool):
                self._type_fail(
                    "boolean operands must be boolean, got "
                    f"{type(value).__name__}"
                )
        if isinstance(node.op, ast.And):
            return all(values)
        return any(values)

    def _eval_UnaryOp(self, node: ast.UnaryOp) -> Any:
        value = self.evaluate(node.operand)
        if isinstance(node.op, ast.Not):
            if not isinstance(value, bool):
                self._type_fail(
                    f"not requires a boolean, got {type(value).__name__}"
                )
            return not value
        self._require_int(value, "unary minus")
        if isinstance(node.op, ast.USub):
            return -value
        return value

    def _eval_BinOp(self, node: ast.BinOp) -> int:
        left = self.evaluate(node.left)
        right = self.evaluate(node.right)
        self._require_int(left, "arithmetic")
        self._require_int(right, "arithmetic")
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.FloorDiv):
            if right == 0:
                self._type_fail("floor division by zero")
            return left // right
        if isinstance(node.op, ast.Mod):
            if right == 0:
                self._type_fail("modulo by zero")
            return left % right
        raise AssertionError(f"unvalidated binary op {type(node.op).__name__}")

    def _eval_Compare(self, node: ast.Compare) -> bool:
        left = self.evaluate(node.left)
        for operator, comparator in zip(node.ops, node.comparators):
            right = self.evaluate(comparator)
            if not _compare(left, operator, right, self):
                return False
            left = right
        return True

    def _eval_Tuple(self, node: ast.Tuple) -> tuple[Any, ...]:
        return tuple(self.evaluate(element) for element in node.elts)

    def _eval_List(self, node: ast.List) -> list[Any]:
        return [self.evaluate(element) for element in node.elts]

    def _eval_Set(self, node: ast.Set) -> set[Any]:
        return {self.evaluate(element) for element in node.elts}

    def _require_int(self, value: Any, operation: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int):
            self._type_fail(
                f"{operation} requires integers, got {type(value).__name__}"
            )


def _compare(left: Any, operator: ast.AST, right: Any, evaluator: _Evaluator) -> bool:
    if isinstance(operator, ast.Eq):
        return left == right
    if isinstance(operator, ast.NotEq):
        return left != right
    if isinstance(operator, ast.In):
        try:
            return left in right
        except TypeError as error:
            evaluator._type_fail(f"membership failed: {error}")
    if isinstance(operator, ast.NotIn):
        try:
            return left not in right
        except TypeError as error:
            evaluator._type_fail(f"membership failed: {error}")
    if isinstance(operator, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
        try:
            if isinstance(operator, ast.Lt):
                return left < right
            if isinstance(operator, ast.LtE):
                return left <= right
            if isinstance(operator, ast.Gt):
                return left > right
            return left >= right
        except TypeError as error:
            evaluator._type_fail(f"ordering failed: {error}")
    raise AssertionError(f"unvalidated comparison {type(operator).__name__}")
