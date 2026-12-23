import ast
from pathlib import Path
from typing import Any


_NO_EXPECTATION = object()


def generate_tests(python_sources: dict[str, str]) -> list[dict[str, Any]]:
    tests: list[dict[str, Any]] = []
    for path, source in python_sources.items():
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        if Path(path).stem.startswith(("test_", "tests_")):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name.startswith(("_", "test_")):
                continue
            arguments, expected = _infer_behavior(node)
            if expected is _NO_EXPECTATION:
                test_name = f"test_{node.name}_is_declared"
                description = f"Declaration smoke test: confirm {node.name} remains declared."
                test_type = "declaration"
                suggested_test = _declaration_test_source(path, node.name, test_name)
            else:
                test_name = f"test_{node.name}_behavior"
                description = f"Behavior test: {node.name} with inferred arguments returns {expected!r}."
                test_type = "behavior"
                suggested_test = _behavior_test_source(
                    path,
                    node.name,
                    test_name,
                    arguments,
                    expected,
                    isinstance(node, ast.AsyncFunctionDef),
                )
            tests.append({
                "file": path,
                "line": node.lineno,
                "function": node.name,
                "test_name": test_name,
                "description": description,
                "test_type": test_type,
                "arguments": arguments,
                "expected": expected if expected is not _NO_EXPECTATION else None,
                "suggested_test": suggested_test,
            })
    return tests


def write_generated_tests(tests: list[dict[str, Any]], destination: Path) -> str | None:
    if not tests:
        return None
    destination.mkdir(parents=True, exist_ok=True)
    filename = "test_codeguard_generated.py"
    lines = [
        "import ast",
        "import asyncio",
        "import os",
        "from pathlib import Path",
        "",
        "REPOSITORY = Path(os.environ.get('CODEGUARD_REPOSITORY', '/workspace'))",
        "",
    ]
    for test in tests:
        lines.extend([str(test["suggested_test"]), ""])
    (destination / filename).write_text("\n".join(lines), encoding="utf-8")
    return f"generated-tests/{filename}"


def _infer_behavior(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[list[Any], Any]:
    arguments: list[Any] = []
    parameters = list(node.args.posonlyargs) + list(node.args.args)
    kw_defaults = {arg.arg: default for arg, default in zip(
        node.args.kwonlyargs,
        node.args.kw_defaults,
    ) if default is not None}

    positional_defaults = [None] * (len(parameters) - len(node.args.defaults))
    positional_defaults.extend(node.args.defaults)

    for index, argument in enumerate(parameters):
        default = positional_defaults[index] if index < len(positional_defaults) else None
        arguments.append(_infer_argument(argument, default))

    for argument in node.args.kwonlyargs:
        arguments.append(_infer_argument(argument, kw_defaults.get(argument.arg)))

    return_nodes = [
        child
        for child in ast.walk(node)
        if isinstance(child, ast.Return) and child.value is not None
    ]
    if not return_nodes:
        return arguments, _NO_EXPECTATION

    return_expression = return_nodes[0].value
    if isinstance(return_expression, ast.Constant):
        return arguments, ast.literal_eval(return_expression)
    if isinstance(return_expression, ast.Name):
        for argument in parameters:
            if argument.arg == return_expression.id:
                index = next(
                    (item for item, candidate in enumerate(parameters)
                     if candidate.arg == return_expression.id),
                    0,
                )
                return arguments, arguments[index]
        return arguments, _NO_EXPECTATION
    if isinstance(return_expression, ast.BinOp):
        values = {
            argument.arg: arguments[index]
            for index, argument in enumerate(parameters)
            if index < len(arguments)
        }
        expected = _evaluate_expression(return_expression, values)
        if expected is not _NO_EXPECTATION:
            return arguments, expected
    if isinstance(return_expression, ast.Compare):
        return arguments, _NO_EXPECTATION
    if isinstance(return_expression, (ast.List, ast.Tuple, ast.Dict, ast.Set)):
        try:
            return arguments, ast.literal_eval(return_expression)
        except (ValueError, TypeError):
            pass
    return arguments, _NO_EXPECTATION


def _infer_argument(argument: ast.arg, default: ast.expr | None) -> Any:
    if default is not None:
        try:
            return ast.literal_eval(default)
        except (ValueError, TypeError):
            pass
    annotation = argument.annotation
    annotation_name = ast.unparse(annotation).lower() if annotation is not None else ""
    if "str" in annotation_name:
        return "sample"
    if "bool" in annotation_name:
        return True
    if "float" in annotation_name:
        return 2.5
    if "list" in annotation_name or "tuple" in annotation_name:
        return []
    if "dict" in annotation_name:
        return {}
    name = argument.arg.lower()
    if any(token in name for token in ("text", "name", "string", "path", "expression")):
        return "sample"
    if "bool" in name:
        return True
    if any(token in name for token in ("count", "index", "number", "num", "age")):
        return 2
    return 6


def _evaluate_expression(expression: ast.expr, values: dict[str, Any]) -> Any:
    if isinstance(expression, ast.Constant):
        return expression.value
    if isinstance(expression, ast.Name):
        return values.get(expression.id, _NO_EXPECTATION)
    if isinstance(expression, ast.BinOp):
        left = _evaluate_expression(expression.left, values)
        right = _evaluate_expression(expression.right, values)
        if left is _NO_EXPECTATION or right is _NO_EXPECTATION:
            return _NO_EXPECTATION
        try:
            if isinstance(expression.op, ast.Add):
                return left + right
            if isinstance(expression.op, ast.Sub):
                return left - right
            if isinstance(expression.op, ast.Mult):
                return left * right
            if isinstance(expression.op, ast.Div):
                if right == 0:
                    return _NO_EXPECTATION
                return left / right
            if isinstance(expression.op, ast.FloorDiv):
                if right == 0:
                    return _NO_EXPECTATION
                return left // right
            if isinstance(expression.op, ast.Mod):
                if right == 0:
                    return _NO_EXPECTATION
                return left % right
            if isinstance(expression.op, ast.Pow):
                return left ** right
        except (ArithmeticError, TypeError, ValueError):
            return _NO_EXPECTATION
    return _NO_EXPECTATION


def _behavior_test_source(
    path: str,
    function: str,
    test_name: str,
    arguments: list[Any],
    expected: Any,
    is_async: bool,
) -> str:
    arguments_repr = ", ".join(repr(argument) for argument in arguments)
    call = f"function({arguments_repr})"
    execution = f"asyncio.run({call})" if is_async else call
    return (
        f"def {test_name}():\n"
        f"    source = (REPOSITORY / {path!r}).read_text(encoding='utf-8')\n"
        f"    tree = ast.parse(source)\n"
        f"    node = next((item for item in ast.walk(tree) "
        f"if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) "
        f"and item.name == {function!r}), None)\n"
        f"    assert node is not None\n"
        f"    module = ast.Module(body=[node], type_ignores=[])\n"
        f"    ast.fix_missing_locations(module)\n"
        f"    namespace = {{'__builtins__': {{}}}}\n"
        f"    exec(compile(module, {path!r}, 'exec'), namespace)\n"
        f"    function = namespace[{function!r}]\n"
        f"    assert {execution} == {expected!r}\n"
    )


def _declaration_test_source(path: str, function: str, test_name: str) -> str:
    return (
        f"def {test_name}():\n"
        f"    source = (REPOSITORY / {path!r}).read_text(encoding='utf-8')\n"
        f"    tree = ast.parse(source)\n"
        f"    assert any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) "
        f"and node.name == {function!r} for node in ast.walk(tree))\n"
    )
