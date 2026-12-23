import json
import os
import re
import shutil
import sqlite3
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv

from app.agents.bug_detection import analyze_python as find_bugs
from app.agents.code_fixing import apply_fixes, propose_fixes
from app.agents.llm_review import apply_llm_reviews, review_findings
from app.agents.security_analysis import analyze_java, analyze_python as find_security
from app.agents.test_generation import generate_tests, write_generated_tests
from app.services.repository_processor import RepositoryError, extract_zip, inspect_repository
from app.services.report_generator import save_reports
from app.services.verification_engine import verify_repository

BASE_DIR = Path(__file__).resolve().parents[3]
load_dotenv(Path(__file__).resolve().parents[2] / ".env")
DATA_DIR = Path(os.getenv("CODEGUARD_DATA_DIR", str(BASE_DIR / "data"))).resolve()
MAX_UPLOAD_MB = int(os.getenv("CODEGUARD_MAX_UPLOAD_MB", "50"))
MAX_FILES = int(os.getenv("CODEGUARD_MAX_FILES", "5000"))
TIMEOUT = int(os.getenv("CODEGUARD_ANALYSIS_TIMEOUT", "20"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


class GitHubMetadataError(RuntimeError):
    pass


class GitHubMetadataNotFound(GitHubMetadataError):
    pass


def analyze_zip(contents: bytes, filename: str, user_id: str) -> dict:
    if not filename.lower().endswith(".zip"):
        raise RepositoryError("Only .zip repository uploads are supported.")
    if len(contents) > MAX_UPLOAD_MB * 1024 * 1024:
        raise RepositoryError(f"Upload exceeds the {MAX_UPLOAD_MB} MB limit.")
    analysis_id = str(uuid.uuid4())
    base = DATA_DIR / "analyses" / analysis_id
    source = base / "repository"
    base.mkdir(parents=True)
    archive = base / "upload.zip"
    archive.write_bytes(contents)
    try:
        extract_zip(archive, source, MAX_FILES)
    except (OSError, ValueError) as error:
        shutil.rmtree(base, ignore_errors=True)
        raise RepositoryError(str(error)) from error
    finally:
        archive.unlink(missing_ok=True)
    return _analyze(analysis_id, source, filename[:-4], user_id, source_type="zip")


def github_repository_parts(url: str) -> tuple[str, str]:
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise RepositoryError("The GitHub repository URL is invalid.") from error
    if parsed.scheme != "https" or hostname not in {"github.com", "www.github.com"}:
        raise RepositoryError("Use an HTTPS URL for an accessible public github.com repository.")
    if port not in {None, 443}:
        raise RepositoryError("Use the standard HTTPS port for the GitHub repository URL.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise RepositoryError("The repository URL must not contain credentials, a query, or a fragment.")
    if not re.fullmatch(r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?", parsed.path):
        raise RepositoryError("Enter a GitHub repository URL in the form https://github.com/owner/repository.")
    owner, name = parsed.path.strip("/").split("/")
    name = name.removesuffix(".git")
    if not name:
        raise RepositoryError("Enter a GitHub repository URL in the form https://github.com/owner/repository.")
    return owner, name


def fetch_github_repository_metadata(url: str) -> dict:
    owner, name = github_repository_parts(url)
    response = httpx.get(
        f"https://api.github.com/repos/{owner}/{name}",
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "CodeGuard-AI",
        },
        timeout=10,
    )
    if response.status_code == 404:
        raise GitHubMetadataNotFound("Repository was not found or is not public.")
    if response.status_code in {403, 429}:
        raise GitHubMetadataError("GitHub metadata is temporarily unavailable due to API rate limits.")
    if response.status_code != 200:
        raise GitHubMetadataError(f"GitHub metadata request failed with status {response.status_code}.")
    try:
        payload = response.json()
    except ValueError as error:
        raise GitHubMetadataError("GitHub returned an invalid repository response.") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("owner"), dict):
        raise GitHubMetadataError("GitHub returned incomplete repository metadata.")
    metadata_owner = payload["owner"].get("login")
    metadata_name = payload.get("name")
    if (not isinstance(metadata_owner, str) or not metadata_owner
            or not isinstance(metadata_name, str) or not metadata_name):
        raise GitHubMetadataError("GitHub returned incomplete repository metadata.")
    description = payload.get("description")
    language = payload.get("language")
    default_branch = payload.get("default_branch")
    repository_url = payload.get("html_url")
    if any(value is not None and not isinstance(value, str)
           for value in (description, language, default_branch, repository_url)):
        raise GitHubMetadataError("GitHub returned invalid repository metadata.")
    if repository_url is not None:
        parsed_repository_url = urlparse(repository_url)
        if (parsed_repository_url.scheme != "https"
                or parsed_repository_url.hostname not in {"github.com", "www.github.com"}):
            raise GitHubMetadataError("GitHub returned an invalid repository link.")
    visibility = payload.get("private")
    visibility_label = None
    if isinstance(visibility, bool):
        visibility_label = "Private" if visibility else "Public"
    return {
        "name": metadata_name,
        "owner": metadata_owner,
        "visibility": visibility_label,
        "primary_language": language,
        "description": description,
        "default_branch": default_branch,
        "url": repository_url,
    }


def analyze_github(url: str, user_id: str) -> dict:
    owner, name = github_repository_parts(url)
    clone_url = f"https://github.com/{owner}/{name}.git"
    analysis_id = str(uuid.uuid4())
    source = DATA_DIR / "analyses" / analysis_id / "repository"
    source.parent.mkdir(parents=True)
    try:
        cloned = subprocess.run(
            ["git", "clone", "--depth", "1", "--", clone_url, str(source)],
            capture_output=True, text=True, timeout=120, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        shutil.rmtree(source.parent, ignore_errors=True)
        raise RepositoryError(f"Could not clone repository: {error}") from error
    if cloned.returncode != 0:
        shutil.rmtree(source.parent, ignore_errors=True)
        raise RepositoryError("GitHub clone failed. Check that the public repository exists and is accessible.")
    return _analyze(analysis_id, source, name, user_id, source_type="github", owner=owner)


def _analyze(
    analysis_id: str,
    source: Path,
    name: str,
    user_id: str,
    source_type: str,
    owner: str | None = None,
) -> dict:
    try:
        repository = inspect_repository(source, MAX_FILES)
        findings = []
        for path, text in repository["python_sources"].items():
            findings.extend(find_bugs(path, text))
            findings.extend(find_security(path, text))
        for path, text in repository["java_sources"].items():
            findings.extend(analyze_java(path, text))
        llm_review = review_findings(
            findings,
            repository["source_files"],
        )
        apply_llm_reviews(findings, llm_review)
        tests = generate_tests(repository["python_sources"])
        generated_test_file = write_generated_tests(tests, source.parent / "reports" / "generated-tests")
        code_fixes = apply_fixes(source, findings)
        modified_root = Path(code_fixes["modified_repository"])
        verification = verify_repository(
            source,
            TIMEOUT,
            source.parent / "reports" / "generated-tests" if generated_test_file else None,
            modified_root,
        )
        report = {
            "id": analysis_id,
            "status": "completed",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": source_type,
            "repository": {
                "name": name, "languages": list(repository["languages"].keys()),
                "language_file_counts": repository["languages"],
                "files_analyzed": len(repository["files"]), "files": repository["files"],
                "symbols": repository["symbols"],
            },
            "summary": {
                "bugs": sum(item.category == "bug" for item in findings),
                "security": sum(item.category == "security" for item in findings),
                "generated_tests": len(tests),
            },
            "findings": [item.model_dump() for item in findings],
            "suggested_fixes": propose_fixes(findings),
            "code_fixes": code_fixes,
            "llm_review": llm_review,
            "generated_tests": tests,
            "generated_tests_file": generated_test_file,
            "verification": verification,
        }
        if owner is not None:
            report["repository"]["owner"] = owner
        reports = source.parent / "reports"
        save_reports(report, reports)
        _save_history(report, user_id)
        return report
    except Exception:
        shutil.rmtree(source.parent, ignore_errors=True)
        raise


def get_analysis(analysis_id: str, user_id: str) -> dict | None:
    row = _connect().execute(
        "SELECT report FROM analyses WHERE id = ? AND owner_id = ?",
        (analysis_id, user_id),
    ).fetchone()
    return json.loads(row[0]) if row else None


def report_path(analysis_id: str, extension: str, user_id: str) -> Path | None:
    if extension not in {"json", "md", "html"}:
        return None
    try:
        analysis_id = str(uuid.UUID(analysis_id))
    except ValueError:
        return None
    if get_analysis(analysis_id, user_id) is None:
        return None
    path = DATA_DIR / "analyses" / analysis_id / "reports" / f"report.{extension}"
    return path if path.is_file() else None


def generated_tests_path(analysis_id: str, user_id: str) -> Path | None:
    try:
        analysis_id = str(uuid.UUID(analysis_id))
    except ValueError:
        return None
    if get_analysis(analysis_id, user_id) is None:
        return None
    path = DATA_DIR / "analyses" / analysis_id / "reports" / "generated-tests" / "test_codeguard_generated.py"
    return path if path.is_file() else None


def proposed_patches_path(analysis_id: str, user_id: str) -> Path | None:
    try:
        analysis_id = str(uuid.UUID(analysis_id))
    except ValueError:
        return None
    if get_analysis(analysis_id, user_id) is None:
        return None
    path = DATA_DIR / "analyses" / analysis_id / "reports" / "proposed-patches.json"
    return path if path.is_file() else None


def list_analyses(user_id: str) -> list[dict]:
    return [json.loads(row[0]) for row in _connect().execute(
        "SELECT report FROM analyses WHERE owner_id = ? ORDER BY created_at DESC LIMIT 30",
        (user_id,),
    )]


def list_analysis_summaries(user_id: str) -> list[dict]:
    summaries = []
    for report in list_analyses(user_id):
        repository = report.get("repository", {})
        summaries.append({
            "id": report["id"],
            "status": report.get("status"),
            "created_at": report.get("created_at"),
            "source": report.get("source"),
            "repository": {
                "name": repository.get("name", "Unknown repository"),
                "owner": repository.get("owner"),
                "languages": repository.get("languages", []),
                "files_analyzed": repository.get("files_analyzed"),
            },
            "summary": report.get("summary", {}),
            "findings_count": len(report.get("findings", [])),
            "verification": {"status": report.get("verification", {}).get("status")},
        })
    return summaries


def _connect() -> sqlite3.Connection:
    database = sqlite3.connect(DATA_DIR / "history.sqlite3")
    database.execute(
        "CREATE TABLE IF NOT EXISTS analyses ("
        "id TEXT PRIMARY KEY, created_at TEXT NOT NULL, report TEXT NOT NULL, owner_id TEXT)"
    )
    columns = {row[1] for row in database.execute("PRAGMA table_info(analyses)").fetchall()}
    if "owner_id" not in columns:
        database.execute("ALTER TABLE analyses ADD COLUMN owner_id TEXT")
    return database


def _save_history(report: dict, user_id: str) -> None:
    with _connect() as database:
        database.execute(
            "INSERT INTO analyses(id, created_at, report, owner_id) VALUES (?, ?, ?, ?)",
            (report["id"], report["created_at"], json.dumps(report), user_id),
        )
