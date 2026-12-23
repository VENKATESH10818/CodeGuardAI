import io
import subprocess
from pathlib import Path

import pytest

from app.services import verification_engine


def _process(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["docker"], returncode, stdout, stderr)


class _FakeDockerProcess:
    def __init__(self, result):
        self.timeout = result if isinstance(result, subprocess.TimeoutExpired) else None
        self.returncode = result.returncode if self.timeout is None else None
        stdout = result.output if self.timeout is not None else result.stdout
        stderr = result.stderr
        self.stdout = io.BytesIO((stdout or "").encode())
        self.stderr = io.BytesIO((stderr or "").encode())
        self.killed = False
        self.wait_timeout = None

    def wait(self, timeout=None):
        self.wait_timeout = timeout
        if self.timeout is not None and not self.killed:
            raise self.timeout
        return self.returncode if self.returncode is not None else -9

    def kill(self):
        self.killed = True


def _enable_docker(monkeypatch, results, container_id=None):
    monkeypatch.setattr(verification_engine.shutil, "which", lambda _: "docker")
    monkeypatch.setenv("CODEGUARD_DOCKER_IMAGE", verification_engine.DEFAULT_IMAGE)
    calls = []
    processes = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def popen(command, **kwargs):
        calls.append((command, kwargs))
        if container_id is not None:
            cidfile = Path(command[command.index("--cidfile") + 1])
            cidfile.write_text(container_id, encoding="utf-8")
        result = results.pop(0)
        if isinstance(result, OSError):
            raise result
        process = _FakeDockerProcess(result)
        processes.append(process)
        return process

    monkeypatch.setattr(verification_engine.subprocess, "run", run)
    monkeypatch.setattr(verification_engine.subprocess, "Popen", popen)
    return calls, processes


def test_docker_unavailable_is_not_reported_as_success(monkeypatch, tmp_path):
    monkeypatch.setattr(verification_engine.shutil, "which", lambda _: None)

    result = verification_engine.verify_repository(tmp_path, timeout=10)

    assert result["status"] == "unavailable"
    assert result["available"] is False
    assert result["tests_passed"] is None
    assert "Docker is not installed" in result["stderr"]


def test_stopped_daemon_and_missing_image_are_unavailable(monkeypatch, tmp_path):
    calls, _ = _enable_docker(monkeypatch, [_process(1, stderr="daemon unavailable")])
    result = verification_engine.verify_repository(tmp_path, timeout=10)
    assert result["status"] == "unavailable"
    assert len(calls) == 1

    calls, _ = _enable_docker(monkeypatch, [_process(), _process(1)])
    result = verification_engine.verify_repository(tmp_path, timeout=10)
    assert result["status"] == "unavailable"
    assert len(calls) == 2
    assert "not available locally" in result["stderr"]


def test_docker_run_is_restricted_and_executes_generated_tests(monkeypatch, tmp_path):
    repository = tmp_path / "repository"
    generated = tmp_path / "generated"
    repository.mkdir()
    generated.mkdir()
    calls, processes = _enable_docker(monkeypatch, [
        _process(), _process(),
        _process(stdout="4 passed, 1 skipped, 1 xfailed, 1 xpassed, 1 deselected in 0.02s\n"),
    ])

    result = verification_engine.verify_repository(repository, 15, generated)

    assert result["status"] == "passed"
    assert result["exit_code"] == 0
    assert result["tests_passed"] == 4
    assert result["tests_failed"] == 0
    assert result["tests_errors"] == 0
    assert result["tests_skipped"] == 1
    assert result["tests_xfailed"] == 1
    assert result["tests_xpassed"] == 1
    assert result["tests_deselected"] == 1
    assert result["tests_total"] == 8
    assert result["test_framework"] == "pytest"
    assert result["duration_seconds"] >= 0
    assert result["timeout_seconds"] == 15
    command = calls[2][0]
    for required in (
        "--network=none", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--pids-limit=64",
        "--memory=256m", "--cpus=1", "--pull=never", "-s",
    ):
        assert required in command
    assert f"{repository.resolve()}:/workspace:ro" in command
    assert f"{generated.resolve()}:/generated-tests:ro" in command
    assert "/generated-tests" in command
    assert processes[0].wait_timeout == 15


def test_captured_output_is_bounded(monkeypatch, tmp_path):
    calls, _ = _enable_docker(monkeypatch, [
        _process(), _process(),
        _process(stdout="x" * (verification_engine.MAX_OUTPUT_BYTES * 3)),
    ])

    result = verification_engine.verify_repository(tmp_path, 10)

    assert result["status"] == "passed"
    assert len(result["stdout"].encode()) == verification_engine.MAX_OUTPUT_BYTES


def test_failed_and_error_test_counts_are_separate(monkeypatch, tmp_path):
    _enable_docker(monkeypatch, [
        _process(), _process(),
        _process(1, stdout="FAILED test_bad.py::test_bad\n", stderr="2 failed, 1 error in 0.1s"),
    ])

    result = verification_engine.verify_repository(tmp_path, 10)

    assert result["status"] == "failed"
    assert result["exit_code"] == 1
    assert result["tests_failed"] == 2
    assert result["tests_errors"] == 1


def test_pytest_collection_error_is_not_reported_as_test_failure(monkeypatch, tmp_path):
    _enable_docker(monkeypatch, [
        _process(), _process(),
        _process(returncode=2, stderr="ERROR collecting test_bad.py\n1 error in 0.1s"),
    ])

    result = verification_engine.verify_repository(tmp_path, 10)

    assert result["status"] == "error"
    assert result["tests_failed"] == 0
    assert result["tests_errors"] == 1
    assert result["exit_code"] == 2


def test_docker_container_start_failure_is_unavailable(monkeypatch, tmp_path):
    _enable_docker(monkeypatch, [
        _process(), _process(), _process(returncode=125, stderr="container could not start"),
    ])

    result = verification_engine.verify_repository(tmp_path, 10)

    assert result["status"] == "unavailable"
    assert result["available"] is False
    assert result["exit_code"] == 125
    assert "container could not start" in result["stderr"]


def test_timeout_captures_output_without_claiming_pass(monkeypatch, tmp_path):
    calls, processes = _enable_docker(monkeypatch, [
        _process(), _process(),
        subprocess.TimeoutExpired(["docker"], 3, output="starting tests", stderr="still running"),
        _process(stdout="container-id"),
    ], container_id="container-id")

    result = verification_engine.verify_repository(tmp_path, 3)

    assert result["status"] == "timeout"
    assert result["tests_passed"] is None
    assert result["exit_code"] is None
    assert result["stdout"] == "starting tests"
    assert "3 seconds" in result["stderr"]
    assert result["tests_total"] is None
    assert result["timeout_seconds"] == 3
    assert result["duration_seconds"] >= 0
    assert "still running" in result["stderr"]
    assert "container-id" in calls[3][0]
    assert processes[0].killed
    assert not Path(calls[2][0][calls[2][0].index("--cidfile") + 1]).exists()


def test_modified_copy_runs_separately_and_reports_result_delta(monkeypatch, tmp_path):
    original = tmp_path / "original"
    modified = tmp_path / "modified"
    generated = tmp_path / "generated"
    for directory in (original, modified, generated):
        directory.mkdir()
    calls, _ = _enable_docker(monkeypatch, [
        _process(), _process(),
        _process(returncode=1, stdout="1 failed in 0.1s\n"),
        _process(stdout="2 passed in 0.1s\n"),
    ])

    result = verification_engine.verify_repository(original, 10, generated, modified)

    assert result["status"] == "passed"
    assert result["original"]["tests_failed"] == 1
    assert result["modified"]["tests_passed"] == 2
    assert result["comparison"] == {
        "tests_passed_delta": 2,
        "tests_failed_delta": -1,
        "tests_errors_delta": 0,
        "exit_code_changed": True,
    }
    assert f"{original.resolve()}:/workspace:ro" in calls[2][0]
    assert f"{modified.resolve()}:/workspace:ro" in calls[3][0]


@pytest.mark.parametrize("timeout", [0, -1])
def test_non_positive_timeout_is_unavailable(monkeypatch, tmp_path, timeout):
    monkeypatch.setattr(verification_engine.shutil, "which", lambda _: "docker")
    result = verification_engine.verify_repository(tmp_path, timeout)
    assert result["status"] == "unavailable"
    assert "timeout" in result["stderr"]
