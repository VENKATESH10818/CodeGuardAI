import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

DEFAULT_IMAGE = "codeguard-python-runner:3.12"
MAX_OUTPUT_BYTES = 8192
CONTAINER_LIMITS = (
    "--network=none",
    "--read-only",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=64",
    "--memory=256m",
    "--cpus=1",
)


def verify_repository(
    root: Path,
    timeout: int,
    generated_tests: Path | None = None,
    modified_root: Path | None = None,
) -> dict:
    if timeout <= 0:
        return _unavailable("The verification timeout must be greater than zero.")
    if not root.is_dir():
        return _unavailable("The repository copy for verification does not exist.")
    if modified_root is not None and not modified_root.is_dir():
        return _unavailable("The modified repository copy for verification does not exist.")
    if generated_tests is not None and not generated_tests.is_dir():
        return _unavailable("The generated test directory is missing.")

    docker = shutil.which("docker")
    if not docker:
        return _unavailable("Docker is not installed; test execution is disabled.")
    try:
        daemon = subprocess.run(
            [docker, "info"], capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return _unavailable("The Docker daemon did not respond; test execution is disabled.")
    if daemon.returncode != 0:
        return _unavailable("The Docker daemon is not running or is inaccessible; test execution is disabled.")

    image = os.getenv("CODEGUARD_DOCKER_IMAGE", DEFAULT_IMAGE).strip()
    if not image:
        return _unavailable("Set CODEGUARD_DOCKER_IMAGE to a locally built, trusted Python pytest image.")
    try:
        image_check = subprocess.run(
            [docker, "image", "inspect", image], capture_output=True, text=True,
            timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return _unavailable("Could not inspect the configured Docker image; verification is disabled.")
    if image_check.returncode != 0:
        return _unavailable(
            f"Docker image '{image}' is not available locally; build it using backend/verification/Dockerfile."
        )

    original = _run_suite(docker, image, root, generated_tests, timeout)
    if modified_root is None:
        return original

    modified = _run_suite(docker, image, modified_root, generated_tests, timeout)
    result = dict(modified)
    result["original"] = original
    result["modified"] = modified
    result["comparison"] = _compare_results(original, modified)
    return result


def _run_suite(
    docker: str,
    image: str,
    repository: Path,
    generated_tests: Path | None,
    timeout: int,
) -> dict:
    cidfile = Path(tempfile.gettempdir()) / f"codeguard-{uuid.uuid4().hex}.cid"
    command = [
        docker, "run", "--rm", "--pull=never", "--cidfile", str(cidfile), *CONTAINER_LIMITS,
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
        "-e", "HOME=/tmp",
        "-e", "CODEGUARD_REPOSITORY=/workspace",
        "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-e", "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1",
        "-v", f"{repository.resolve()}:/workspace:ro",
    ]
    test_targets = ["/workspace"]
    if generated_tests is not None:
        command.extend(["-v", f"{generated_tests.resolve()}:/generated-tests:ro"])
        test_targets.append("/generated-tests")
    command.extend([
        "-w", "/workspace", image, "python", "-m", "pytest", "-q", "-s",
        "-p", "no:cacheprovider", *test_targets,
    ])
    started_at = time.monotonic()
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as error:
        cidfile.unlink(missing_ok=True)
        return _unavailable(f"Could not start Docker test execution: {error}")

    stdout_buffer = bytearray()
    stderr_buffer = bytearray()
    reader_errors: list[str] = []
    assert process.stdout is not None and process.stderr is not None
    readers = [
        threading.Thread(target=_drain, args=(process.stdout, stdout_buffer, reader_errors), daemon=True),
        threading.Thread(target=_drain, args=(process.stderr, stderr_buffer, reader_errors), daemon=True),
    ]
    for reader in readers:
        reader.start()
    timed_out = False
    stop_warning = ""
    try:
        exit_code = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        process.kill()
        process.wait()
    finally:
        duration_seconds = round(time.monotonic() - started_at, 3)
        for reader in readers:
            reader.join()
        if timed_out:
            stop_warning = _stop_timed_out_container(docker, cidfile)
        cidfile.unlink(missing_ok=True)

    stdout = _decode_buffer(stdout_buffer)
    stderr = _decode_buffer(stderr_buffer)
    if timed_out:
        captured_stderr = stderr
        stderr = f"Test execution exceeded {timeout} seconds."
        if captured_stderr:
            stderr += f"\n{captured_stderr}"
        if stop_warning:
            stderr += f"\n{stop_warning}"
        return {
            "status": "timeout",
            "available": True,
            "test_framework": "pytest",
            "tests_total": None,
            "exit_code": None,
            "tests_passed": None,
            "tests_failed": None,
            "tests_errors": None,
            "tests_skipped": None,
            "tests_xfailed": None,
            "tests_xpassed": None,
            "tests_deselected": None,
            "duration_seconds": duration_seconds,
            "timeout_seconds": timeout,
            "stdout": stdout,
            "stderr": stderr[-MAX_OUTPUT_BYTES:],
        }
    if reader_errors:
        stderr = "\n".join([stderr, *reader_errors]).strip()[-MAX_OUTPUT_BYTES:]
    counts = _parse_counts(f"{stdout}\n{stderr}")
    if reader_errors:
        status = "error"
    elif exit_code == 0:
        status = "passed"
    elif exit_code == 1 and (counts["failed"] or counts["errors"]):
        status = "failed"
    elif exit_code == 125:
        status = "unavailable"
    else:
        status = "error"
    if status == "unavailable":
        stderr = stderr or "Docker could not create the restricted test container."
    return {
        "status": status,
        "available": status != "unavailable",
        "test_framework": "pytest",
        "tests_total": sum(counts.values()),
        "exit_code": exit_code,
        "tests_passed": counts["passed"],
        "tests_failed": counts["failed"],
        "tests_errors": counts["errors"],
        "tests_skipped": counts["skipped"],
        "tests_xfailed": counts["xfailed"],
        "tests_xpassed": counts["xpassed"],
        "tests_deselected": counts["deselected"],
        "duration_seconds": duration_seconds,
        "timeout_seconds": timeout,
        "stdout": stdout,
        "stderr": stderr,
    }


def _drain(stream, buffer: bytearray, errors: list[str]) -> None:
    try:
        while chunk := stream.read(4096):
            if len(chunk) >= MAX_OUTPUT_BYTES:
                buffer[:] = chunk[-MAX_OUTPUT_BYTES:]
                continue
            excess = len(buffer) + len(chunk) - MAX_OUTPUT_BYTES
            if excess > 0:
                del buffer[:excess]
            buffer.extend(chunk)
    except OSError as error:
        errors.append(f"Could not capture Docker output: {error}")


def _decode_buffer(buffer: bytearray) -> str:
    return bytes(buffer).decode(errors="replace")


def _parse_counts(output: str) -> dict[str, int]:
    counts = {
        "passed": 0, "failed": 0, "errors": 0, "skipped": 0,
        "xfailed": 0, "xpassed": 0, "deselected": 0,
    }
    for number, state in re.findall(
        r"\b(\d+)\s+(passed|failed|errors?|skipped|xfailed|xpassed|deselected)\b",
        output, flags=re.IGNORECASE,
    ):
        key = "errors" if state.lower().startswith("error") else state.lower()
        counts[key] += int(number)
    return counts


def _stop_timed_out_container(docker: str, cidfile: Path) -> str:
    try:
        container_id = cidfile.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    if not container_id:
        return ""
    try:
        stopped = subprocess.run(
            [docker, "stop", "--time", "1", container_id],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"Could not stop timed-out container {container_id}: {error}"
    if stopped.returncode != 0:
        detail = (stopped.stderr or stopped.stdout or "Docker stop failed.").strip()
        return f"Could not stop timed-out container {container_id}: {detail}"
    return ""


def _compare_results(original: dict, modified: dict) -> dict:
    def delta(key: str) -> int | None:
        before, after = original.get(key), modified.get(key)
        return after - before if isinstance(before, int) and isinstance(after, int) else None

    return {
        "tests_passed_delta": delta("tests_passed"),
        "tests_failed_delta": delta("tests_failed"),
        "tests_errors_delta": delta("tests_errors"),
        "exit_code_changed": original.get("exit_code") != modified.get("exit_code"),
    }


def _unavailable(reason: str) -> dict:
    return {
        "status": "unavailable",
        "available": False,
        "test_framework": "pytest",
        "tests_total": None,
        "exit_code": None,
        "tests_passed": None,
        "tests_failed": None,
        "tests_errors": None,
        "tests_skipped": None,
        "tests_xfailed": None,
        "tests_xpassed": None,
        "tests_deselected": None,
        "duration_seconds": None,
        "timeout_seconds": None,
        "stdout": "",
        "stderr": reason,
    }
