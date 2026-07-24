from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from .models import SUPPORTED_INPUT_EXTENSIONS


def size_mb(path: Path) -> float:
    try:
        return round(path.stat().st_size / (1024 * 1024), 3)
    except OSError:
        return 0.0


def compression_ratio(original_mb: float, converted_mb: float) -> float:
    if original_mb <= 0:
        return 0.0
    return round((1 - (converted_mb / original_mb)) * 100, 2)


def sanitize_stem(value: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1F]', "_", value).strip().strip(".")
    return cleaned or "converted_file"


def unique_output_path(output_dir: Path, source_path: Path, extension: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    suffix = extension.lower()
    if not suffix.startswith("."):
        suffix = f".{suffix}"

    base_name = sanitize_stem(source_path.stem)
    candidate = output_dir / f"{base_name}{suffix}"
    index = 1
    while candidate.exists():
        candidate = output_dir / f"{base_name}_{index}{suffix}"
        index += 1
    return candidate


def discover_media_files(paths: list[Path]) -> list[Path]:
    discovered: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        try:
            if path.is_dir():
                iterator = path.rglob("*")
            else:
                iterator = (path,)

            for candidate in iterator:
                if not candidate.is_file():
                    continue
                if candidate.suffix.lower() not in SUPPORTED_INPUT_EXTENSIONS:
                    continue
                resolved = candidate.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                discovered.append(resolved)
        except OSError:
            continue
    return discovered


def check_ffmpeg_available() -> tuple[bool, str]:
    executable = shutil.which("ffmpeg")
    if not executable:
        return False, "FFmpeg was not found on PATH. Image conversion will work; video and audio jobs will fail until FFmpeg is installed."

    try:
        completed = subprocess.run(
            [executable, "-version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"FFmpeg validation failed: {exc}"

    if completed.returncode != 0:
        return False, completed.stderr.strip() or "FFmpeg returned a non-zero status during validation."

    version_line = completed.stdout.splitlines()[0] if completed.stdout else "FFmpeg detected."
    return True, version_line


def parse_dropped_paths(raw: str) -> list[Path]:
    paths: list[str] = []
    token = ""
    in_brace = False

    for char in raw:
        if char == "{":
            in_brace = True
            token = ""
            continue
        if char == "}":
            in_brace = False
            if token:
                paths.append(token)
                token = ""
            continue
        if char.isspace() and not in_brace:
            if token:
                paths.append(token)
                token = ""
            continue
        token += char

    if token:
        paths.append(token)

    return [Path(path) for path in paths]
