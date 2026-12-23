import html
import json
from pathlib import Path


def save_reports(report: dict, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (destination / "report.md").write_text(_markdown(report), encoding="utf-8")
    (destination / "report.html").write_text(_html(report), encoding="utf-8")


def _markdown(report: dict) -> str:
    verification = report["verification"]
    code_fixes = report.get("code_fixes", {})
    llm_review = report.get("llm_review", {})
    lines = [
        f"# CodeGuard AI report: {report['repository']['name']}", "",
        f"- **Source:** {report.get('source', 'Not recorded')}",
        f"- **Analyzed at:** {report.get('created_at', 'Not available')}",
        f"- **Languages:** {', '.join(report['repository']['languages']) or 'None'}",
        f"- **Files analyzed:** {report['repository']['files_analyzed']}",
        f"- **Bugs:** {report['summary']['bugs']} | **Security findings:** {report['summary']['security']}",
        f"- **LLM review:** {llm_review.get('status', 'unavailable')} "
        f"(model: {llm_review.get('model', 'not configured')})",
        f"- **Code fixes:** {code_fixes.get('applied', 0)} applied | "
        f"{code_fixes.get('manual', 0)} require manual review",
        f"- **Verification:** {verification['status']} "
        f"(tests passed: {verification.get('tests_passed')}; "
        f"tests failed: {verification.get('tests_failed')}; "
        f"errors: {verification.get('tests_errors')}; "
        f"skipped: {verification.get('tests_skipped')}; "
        f"expected failures: {verification.get('tests_xfailed')}; "
        f"unexpected passes: {verification.get('tests_xpassed')}; "
        f"deselected: {verification.get('tests_deselected')}; "
        f"duration: {verification.get('duration_seconds')} seconds; "
        f"timeout: {verification.get('timeout_seconds')} seconds; "
        f"exit code: {verification.get('exit_code')})", "",
        "## Findings", "",
    ]
    for finding in report["findings"]:
        lines.extend([
            f"### {finding['title']} — {finding['severity']}",
            f"- `{finding['file']}:{finding['line']}` — {finding['message']}",
            f"- Original: `{finding['original']}`",
            f"- Suggested fix: {finding['suggestion']}", "",
        ])
    lines.extend(["## Generated test ideas", ""])
    lines.extend(f"- `{test['file']}::{test['function']}` — {test['description']}"
                 for test in report["generated_tests"])
    lines.extend(["", "## Verification output", "", "```text",
                  verification.get("stdout", ""),
                  verification.get("stderr", ""), "```", ""])
    comparison = verification.get("comparison")
    if comparison is not None:
        lines.extend([
            "", "## Original vs modified test results", "",
            f"- **Original:** {verification['original']['status']} "
            f"(exit {verification['original'].get('exit_code')})",
            f"- **Modified:** {verification['modified']['status']} "
            f"(exit {verification['modified'].get('exit_code')})",
            f"- **Passed delta:** {comparison['tests_passed_delta']}",
            f"- **Failed delta:** {comparison['tests_failed_delta']}",
            f"- **Error delta:** {comparison['tests_errors_delta']}", "",
        ])
    else:
        lines.extend(["", "No modified repository copy was supplied for comparison.", ""])
    return "\n".join(lines)


def _html(report: dict) -> str:
    findings = "".join(
        "<article><h3>{}</h3><p><code>{}:{}</code> · {}</p><p>{}</p>"
        "<pre>{}</pre><p><strong>Suggested fix:</strong> {}</p></article>".format(
            html.escape(item["title"]), html.escape(item["file"]), item["line"],
            html.escape(item["severity"]), html.escape(item["message"]),
            html.escape(item["original"]), html.escape(item["suggestion"]),
        )
        for item in report["findings"]
    ) or "<p>No findings.</p>"
    tests = "".join(
        f"<li><code>{html.escape(test['file'])}::{html.escape(test['function'])}</code> — "
        f"{html.escape(test['description'])}</li>" for test in report["generated_tests"]
    ) or "<li>No Python functions were detected.</li>"
    languages = ", ".join(html.escape(item) for item in report["repository"]["languages"]) or "None"
    verification = report["verification"]
    llm_review = report.get("llm_review", {})
    code_fixes = report.get("code_fixes", {})
    return (
        "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>CodeGuard AI report — {html.escape(report['repository']['name'])}</title>"
        "<style>body{font:16px system-ui;max-width:900px;margin:3rem auto;padding:0 1rem;color:#202631}"
        "article{border:1px solid #dce1e8;border-radius:8px;padding:1rem;margin:1rem 0}"
        "pre{white-space:pre-wrap;background:#f3f4f6;padding:1rem}code{overflow-wrap:anywhere}</style>"
        f"<h1>CodeGuard AI report: {html.escape(report['repository']['name'])}</h1>"
        f"<p>Source: {html.escape(str(report.get('source', 'Not recorded')))} · "
        f"Analyzed at: {html.escape(str(report.get('created_at', 'Not available')))} · "
        f"{html.escape(str(report['repository']['files_analyzed']))} files · {languages}</p>"
        f"<p><strong>Bugs:</strong> {report['summary']['bugs']} · "
        f"<strong>Security findings:</strong> {report['summary']['security']} · "
        f"<strong>Verification:</strong> {html.escape(verification['status'])} · "
        f"<strong>LLM review:</strong> {html.escape(str(llm_review.get('status', 'unavailable')))} "
        f"(model: {html.escape(str(llm_review.get('model', 'not configured')))}) · "
        f"<strong>Code fixes:</strong> {code_fixes.get('applied', 0)} applied / "
        f"{code_fixes.get('manual', 0)} manual · "
        f"<strong>Tests total/passed/failed/errors/skipped/xfail/xpass/deselected:</strong> {verification.get('tests_total')} / "
        f"{verification.get('tests_passed')} / {verification.get('tests_failed')} / "
        f"{verification.get('tests_errors')} / {verification.get('tests_skipped')} / "
        f"{verification.get('tests_xfailed')} / {verification.get('tests_xpassed')} / "
        f"{verification.get('tests_deselected')} · "
        f"<strong>Duration/timeout:</strong> {verification.get('duration_seconds')} / "
        f"{verification.get('timeout_seconds')} seconds · "
        f"<strong>Exit code:</strong> {verification.get('exit_code')}</p>"
        f"<h2>Findings and suggested fixes</h2>{findings}"
        f"<h2>Generated test ideas</h2><ul>{tests}</ul>"
        f"<h2>Test comparison</h2>{_html_comparison(verification)}"
        f"<h2>Verification output</h2><pre>{html.escape(verification.get('stdout', '') + chr(10) + verification.get('stderr', ''))}</pre>"
        "</html>"
    )


def _html_comparison(verification: dict) -> str:
    comparison = verification.get("comparison")
    if comparison is None:
        return "<p>No modified repository copy was supplied for comparison.</p>"
    return (
        f"<p>Original: {html.escape(verification['original']['status'])} "
        f"(exit {verification['original'].get('exit_code')}); "
        f"modified: {html.escape(verification['modified']['status'])} "
        f"(exit {verification['modified'].get('exit_code')}).</p>"
        f"<p>Passed delta: {comparison['tests_passed_delta']} · "
        f"failed delta: {comparison['tests_failed_delta']} · "
        f"errors delta: {comparison['tests_errors_delta']}</p>"
    )
