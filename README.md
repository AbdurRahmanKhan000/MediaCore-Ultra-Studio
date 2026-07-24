# MediaCore Ultra Studio

MediaCore Ultra Studio is a local CustomTkinter desktop application for high-throughput batch image, video, and audio conversion. It keeps indexing, conversion, FFmpeg work, and telemetry off the Tk main thread so the interface remains responsive while batches run.

## Features

- Dark CustomTkinter GUI with side navigation, queue dashboard, and conversion history.
- Multi-file, folder, and optional drag-and-drop imports.
- Concurrent image conversion with Pillow.
- FFmpeg video/audio conversion using `-threads 0`.
- Image output: PNG, JPG, WEBP, BMP, TIFF.
- Video output: MP4, MKV, AVI, MOV, WEBP.
- Audio extraction: MP3, AAC, WAV.
- Image quality slider, EXIF stripping toggle, video preset selector, worker-thread control, and output folder picker.
- MongoDB telemetry at `MediaCoreDB.conversion_logs`.
- Silent JSONL fallback at `logs/conversion_logs.jsonl` if MongoDB is unavailable.

## Requirements

- Python 3.11 or newer
- FFmpeg on `PATH` for video and audio jobs
- MongoDB at `mongodb://localhost:27017/` for database history

MongoDB is optional at runtime. If it is offline, conversion jobs continue and logs are written to the local fallback file.

## Install

```powershell
python -m pip install -r requirements.txt
```

## Run

```powershell
python main.py
```

## MongoDB Schema

Telemetry records are written to `MediaCoreDB.conversion_logs` with:

- `task_id`
- `file_name`
- `input_format`
- `output_format`
- `original_size_mb`
- `converted_size_mb`
- `compression_ratio`
- `execution_time_seconds`
- `status`
- `timestamp`

The application also includes `source_path`, `output_path`, and `error_message` for local diagnostics.

## Notes

- FFmpeg availability is checked on startup and reported in the sidebar without blocking the UI.
- Corrupted or unsupported media fails per file and does not stop the remaining queue.
- Duplicate output filenames are handled by appending numeric suffixes.
- Paths are passed to Pillow and FFmpeg as structured arguments, so spaces and non-ASCII characters are handled normally by Python and the OS.
