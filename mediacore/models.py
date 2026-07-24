from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v"}
AUDIO_EXTENSIONS = {".mp3", ".aac", ".wav", ".m4a", ".flac", ".ogg"}
SUPPORTED_INPUT_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS | AUDIO_EXTENSIONS

IMAGE_OUTPUT_FORMATS = ("PNG", "JPG", "WEBP", "BMP", "TIFF")
VIDEO_OUTPUT_FORMATS = ("MP4", "MKV", "AVI", "MOV", "WEBP")
AUDIO_OUTPUT_FORMATS = ("MP3", "AAC", "WAV")
ALL_OUTPUT_FORMATS = IMAGE_OUTPUT_FORMATS + VIDEO_OUTPUT_FORMATS + AUDIO_OUTPUT_FORMATS

QueueStatus = Literal["Pending", "Processing", "Completed", "Failed"]


@dataclass(slots=True)
class ConversionSettings:
    output_format: str
    output_dir: Path
    image_quality: int = 85
    strip_exif: bool = True
    video_preset: str = "fast"
    crf: int = 23


@dataclass(slots=True)
class QueueItem:
    source_path: Path
    status: QueueStatus = "Pending"
    task_id: str = field(default_factory=lambda: str(uuid4()))
    duration_seconds: float = 0.0
    original_size_mb: float = 0.0
    converted_size_mb: float = 0.0
    compression_ratio: float = 0.0
    error_message: str = ""
    output_path: Path | None = None

    @property
    def file_name(self) -> str:
        return self.source_path.name


@dataclass(slots=True)
class ConversionResult:
    task_id: str
    source_path: Path
    output_path: Path | None
    input_format: str
    output_format: str
    original_size_mb: float
    converted_size_mb: float
    compression_ratio: float
    execution_time_seconds: float
    status: Literal["SUCCESS", "FAILED"]
    error_message: str = ""
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def file_name(self) -> str:
        return self.source_path.name

    def to_mongo_document(self) -> dict:
        return {
            "task_id": self.task_id,
            "file_name": self.file_name,
            "input_format": self.input_format,
            "output_format": self.output_format,
            "original_size_mb": self.original_size_mb,
            "converted_size_mb": self.converted_size_mb,
            "compression_ratio": self.compression_ratio,
            "execution_time_seconds": self.execution_time_seconds,
            "status": self.status,
            "timestamp": self.timestamp.isoformat(),
            "source_path": str(self.source_path),
            "output_path": str(self.output_path) if self.output_path else "",
            "error_message": self.error_message,
        }
