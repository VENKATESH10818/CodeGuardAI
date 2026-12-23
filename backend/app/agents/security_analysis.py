import ast
import re

from app.models.schemas import Finding

_SECRET_NAME = re.compile(r"(password|passwd|secret|api[_-]?key|token)", re.I)
_SECRET_VALUE = re.compile(r"(?i)(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16})")


def analyze_python(relative_path: str, source: str) -> list[Finding]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    lines = source.splitlines()
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else ""
            if name == "eval":
                findings.append(_finding(relative_path, node.lineno, "Unsafe dynamic evaluation",
                    "eval() executes dynamically supplied Python and can lead to code execution.",
                    "Avoid eval(); parse expected input with a safe parser or use an explicit lookup.",
                    lines, "high", "eval"))
            call_name = node.func.attr if isinstance(node.func, ast.Attribute) else name
            if call_name in {"run", "Popen", "call"} and any(
                keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True
                for keyword in node.keywords
            ):
                findings.append(_finding(relative_path, node.lineno, "Shell-enabled subprocess",
                    "shell=True can allow command injection when arguments contain untrusted data.",
                    "Pass an argument list and keep shell=False; validate values from untrusted sources.",
                    lines, "high", "subprocess"))
            if isinstance(node.func, ast.Attribute) and node.func.attr in {"execute", "executemany"} and node.args:
                query = node.args[0]
                if isinstance(query, (ast.JoinedStr, ast.BinOp, ast.Call)):
                    findings.append(_finding(relative_path, node.lineno, "Potential SQL injection",
                        "The SQL query appears to be constructed dynamically; confirm values are parameterized.",
                        "Use parameterized queries (for example, cursor.execute('... WHERE id = ?', (value,))).",
                        lines, "medium", "sql"))
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value:
                names = [target.id for target in targets if isinstance(target, ast.Name)]
                if any(_SECRET_NAME.search(name) for name in names) or _SECRET_VALUE.search(value.value):
                    findings.append(_finding(relative_path, node.lineno, "Possible hardcoded credential",
                        "A credential-like value is assigned directly in source code; treat this as a potential exposure.",
                        "Load secrets from environment variables or a secret manager, and rotate any real exposed credential.",
                        lines, "high", "credential"))
    return findings


def analyze_java(relative_path: str, source: str) -> list[Finding]:
    findings: list[Finding] = []
    for number, line in enumerate(source.splitlines(), 1):
        if re.search(r"\beval\s*\(", line):
            findings.append(_finding(relative_path, number, "Dynamic evaluation",
                "Dynamic evaluation can execute untrusted expressions.",
                "Avoid evaluating input as code; parse an explicitly supported data format.",
                source.splitlines(), "high", "eval"))
        if re.search(r"(password|api[_-]?key|secret)\s*=\s*\"[^\"]+\"", line, re.I):
            findings.append(_finding(relative_path, number, "Possible hardcoded credential",
                "A credential-like value appears to be embedded in source.",
                "Load secrets from configuration outside source control and rotate real exposed credentials.",
                source.splitlines(), "high", "credential"))
    return findings


def _finding(path: str, line: int, title: str, message: str, suggestion: str,
             lines: list[str], severity: str, suffix: str) -> Finding:
    original = lines[line - 1].strip() if 0 < line <= len(lines) else ""
    return Finding(id=f"security-{path}-{line}-{suffix}", category="security",
                   severity=severity, title=title, file=path, line=line,
                   message=message, original=original, suggestion=suggestion,
                   confidence="medium" if "Potential" in title or "Possible" in title else "high")
