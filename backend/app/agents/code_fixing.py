import ast
import re
import shutil
from pathlib import Path

from app.models.schemas import Finding


def propose_fixes(findings: list[Finding]) -> list[dict[str, str | int]]:
    return [_fix_record(finding, status="suggested") for finding in findings]


def apply_fixes(
    repository: Path,
    findings: list[Finding],
) -> dict:
    modified_root = repository.parent / "modified-repository"
    if modified_root.exists():
        shutil.rmtree(modified_root)
    shutil.copytree(repository, modified_root)
    fixes: list[dict] = []
    grouped: dict[str, list[Finding]] = {}
    for finding in findings:
        grouped.setdefault(finding.file, []).append(finding)

    for relative_path, file_findings in grouped.items():
        target = modified_root.joinpath(*Path(relative_path).parts)
        if not target.is_file() or target.suffix.lower() not in {".py", ".java"}:
            fixes.extend(_manual_records(file_findings))
            continue
        try:
            source = target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            fixes.extend(_manual_records(file_findings))
            continue
        changed_source, file_fixes = _apply_file_fixes(source, relative_path, file_findings)
        if changed_source != source:
            target.write_text(changed_source, encoding="utf-8")
        fixes.extend(file_fixes)

    patches_file = repository.parent / "reports" / "proposed-patches.json"
    patches_file.parent.mkdir(parents=True, exist_ok=True)
    import json
    patches_file.write_text(json.dumps({"fixes": fixes}, indent=2), encoding="utf-8")
    applied = sum(fix["status"] == "applied" for fix in fixes)
    return {
        "applied": applied,
        "manual": sum(fix["status"] == "manual" for fix in fixes),
        "unchanged": sum(fix["status"] == "skipped" for fix in fixes),
        "fixes": fixes,
        "modified_repository": str(modified_root),
        "patches_file": "reports/proposed-patches.json",
    }


def _apply_file_fixes(source: str, relative_path: str, findings: list[Finding]) -> tuple[str, list[dict]]:
    lines = source.splitlines(keepends=True)
    fixes: list[dict] = []
    by_line: dict[int, list[Finding]] = {}
    for finding in findings:
        by_line.setdefault(finding.line, []).append(finding)

    suffix = Path(relative_path).suffix.lower()
    for line_number in sorted(by_line, reverse=True):
        line_index = line_number - 1
        if line_index < 0 or line_index >= len(lines):
            fixes.extend(_skipped_records(by_line[line_number]))
            continue
        original_line = lines[line_index]
        replacement = original_line
        newline = "\r\n" if original_line.endswith("\r\n") else "\n" if original_line.endswith("\n") else ""
        indent = original_line[:len(original_line) - len(original_line.lstrip())]

        for finding in by_line[line_number]:
            if suffix == ".py" and finding.title == "Empty exception handler":
                next_index = line_index + 1
                if next_index < len(lines) and re.fullmatch(r"\s*pass\s*(?:\r?\n)?", lines[next_index]):
                    pass_line = lines[next_index]
                    pass_indent = pass_line[:len(pass_line) - len(pass_line.lstrip())]
                    pass_newline = "\r\n" if pass_line.endswith("\r\n") else "\n" if pass_line.endswith("\n") else ""
                    lines[next_index] = f"{pass_indent}raise{pass_newline}"
                    replacement = original_line
                    fixes.append(_fix_record(finding, status="applied"))
                    continue
            if suffix == ".py":
                replacement = _apply_python_fix(replacement, finding, indent, newline)
            elif suffix == ".java":
                replacement = _apply_java_fix(replacement, finding)

            if replacement != original_line:
                fixes.append(_fix_record(finding, status="applied"))
            elif finding.title in {"Potential SQL injection"}:
                fixes.append(_fix_record(finding, status="manual"))
            else:
                fixes.append(_fix_record(finding, status="skipped"))
        if replacement != original_line:
            lines[line_index] = replacement

    changed = "".join(lines)
    if suffix == ".py":
        changed = _ensure_import(changed, "ast", findings, "Unsafe dynamic evaluation")
        changed = _ensure_import(changed, "os", findings, "Possible hardcoded credential")
    elif suffix == ".java":
        changed = _ensure_java_env_import(changed, findings)
    return changed, fixes


def _apply_python_fix(line: str, finding: Finding, indent: str, newline: str) -> str:
    stripped = line.strip()
    if finding.title == "Potential division by zero":
        try:
            tree = ast.parse(stripped)
            node = next(
                (item for item in ast.walk(tree) if isinstance(item, ast.BinOp)),
                None,
            )
            if node is not None and isinstance(node.right, ast.Constant) and node.right.value == 0:
                return f"{indent}raise ValueError(\"Division by zero\")" + newline
            if node is not None:
                right = ast.unparse(node.right)
                guarded = (
                    f"{indent}if {right} == 0:{newline}"
                    f"{indent}    raise ValueError(\"Division by zero\"){newline}"
                )
                return guarded + line
        except SyntaxError:
            if re_replace_zero(line):
                return re_replace_zero(line)
        return line
    if finding.title == "Empty exception handler":
        if re.search(r"\bpass\b", line):
            return line.replace("pass", "raise", 1)
        return line
    if finding.title == "Unsafe dynamic evaluation":
        return line.replace("eval(", "ast.literal_eval(", 1) if "eval(" in line else line
    if finding.title == "Shell-enabled subprocess":
        return re.sub(r"shell\s*=\s*True", "shell=False", line)
    if finding.title == "Possible hardcoded credential":
        env_name = _credential_env_name(stripped)
        assignment = re.match(r"\s*([A-Za-z_]\w*)\s*=", stripped)
        if assignment:
            name = assignment.group(1)
            return f"{indent}{name} = os.getenv(\"{env_name}\", \"\")" + newline
    return line


def _apply_java_fix(line: str, finding: Finding) -> str:
    if finding.title == "Dynamic evaluation":
        indent = line[:len(line) - len(line.lstrip())]
        return f"{indent}// CodeGuard: eval removed; use a safe parser instead.\n"
    if finding.title == "Possible hardcoded credential":
        match = re.match(r"\s*(.+?\b)([A-Za-z_]\w*)\s*=\s*\"([^\"]+)\"\s*;?", line.strip())
        if match:
            prefix, name, _ = match.groups()
            indent = line[:len(line) - len(line.lstrip())]
            return f"{indent}{prefix}{name} = System.getenv(\"{_credential_env_name(name)}\");\n"
    return line


def _ensure_import(source: str, module: str, findings: list[Finding], relevant_title: str) -> str:
    relevant = any(finding.title == relevant_title for finding in findings)
    if not relevant:
        return source
    lines = source.splitlines(keepends=True)
    if any(re.match(rf"^import\s+{re.escape(module)}(?:\s|$)", line) for line in lines):
        return source
    return f"import {module}\n" + source


def _ensure_java_env_import(source: str, findings: list[Finding]) -> str:
    relevant = any(finding.title == "Possible hardcoded credential" for finding in findings)
    if not relevant:
        return source
    return source


def re_replace_zero(line: str) -> str:
    updated = re.sub(r"([/%])\s*0\b", r"\1 1", line)
    return updated if updated != line else ""


def _credential_env_name(line: str) -> str:
    match = re.search(r"\b([A-Za-z_][A-Za-z0-9_-]*(password|passwd|secret|api[_-]?key|token)[A-Za-z0-9_-]*)\b", line, re.I)
    if match:
        return re.sub(r"[^A-Za-z0-9]+", "_", match.group(1)).upper()
    return "CODEGUARD_SECRET"


def _fix_record(finding: Finding, status: str) -> dict:
    return {
        "finding_id": finding.id,
        "file": finding.file,
        "line": finding.line,
        "issue": finding.title,
        "original": finding.original,
        "suggested": finding.suggestion,
        "status": status,
        "review_required": status != "applied",
    }


def _manual_records(findings: list[Finding]) -> list[dict]:
    return [_fix_record(finding, "manual") for finding in findings]


def _skipped_records(findings: list[Finding]) -> list[dict]:
    return [_fix_record(finding, "skipped") for finding in findings]
