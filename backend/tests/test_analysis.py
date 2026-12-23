import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agents.bug_detection import analyze_python as find_bugs
from app.agents.llm_review import apply_llm_reviews, review_findings
from app.agents.security_analysis import analyze_python as find_security
from app.services.code_parser import parse_source
from app.agents.code_fixing import apply_fixes
from app.agents.test_generation import generate_tests, write_generated_tests
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def authenticated_client(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEGUARD_DATA_DIR", str(tmp_path))
    username = f"user-{tmp_path.name}"
    response = client.post("/api/auth/register", json={
        "username": username,
        "password": "Test-password-123",
    })
    assert response.status_code == 200
    client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
    yield
    client.headers.pop("Authorization", None)


def archive(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        for name, text in files.items():
            zipped.writestr(name, text)
    return buffer.getvalue()


def test_zip_analysis_reports_findings_and_saves_downloadable_report(tmp_path, monkeypatch):
    import app.services.analysis_service as service
    monkeypatch.setattr(service, "DATA_DIR", tmp_path)
    monkeypatch.delenv("CODEGUARD_DOCKER_IMAGE", raising=False)
    response = client.post("/api/analyze/upload", files={
        "file": ("demo.zip", archive({"demo.py": 'password = "local-demo"\ndef divide(a, b):\n    return a / b\nx = eval("1 + 1")\n'}), "application/zip")
    })
    assert response.status_code == 200
    report = response.json()
    assert report["source"] == "zip"
    assert report["summary"]["bugs"] == 1
    assert report["summary"]["security"] == 2
    assert report["summary"]["generated_tests"] == 1
    assert report["generated_tests"][0]["function"] == "divide"
    verification = report["verification"]
    assert verification["status"] in {"passed", "unavailable"}
    if verification["status"] == "passed":
        assert verification["tests_passed"] == 1
        assert verification["tests_failed"] == 0
        assert verification["tests_errors"] == 0
        assert verification["exit_code"] == 0
    else:
        assert verification["available"] is False
        assert verification["tests_passed"] is None
    assert report["generated_tests_file"] == "generated-tests/test_codeguard_generated.py"
    generated = tmp_path / "analyses" / report["id"] / "reports" / report["generated_tests_file"]
    assert generated.is_file()
    generated_source = generated.read_text(encoding="utf-8")
    compile(generated_source, str(generated), "exec")
    assert "test_divide_behavior" in generated_source
    assert "assert function(6, 6) == 1.0" in generated_source
    test_download = client.get(f"/api/analyses/{report['id']}/generated-tests")
    assert test_download.status_code == 200
    assert "test_divide_behavior" in test_download.text
    environment = os.environ.copy()
    environment["CODEGUARD_REPOSITORY"] = str(generated.parents[2] / "repository")
    generated_run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(generated)],
        capture_output=True, text=True, timeout=20, env=environment, check=False,
    )
    assert generated_run.returncode == 0, generated_run.stdout + generated_run.stderr
    assert client.get(f"/api/analyses/{report['id']}/status").json()["status"] == "completed"
    assert any(item["id"] == report["id"] for item in client.get("/api/analyses").json())
    history_items = client.get("/api/analyses/history").json()
    history_item = next(item for item in history_items if item["id"] == report["id"])
    assert history_item["findings_count"] == 3
    assert "files" not in history_item["repository"]
    assert "findings" not in history_item
    downloaded = client.get(f"/api/analyses/{report['id']}/report/json")
    assert downloaded.status_code == 200
    assert json.loads(downloaded.text)["id"] == report["id"]
    html_report = client.get(f"/api/analyses/{report['id']}/report/html")
    assert html_report.status_code == 200
    assert "CodeGuard AI report" in html_report.text


def test_agents_detect_empty_handlers_sql_and_shell_risks():
    source = (
        "try:\n    run()\nexcept Exception:\n    pass\n"
        "subprocess.run(user_command, shell=True)\n"
        "cursor.execute(f'SELECT * FROM users WHERE name = {name}')\n"
    )
    assert len(find_bugs("demo.py", source)) == 1
    security = find_security("demo.py", source)
    assert {finding.title for finding in security} == {
        "Shell-enabled subprocess", "Potential SQL injection",
    }


def test_llm_review_is_optional_and_llm_output_can_refine_findings(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    finding = find_security("demo.py", 'password = "demo-secret"\n')[0]
    result = review_findings([finding], {"demo.py": 'password = "demo-secret"\n'})
    assert result["enabled"] is False
    assert result["model"] == "gpt-4o-mini"

    apply_llm_reviews([finding], {
        "reviews": [{
            "finding_id": finding.id,
            "is_likely_valid": True,
            "refined_message": "A demo credential is assigned directly in source.",
            "suggested_fix": "Move it to environment configuration.",
            "confidence": "high",
        }]
    })
    assert "demo credential" in finding.message
    assert finding.suggestion == "Move it to environment configuration."


def test_zip_traversal_rejected():
    malicious = archive({"../outside.py": "print('no')"})
    response = client.post("/api/analyze/upload", files={"file": ("bad.zip", malicious, "application/zip")})
    assert response.status_code == 400


def test_zip_windows_drive_path_rejected():
    malicious = archive({"C:/outside.py": "print('no')"})
    response = client.post("/api/analyze/upload", files={"file": ("bad.zip", malicious, "application/zip")})
    assert response.status_code == 400


def test_github_url_validation():
    response = client.post("/api/analyze/github", json={"url": "http://github.com/owner/repo"})
    assert response.status_code == 400
    assert "HTTPS" in response.json()["detail"]
    for url in (
        "https://github.com:8443/owner/repo",
        "https://github.com/owner/repo//",
        "https://github.com/owner/repo/tree/main",
        "https://[invalid/owner/repo",
    ):
        assert client.post("/api/analyze/github", json={"url": url}).status_code == 400


def test_github_metadata_returns_actual_public_repository_fields(monkeypatch):
    import app.services.analysis_service as service

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {
                "name": "repository",
                "owner": {"login": "owner"},
                "private": False,
                "language": "Python",
                "description": "A public project",
                "default_branch": "main",
                "html_url": "https://github.com/owner/repository",
            }

    requests = []
    def get(url, **kwargs):
        requests.append((url, kwargs))
        return Response()

    monkeypatch.setattr(service.httpx, "get", get)
    response = client.get("/api/github/metadata", params={"url": "https://github.com/owner/repository.git"})

    assert response.status_code == 200
    assert response.json() == {
        "name": "repository",
        "owner": "owner",
        "visibility": "Public",
        "primary_language": "Python",
        "description": "A public project",
        "default_branch": "main",
        "url": "https://github.com/owner/repository",
    }
    assert requests[0][0] == "https://api.github.com/repos/owner/repository"


def test_github_metadata_connection_error_is_not_hidden(monkeypatch):
    import app.services.analysis_service as service

    def fail_request(*args, **kwargs):
        raise httpx.ConnectError("offline", request=httpx.Request("GET", args[0]))

    monkeypatch.setattr(service.httpx, "get", fail_request)
    response = client.get("/api/github/metadata", params={"url": "https://github.com/owner/repository"})

    assert response.status_code == 502
    assert "Could not connect to GitHub" in response.json()["detail"]


def test_upload_rejects_non_zip():
    response = client.post("/api/analyze/upload", files={"file": ("source.py", b"print('x')", "text/plain")})
    assert response.status_code == 415


def test_vite_fallback_port_is_allowed_by_cors():
    response = client.options(
        "/api/analyze/upload",
        headers={
            "Origin": "http://127.0.0.1:5174",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5174"


def test_application_config_exposes_the_active_upload_limit():
    response = client.get("/api/config")

    assert response.status_code == 200
    assert response.json()["max_upload_mb"] > 0


def test_report_download_rejects_non_uuid_analysis_id():
    response = client.get("/api/analyses/not-an-id/report/json")
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("filename", "source", "expected_name", "expected_kind"),
    [
        ("app.js", "export function greet(name) { return name; }", "greet", "function"),
        ("app.ts", "export class Greeter {}", "Greeter", "class"),
        ("main.go", "func calculate(value int) int { return value }", "calculate", "function"),
        ("main.rs", "pub fn calculate(value: i32) -> i32 { value }", "calculate", "function"),
        ("main.cpp", "int calculate(int value) { return value; }", "calculate", "function"),
        ("Service.cs", "public class Service { public int Calculate(int value) { return value; } }", "Service", "type"),
        ("app.rb", "class Calculator\n def divide(a,b)\n end\nend", "Calculator", "type"),
        ("app.php", "<?php class Calculator { public function divide($a, $b) {} }", "Calculator", "type"),
        ("app.swift", "struct Calculator { func divide(_ a: Int, _ b: Int) -> Int { a } }", "Calculator", "type"),
        ("App.kt", "class Calculator { fun divide(a: Int, b: Int): Int = a / b }", "Calculator", "type"),
    ],
)
def test_unified_parser_extracts_supported_language_symbols(
    filename, source, expected_name, expected_kind
):
    symbols = parse_source(filename, source)
    assert any(
        symbol["name"] == expected_name and symbol["kind"] == expected_kind
        for symbol in symbols
    )


def test_test_agent_generates_behavioral_and_declaration_tests(tmp_path):
    tests = generate_tests({
        "calculator.py": (
            "def add(a, b):\n"
            "    return a + b\n"
            "\n"
            "def greet(name):\n"
            "    print(name)\n"
        )
    })
    behavior = next(test for test in tests if test["function"] == "add")
    declaration = next(test for test in tests if test["function"] == "greet")

    assert behavior["test_type"] == "behavior"
    assert behavior["arguments"] == [6, 6]
    assert behavior["expected"] == 12
    assert "assert function(6, 6) == 12" in behavior["suggested_test"]
    assert declaration["test_type"] == "declaration"

    destination = tmp_path / "generated"
    relative = write_generated_tests(tests, destination)
    assert relative == "generated-tests/test_codeguard_generated.py"
    generated = destination / "test_codeguard_generated.py"
    compile(generated.read_text(encoding="utf-8"), str(generated), "exec")


def test_code_fix_agent_applies_safe_python_patches(tmp_path):
    repository = tmp_path / "repository"
    repository.mkdir()
    source = (
        "import subprocess\n"
        "password = \"demo-secret\"\n"
        "subprocess.run([\"pwd\"], shell=True)\n"
        "x = eval(\"1 + 1\")\n"
        "try:\n"
        "    work()\n"
        "except Exception:\n"
        "    pass\n"
    )
    (repository / "demo.py").write_text(source, encoding="utf-8")
    findings = []
    findings.extend(find_security("demo.py", source))
    findings.extend(find_bugs("demo.py", source))

    result = apply_fixes(repository, findings)
    modified = Path(result["modified_repository"]) / "demo.py"
    fixed = modified.read_text(encoding="utf-8")

    assert source.startswith("import subprocess")
    assert "shell=False" in fixed
    assert "ast.literal_eval" in fixed
    assert "os.getenv" in fixed
    assert "raise" in fixed
    assert result["applied"] >= 4
    compile(fixed, str(modified), "exec")


def test_authentication_is_required():
    client.headers.pop("Authorization", None)
    response = client.post("/api/analyze/upload", files={
        "file": ("demo.zip", archive({"demo.py": "print('demo')"}), "application/zip")
    })
    assert response.status_code == 401


def test_reports_are_private_to_their_owner():
    upload = client.post("/api/analyze/upload", files={
        "file": ("private.zip", archive({"demo.py": "print('demo')"}), "application/zip")
    })
    assert upload.status_code == 200
    report_id = upload.json()["id"]

    registration = client.post("/api/auth/register", json={
        "username": "other-user",
        "password": "Another-password-123",
    })
    assert registration.status_code == 200
    client.headers["Authorization"] = f"Bearer {registration.json()['access_token']}"

    assert client.get(f"/api/analyses/{report_id}").status_code == 404
    assert client.get(f"/api/analyses/{report_id}/report/json").status_code == 404
    assert client.get("/api/analyses/history").json() == []


def test_refresh_rotation_logout_and_password_change():
    registration = client.post("/api/auth/register", json={
        "username": "session-user",
        "password": "Session-password-123",
    })
    assert registration.status_code == 200
    tokens = registration.json()
    client.headers["Authorization"] = f"Bearer {tokens['access_token']}"

    refreshed = client.post("/api/auth/refresh", json={
        "refresh_token": tokens["refresh_token"],
    })
    assert refreshed.status_code == 200
    rotated = refreshed.json()
    assert rotated["refresh_token"] != tokens["refresh_token"]

    reused = client.post("/api/auth/refresh", json={
        "refresh_token": tokens["refresh_token"],
    })
    assert reused.status_code == 401

    logout = client.post("/api/auth/logout", json={
        "refresh_token": rotated["refresh_token"],
    })
    assert logout.status_code == 200

    changed = client.post("/api/auth/change-password", json={
        "current_password": "Session-password-123",
        "new_password": "Updated-password-456",
    })
    assert changed.status_code == 200


def test_password_complexity_and_account_lockout():
    weak = client.post("/api/auth/register", json={
        "username": "weak-user",
        "password": "password123",
    })
    assert weak.status_code == 400

    username = "locked-user"
    registration = client.post("/api/auth/register", json={
        "username": username,
        "password": "Locked-password-123",
    })
    assert registration.status_code == 200
    client.headers.pop("Authorization", None)
    for _ in range(5):
        response = client.post("/api/auth/login", json={
            "username": username,
            "password": "Wrong-password-123",
        })
        assert response.status_code == 401
    locked = client.post("/api/auth/login", json={
        "username": username,
        "password": "Locked-password-123",
    })
    assert locked.status_code == 429


def test_password_reset_and_access_token_revocation():
    registration = client.post("/api/auth/register", json={
        "username": "reset-user",
        "password": "Reset-password-123",
    })
    assert registration.status_code == 200
    old_token = registration.json()["access_token"]
    client.headers["Authorization"] = f"Bearer {old_token}"

    requested = client.post("/api/auth/password-reset/request", json={
        "username": "reset-user",
    })
    assert requested.status_code == 200
    reset_token = requested.json().get("reset_token")
    assert reset_token

    confirmed = client.post("/api/auth/password-reset/confirm", json={
        "token": reset_token,
        "new_password": "Changed-password-456",
    })
    assert confirmed.status_code == 200
    assert client.get("/api/auth/me").status_code == 401
