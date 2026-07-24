from __future__ import annotations

import subprocess
import time
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from .models import (
    AUDIO_OUTPUT_FORMATS,
    ConversionResult,
    ConversionSettings,
    IMAGE_EXTENSIONS,
    IMAGE_OUTPUT_FORMATS,
    VIDEO_OUTPUT_FORMATS,
)
from .utils import compression_ratio, size_mb, unique_output_path


VIDEO_PRESET_MAP = {
    "Fast": ("ultrafast", 28),
    "Medium": ("fast", 23),
    "High Quality": ("medium", 18),
    "ultrafast": ("ultrafast", 28),
    "fast": ("fast", 23),
    "medium": ("medium", 23),
}

AUDIO_CODECS = {
    "MP3": "libmp3lame",
    "AAC": "aac",
    "WAV": "pcm_s16le",
}

VIDEO_CODEC_ARGS = {
    "MP4": ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"],
    "MKV": ["-c:v", "libx264", "-c:a", "aac", "-b:a", "192k"],
    "MOV": ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"],
}


class ConversionEngine:
    """Performs media conversion jobs. Call from worker threads only."""

    def convert(self, source_path: Path, settings: ConversionSettings, task_id: str) -> ConversionResult:
        start = time.perf_counter()
        input_format = source_path.suffix.lower().lstrip(".").upper()
        output_format = settings.output_format.upper()
        original_mb = size_mb(source_path)
        output_path: Path | None = None

        try:
            if source_path.suffix.lower() in IMAGE_EXTENSIONS and output_format in IMAGE_OUTPUT_FORMATS:
                output_path = self._convert_image(source_path, settings)
            elif output_format in VIDEO_OUTPUT_FORMATS:
                output_path = self._convert_video(source_path, settings)
            elif output_format in AUDIO_OUTPUT_FORMATS:
                output_path = self._extract_audio(source_path, settings)
            else:
                raise ValueError(f"Cannot convert {input_format} to {output_format}.")

            converted_mb = size_mb(output_path)
            duration = round(time.perf_counter() - start, 3)
            return ConversionResult(
                task_id=task_id,
                source_path=source_path,
                output_path=output_path,
                input_format=input_format,
                output_format=output_format,
                original_size_mb=original_mb,
                converted_size_mb=converted_mb,
                compression_ratio=compression_ratio(original_mb, converted_mb),
                execution_time_seconds=duration,
                status="SUCCESS",
            )
        except Exception as exc:
            duration = round(time.perf_counter() - start, 3)
            return ConversionResult(
                task_id=task_id,
                source_path=source_path,
                output_path=output_path,
                input_format=input_format,
                output_format=output_format,
                original_size_mb=original_mb,
                converted_size_mb=size_mb(output_path) if output_path else 0.0,
                compression_ratio=0.0,
                execution_time_seconds=duration,
                status="FAILED",
                error_message=str(exc),
            )

    def _convert_image(self, source_path: Path, settings: ConversionSettings) -> Path:
        output_format = settings.output_format.upper()
        extension = "jpg" if output_format == "JPG" else output_format.lower()
        output_path = unique_output_path(settings.output_dir, source_path, extension)
        pil_format = "JPEG" if output_format == "JPG" else output_format

        try:
            with Image.open(source_path) as image:
                image = ImageOps.exif_transpose(image)
                image.load()
                exif_bytes = image.info.get("exif")

                if settings.strip_exif:
                    image = image.copy()

                save_kwargs = self._image_save_options(output_format, settings.image_quality)
                if not settings.strip_exif and exif_bytes and output_format in {"JPG", "PNG", "WEBP", "TIFF"}:
                    save_kwargs["exif"] = exif_bytes
                if output_format in {"JPG", "BMP", "TIFF"}:
                    image = self._flatten_transparency(image)

                image.save(output_path, format=pil_format, **save_kwargs)
        except UnidentifiedImageError as exc:
            raise ValueError(f"Corrupted or unsupported image: {source_path.name}") from exc
        except OSError as exc:
            raise ValueError(f"Image conversion failed for {source_path.name}: {exc}") from exc

        return output_path

    def _convert_video(self, source_path: Path, settings: ConversionSettings) -> Path:
        output_format = settings.output_format.upper()
        output_path = unique_output_path(settings.output_dir, source_path, output_format.lower())
        preset, crf = VIDEO_PRESET_MAP.get(settings.video_preset, (settings.video_preset, settings.crf))

        command = self._video_command(source_path, output_path, output_format, preset, crf, settings.image_quality)
        self._run_ffmpeg(command, source_path)
        return output_path

    def _extract_audio(self, source_path: Path, settings: ConversionSettings) -> Path:
        output_format = settings.output_format.upper()
        output_path = unique_output_path(settings.output_dir, source_path, output_format.lower())
        codec = AUDIO_CODECS[output_format]

        command = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source_path),
            "-threads",
            "0",
            "-vn",
            "-c:a",
            codec,
            str(output_path),
        ]
        self._run_ffmpeg(command, source_path)
        return output_path

    def _run_ffmpeg(self, command: list[str], source_path: Path) -> None:
        try:
            completed = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("FFmpeg is not installed or is not available on PATH.") from exc
        except OSError as exc:
            raise RuntimeError(f"Could not start FFmpeg for {source_path.name}: {exc}") from exc

        if completed.returncode != 0:
            detail = completed.stderr.strip() or "FFmpeg failed without detailed output."
            raise RuntimeError(f"FFmpeg failed for {source_path.name}: {detail}")

    def _video_command(
        self,
        source_path: Path,
        output_path: Path,
        output_format: str,
        preset: str,
        crf: int,
        quality: int,
    ) -> list[str]:
        base = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source_path),
            "-threads",
            "0",
        ]

        if output_format == "AVI":
            qscale = 4 if crf <= 18 else 6 if crf <= 23 else 8
            return [
                *base,
                "-c:v",
                "mpeg4",
                "-q:v",
                str(qscale),
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                str(output_path),
            ]

        if output_format == "WEBP":
            return [
                *base,
                "-an",
                "-c:v",
                "libwebp",
                "-quality",
                str(max(1, min(100, quality))),
                "-loop",
                "0",
                str(output_path),
            ]

        return [
            *base,
            *VIDEO_CODEC_ARGS[output_format],
            "-preset",
            preset,
            "-crf",
            str(crf),
            str(output_path),
        ]

    def _image_save_options(self, output_format: str, quality: int) -> dict:
        quality = max(1, min(100, int(quality)))
        if output_format == "PNG":
            compress_level = round((100 - quality) / 100 * 9)
            return {"optimize": True, "compress_level": compress_level}
        if output_format in {"JPG", "WEBP"}:
            return {"quality": quality, "optimize": True}
        if output_format == "TIFF":
            return {"compression": "tiff_lzw"}
        return {}

    def _flatten_transparency(self, image: Image.Image) -> Image.Image:
        if image.mode in {"RGBA", "LA"} or ("transparency" in image.info):
            background = Image.new("RGB", image.size, (255, 255, 255))
            if image.mode != "RGBA":
                image = image.convert("RGBA")
            background.paste(image, mask=image.getchannel("A"))
            return background
        if image.mode not in {"RGB", "L"}:
            return image.convert("RGB")
        return image
