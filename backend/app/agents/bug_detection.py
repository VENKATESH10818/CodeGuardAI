import ast

from app.models.schemas import Finding


def analyze_python(relative_path: str, source: str) -> list[Finding]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    findings: list[Finding] = []
    lines = source.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv)):
            if isinstance(node.right, ast.Constant) and node.right.value == 0:
                message = "This expression divides by the literal zero."
                suggestion = "Use a non-zero denominator or handle this case before dividing."
                confidence = "high"
            else:
                message = "The denominator may be zero at runtime."
                suggestion = "Validate the denominator is non-zero before performing this division."
                confidence = "medium"
            findings.append(Finding(
                id=f"bug-{relative_path}-{node.lineno}-division",
                category="bug", severity="high" if confidence == "high" else "medium",
                title="Potential division by zero", file=relative_path, line=node.lineno,
                message=message, original=_line(lines, node.lineno), suggestion=suggestion,
                confidence=confidence,
            ))
        if isinstance(node, ast.ExceptHandler) and (node.body == [] or (
            len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
        )):
            findings.append(Finding(
                id=f"bug-{relative_path}-{node.lineno}-empty-except",
                category="bug", severity="medium", title="Empty exception handler",
                file=relative_path, line=node.lineno,
                message="The exception is silently ignored, which can hide failures.",
                original=_line(lines, node.lineno),
                suggestion="Handle the exception explicitly or log it and re-raise when appropriate.",
                confidence="high",
            ))
    return findings


def _line(lines: list[str], number: int) -> str:
    return lines[number - 1].strip() if 0 < number <= len(lines) else ""
