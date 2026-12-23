import ast
import re
from pathlib import Path

MAX_SYMBOLS = 1000


def parse_source(relative_path: str, source: str) -> list[dict[str, str | int]]:
    extension = Path(relative_path).suffix.lower()
    if extension == ".py":
        return _parse_python(relative_path, source)
    if extension == ".java":
        return _parse_java(relative_path, source)
    if extension in {".js", ".jsx", ".ts", ".tsx"}:
        return _parse_javascript(relative_path, source)
    if extension in {".go"}:
        return _parse_go(relative_path, source)
    if extension in {".rs"}:
        return _parse_rust(relative_path, source)
    if extension in {".c", ".h", ".cpp", ".cc"}:
        return _parse_c_cpp(relative_path, source)
    if extension == ".cs":
        return _parse_csharp(relative_path, source)
    if extension == ".rb":
        return _parse_ruby(relative_path, source)
    if extension == ".php":
        return _parse_php(relative_path, source)
    if extension == ".swift":
        return _parse_swift(relative_path, source)
    if extension == ".kt":
        return _parse_kotlin(relative_path, source)
    return []


def _parse_python(relative_path: str, source: str) -> list[dict[str, str | int]]:
    symbols: list[dict[str, str | int]] = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return symbols
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(_symbol(relative_path, node.name, "function", node.lineno))
        elif isinstance(node, ast.ClassDef):
            symbols.append(_symbol(relative_path, node.name, "class", node.lineno))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            symbols.append(_symbol(relative_path, ast.unparse(node), "import", node.lineno))
    return symbols


def _parse_java(relative_path: str, source: str) -> list[dict[str, str | int]]:
    symbols = []
    patterns = (
        (r"\b(package|import)\s+([^;]+);", "import"),
        (r"\b(class|interface|enum|record)\s+([A-Za-z_$][\w$]*)", None),
        (r"(?:public|protected|private)?\s*(?:static\s+|final\s+|abstract\s+|synchronized\s+)*"
         r"(?:[\w<>\[\].,$?]+)\s+([A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*(?:throws\s+[^{]+)?\{",
         "function"),
    )
    symbols.extend(_matches(relative_path, source, patterns[0][0], patterns[0][1], group=2))
    for match in re.finditer(patterns[1][0], source):
        symbols.append(_match_symbol(relative_path, source, match, match.group(2), match.group(1).lower()))
    for match in re.finditer(patterns[2][0], source):
        symbols.append(_match_symbol(relative_path, source, match, match.group(1), "function"))
    return symbols


def _parse_javascript(relative_path: str, source: str) -> list[dict[str, str | int]]:
    patterns = (
        (r"(?:import\s+(?:.+?\s+from\s+)?['\"`][^'\"`]+['\"`]|\bexport\s+.+?\bfrom\s+['\"`][^'\"`]+['\"`])",
         "import"),
        (r"(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)", "class"),
        (r"(?:export\s+(?:default\s+)?)?(?:async\s+)?function(?:\s*\*)?\s+([A-Za-z_$][\w$]*)", "function"),
        (r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>", "function"),
    )
    return _run_patterns(relative_path, source, patterns)


def _parse_go(relative_path: str, source: str) -> list[dict[str, str | int]]:
    patterns = (
        (r"\bimport\s+(?:\(\s*)?[\"`]", "import"),
        (r"\btype\s+([A-Za-z_][\w]*)\s+(?:struct|interface)\b", "type"),
        (r"\bfunc\s+(?:\([^)]*\)\s*)?([A-Za-z_][\w]*)\s*\(", "function"),
    )
    return _run_patterns(relative_path, source, patterns)


def _parse_rust(relative_path: str, source: str) -> list[dict[str, str | int]]:
    patterns = (
        (r"\b(?:pub\s+)?(?:mod|use)\s+([^;\n{]+)", "import"),
        (r"\b(?:pub\s+)?(?:struct|enum|trait)\s+([A-Za-z_][\w]*)", "type"),
        (r"\b(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_][\w]*)", "function"),
        (r"\bimpl(?:<[^>{}]+>)?\s+(?:[\w:<>&]+)", "class"),
    )
    return _run_patterns(relative_path, source, patterns)


def _parse_c_cpp(relative_path: str, source: str) -> list[dict[str, str | int]]:
    patterns = (
        (r"^\s*#\s*(?:include)\s*[<\"][^>\"]+[>\"]", "import"),
        (r"\b(?:class|struct|enum)\s+([A-Za-z_][\w]*)", "type"),
        (r"(?:^|\n)\s*(?:[\w:*&<>~]+\s+)+([~A-Za-z_][\w:]*)\s*\([^;{}]*\)\s*(?:const\s*)?(?:\{|;)",
         "function"),
    )
    return _run_patterns(relative_path, source, patterns)


def _parse_csharp(relative_path: str, source: str) -> list[dict[str, str | int]]:
    patterns = (
        (r"\b(?:using)\s+([^;]+);", "import"),
        (r"\b(?:public|internal|private|protected)?\s*(?:sealed\s+|abstract\s+|static\s+)*"
         r"(?:class|interface|struct|enum|record)\s+([A-Za-z_][\w]*)", "type"),
        (r"(?:public|internal|private|protected)?\s*(?:static\s+|async\s+|virtual\s+|override\s+|abstract\s+)*"
         r"[A-Za-z_][\w<>\[\].]*\s+([A-Za-z_][\w]*)\s*\([^;{}]*\)\s*(?:=>|{)", "function"),
    )
    return _run_patterns(relative_path, source, patterns)


def _parse_ruby(relative_path: str, source: str) -> list[dict[str, str | int]]:
    patterns = (
        (r"^\s*(?:require|require_relative)\s+['\"]([^'\"]+)['\"]", "import"),
        (r"^\s*(?:class|module)\s+([A-Za-z_][\w]*(?:::[A-Za-z_][\w]*)*)", "type"),
        (r"^\s*def\s+(?:self\.)?([A-Za-z_][\w]*(?:[=!?\w])*)", "function"),
    )
    return _run_patterns(relative_path, source, patterns)


def _parse_php(relative_path: str, source: str) -> list[dict[str, str | int]]:
    patterns = (
        (r"\b(?:require|require_once|include|include_once|use)\s+(?:\(?\s*)['\"]?([^;'\"\n]+)", "import"),
        (r"\b(?:abstract\s+|final\s+)?(?:class|interface|trait|enum)\s+([A-Za-z_][\w]*)", "type"),
        (r"\b(?:public\s+|protected\s+|private\s+|static\s+)*function\s+&?\s*([A-Za-z_][\w]*)", "function"),
    )
    return _run_patterns(relative_path, source, patterns)


def _parse_swift(relative_path: str, source: str) -> list[dict[str, str | int]]:
    patterns = (
        (r"\b(?:import)\s+([A-Za-z_][\w.]*)", "import"),
        (r"\b(?:public\s+|open\s+|internal\s+|private\s+|fileprivate\s+)*"
         r"(?:class|struct|enum|protocol|actor)\s+([A-Za-z_][\w]*)", "type"),
        (r"\b(?:public\s+|open\s+|internal\s+|private\s+|fileprivate\s+|static\s+)*"
         r"func\s+([A-Za-z_][\w]*)", "function"),
    )
    return _run_patterns(relative_path, source, patterns)


def _parse_kotlin(relative_path: str, source: str) -> list[dict[str, str | int]]:
    patterns = (
        (r"\bimport\s+([A-Za-z0-9_.*]+)", "import"),
        (r"\b(?:public\s+|internal\s+|private\s+|protected\s+)*"
         r"(?:data\s+|sealed\s+|abstract\s+|open\s+)*"
         r"(?:class|interface|object|enum\s+class)\s+([A-Za-z_][\w]*)", "type"),
        (r"\b(?:public\s+|internal\s+|private\s+|protected\s+|suspend\s+|inline\s+|operator\s+|override\s+)*"
         r"fun\s+(?:<[^>]+>\s*)?(?:[\w.]+\.)?([A-Za-z_][\w]*)", "function"),
    )
    return _run_patterns(relative_path, source, patterns)


def _run_patterns(
    relative_path: str,
    source: str,
    patterns: tuple[tuple[str, str], ...],
) -> list[dict[str, str | int]]:
    symbols = []
    for pattern, kind in patterns:
        for match in re.finditer(pattern, source, re.MULTILINE):
            name = match.group(1).strip() if match.lastindex else match.group(0).strip()
            symbols.append(_match_symbol(relative_path, source, match, name, kind))
    symbols.sort(key=lambda item: (int(item["line"]), str(item["kind"]), str(item["name"])))
    return symbols[:MAX_SYMBOLS]


def _matches(
    relative_path: str,
    source: str,
    pattern: str,
    kind: str,
    group: int = 1,
) -> list[dict[str, str | int]]:
    return [
        _match_symbol(relative_path, source, match, match.group(group).strip(), kind)
        for match in re.finditer(pattern, source)
    ]


def _match_symbol(
    relative_path: str,
    source: str,
    match: re.Match,
    name: str,
    kind: str,
) -> dict[str, str | int]:
    line = source.count("\n", 0, match.start()) + 1
    return _symbol(relative_path, name, kind, line)


def _symbol(relative_path: str, name: str, kind: str, line: int) -> dict[str, str | int]:
    return {"file": relative_path, "name": name, "kind": kind, "line": line}
