import os
import shutil
import stat
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath, PureWindowsPath

from app.services.code_parser import parse_source

IGNORED = {".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "build", ".idea"}
EXTENSIONS = {
    ".py": "Python", ".java": "Java", ".js": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go", ".rs": "Rust",
    ".c": "C", ".h": "C", ".cpp": "C++", ".cc": "C++", ".cs": "C#",
    ".rb": "Ruby", ".php": "PHP", ".swift": "Swift", ".kt": "Kotlin",
}
MAX_FILE_BYTES = 1_000_000


class RepositoryError(ValueError):
    pass


def extract_zip(archive: Path, destination: Path, max_files: int) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    count = 0
    total_size = 0
    with zipfile.ZipFile(archive) as zipped:
        for info in zipped.infolist():
            count += 1
            if count > max_files:
                raise RepositoryError("Archive exceeds the file-count limit.")
            name = info.filename.replace("\\", "/")
            target_path = PurePosixPath(name)
            windows_path = PureWindowsPath(info.filename)
            mode = info.external_attr >> 16
            if (not target_path.parts or target_path.is_absolute() or windows_path.is_absolute()
                    or windows_path.drive or "\x00" in name
                    or any(part in {"..", ""} for part in target_path.parts)):
                raise RepositoryError("Archive contains an unsafe path.")
            if stat.S_ISLNK(mode):
                raise RepositoryError("Archive contains a symbolic link.")
            if info.is_dir():
                continue
            total_size += info.file_size
            if total_size > 200_000_000:
                raise RepositoryError("Archive exceeds the expanded-size limit.")
            if info.file_size > MAX_FILE_BYTES and Path(name).suffix.lower() in EXTENSIONS:
                raise RepositoryError(f"Source file is too large: {Path(name).name}")
            output = destination.joinpath(*target_path.parts).resolve()
            if not output.is_relative_to(destination.resolve()):
                raise RepositoryError("Archive contains an unsafe path.")
            output.parent.mkdir(parents=True, exist_ok=True)
            with zipped.open(info) as source, output.open("wb") as target:
                shutil.copyfileobj(source, target)


def inspect_repository(root: Path, max_files: int) -> dict:
    files: list[str] = []
    languages: Counter[str] = Counter()
    python_sources: dict[str, str] = {}
    java_sources: dict[str, str] = {}
    source_files: dict[str, str] = {}
    symbols: list[dict[str, str | int]] = []
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in IGNORED and not name.startswith(".")
                         and not Path(current, name).is_symlink())
        for name in sorted(names):
            path = Path(current, name)
            if path.is_symlink():
                continue
            relative = path.relative_to(root).as_posix()
            language = EXTENSIONS.get(path.suffix.lower())
            if not language:
                continue
            if len(files) >= max_files:
                raise RepositoryError("Repository exceeds the source-file limit.")
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            files.append(relative)
            languages[language] += 1
            try:
                source = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            source_files[relative] = source
            if language == "Python":
                python_sources[relative] = source
            else:
                java_sources[relative] = source
            symbols.extend(parse_source(relative, source))
    if not files:
        raise RepositoryError("No supported source files were found in the repository.")
    return {
        "files": files,
        "languages": dict(languages),
        "python_sources": python_sources,
        "java_sources": java_sources,
        "source_files": source_files,
        "symbols": symbols[:1000],
    }
