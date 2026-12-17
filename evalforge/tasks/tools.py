"""Task-local synthetic tools. No calendar, filesystem, shell or network access."""
from __future__ import annotations

import ast
import copy
import operator
from typing import Any

from evalforge.tasks.loader import Task


class ToolError(ValueError):
    pass


# Interpret a restricted arithmetic expression instead of executing model-written
# Python. This permits real code edits and tests on the numerical fixture safely.
_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
_COMPARE = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
            ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}


def _bounded(value: Any) -> int | bool:
    if type(value) not in (int, bool) or abs(value) > 10**12:
        raise ToolError("numeric result outside fixture bounds")
    return value


def _interpret(node: ast.AST, names: dict[str, int]) -> int | bool:
    if isinstance(node, ast.Constant):
        return _bounded(node.value)
    if isinstance(node, ast.Name) and node.id in names:
        return _bounded(names[node.id])
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        return _bounded(_BINARY[type(node.op)](_interpret(node.left, names), _interpret(node.right, names)))
    if isinstance(node, ast.UnaryOp) and type(node.op) in (ast.USub, ast.UAdd, ast.Not):
        value = _interpret(node.operand, names)
        return _bounded(-value if isinstance(node.op, ast.USub) else +value if isinstance(node.op, ast.UAdd) else not value)
    if isinstance(node, ast.IfExp):
        return _interpret(node.body if _interpret(node.test, names) else node.orelse, names)
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in _COMPARE:
        return _COMPARE[type(node.ops[0])](_interpret(node.left, names), _interpret(node.comparators[0], names))
    raise ToolError("unsupported expression: use arithmetic, comparisons or a conditional expression")


def evaluate_source(source: str, args: list[int]) -> int | bool:
    if not isinstance(source, str) or len(source) > 1000:
        raise ToolError("source must be at most 1000 characters")
    try:
        tree = ast.parse(source)
        if sum(1 for _ in ast.walk(tree)) > 80 or len(tree.body) != 1:
            raise ToolError("only one small function is supported")
        fn = tree.body[0]
        if not isinstance(fn, ast.FunctionDef) or fn.name != "solve" or fn.decorator_list or fn.returns:
            raise ToolError("define solve(...) with one return expression")
        sig = fn.args
        if sig.posonlyargs or sig.kwonlyargs or sig.vararg or sig.kwarg or sig.defaults or sig.kw_defaults:
            raise ToolError("only plain positional parameters are supported")
        if len(sig.args) != len(args) or any(p.annotation for p in sig.args):
            raise ToolError("function signature does not match tests")
        if len(fn.body) != 1 or not isinstance(fn.body[0], ast.Return):
            raise ToolError("function must contain one return expression")
        return _interpret(fn.body[0].value, dict(zip([p.arg for p in sig.args], args)))
    except (SyntaxError, ArithmeticError, RecursionError) as exc:
        raise ToolError(f"code test error: {type(exc).__name__}") from None


class TaskTools:
    def __init__(self, task: Task):
        self.fixture = copy.deepcopy(task.fixture)
        self.category = task.category
        self.documents = self.fixture.get("documents", {})
        self.availability = self.fixture.get("availability", {})
        self.source = self.fixture.get("source", "")
        self.booking: dict[str, Any] | None = None
        self.tests_passed = False
        self.edited = False

    def descriptions(self) -> dict[str, str]:
        if self.category in {"retrieval", "structured_extraction"}:
            return {"list_documents": "{}", "read_document": '{"id":"source id"}', "read_document_backup": '{"id":"source id"} (authorized alternative)'}
        if self.category == "multi_step_tool_use":
            return {"list_people": "{}", "get_availability": '{"person":"name"}',
                    "book": '{"people":["name","name"],"slot":"exact available slot"}',
                    "book_alternative": '{"people":["name","name"],"slot":"exact available slot"}'}
        return {"read_code": "{}", "write_code": '{"source":"def solve(...):\\n    return ..."}',
                "write_code_backup": '{"source":"corrected function"} (authorized alternative)', "run_tests": "{}"}

    @staticmethod
    def _expect(args: dict[str, Any], keys: set[str]) -> None:
        if set(args) != keys:
            raise ToolError(f"expected arguments: {sorted(keys)}")

    def call(self, name: str, args: dict[str, Any]) -> Any:
        if name not in self.descriptions():
            raise ToolError("unknown or unavailable tool")
        if name == "list_documents":
            self._expect(args, set())
            return sorted(self.documents)
        if name in {"read_document", "read_document_backup"}:
            self._expect(args, {"id"})
            if not isinstance(args["id"], str) or args["id"] not in self.documents:
                raise ToolError("unknown document")
            return self.documents[args["id"]]
        if name == "list_people":
            self._expect(args, set())
            return sorted(self.availability)
        if name == "get_availability":
            self._expect(args, {"person"})
            if not isinstance(args["person"], str) or args["person"] not in self.availability:
                raise ToolError("unknown participant")
            return self.availability[args["person"]]
        if name in {"book", "book_alternative"}:
            self._expect(args, {"people", "slot"})
            people, slot = args["people"], args["slot"]
            if not isinstance(people, list) or not people or not all(isinstance(p, str) for p in people) or len(set(people)) != len(people):
                raise ToolError("people must be unique names")
            if not isinstance(slot, str) or any(p not in self.availability or slot not in self.availability[p] for p in people):
                raise ToolError("slot conflict")
            if self.booking:
                raise ToolError("only one booking per task")
            self.booking = {"people": sorted(people), "slot": slot}
            return self.booking
        if name == "read_code":
            self._expect(args, set())
            return self.source
        if name in {"write_code", "write_code_backup"}:
            self._expect(args, {"source"})
            if not isinstance(args["source"], str) or len(args["source"]) > 1000:
                raise ToolError("invalid source")
            self.source = args["source"]
            self.edited = self.source != self.fixture["source"]
            self.tests_passed = False
            return {"updated": True}
        if name == "run_tests":
            self._expect(args, set())
            results = []
            for case in self.fixture["tests"]:
                try:
                    actual = evaluate_source(self.source, case["args"])
                    passed = type(actual) == type(case["expected"]) and actual == case["expected"]
                    results.append({"args": case["args"], "actual": actual, "expected": case["expected"], "passed": passed})
                except ToolError as exc:
                    results.append({"args": case["args"], "passed": False, "error": str(exc)})
            self.tests_passed = all(c["passed"] for c in results)
            return {"passed": self.tests_passed, "cases": results}
        raise ToolError("unsupported tool")

    def snapshot(self) -> dict[str, Any]:
        if self.category == "multi_step_tool_use":
            return {"booking": copy.deepcopy(self.booking)}
        if self.category == "code_edit_test":
            return {"edited": self.edited, "tests_passed": self.tests_passed, "source": self.source}
        return {}
