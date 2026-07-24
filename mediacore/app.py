from __future__ import annotations

import os
import queue
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import customtkinter as ctk
from tkinter import filedialog

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    class DnDCTk(ctk.CTk, TkinterDnD.DnDWrapper):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self.TkdndVersion = TkinterDnD._require(self)

    DND_AVAILABLE = True
except Exception:
    DND_FILES = None

    class DnDCTk(ctk.CTk):
        pass

    DND_AVAILABLE = False

from . import __app_name__, __version__
from .converter import ConversionEngine
from .models import ALL_OUTPUT_FORMATS, ConversionResult, ConversionSettings, QueueItem
from .telemetry import TelemetryLogger
from .utils import check_ffmpeg_available, discover_media_files, parse_dropped_paths


BG = "#0d1117"
PANEL = "#121821"
PANEL_ALT = "#171f2b"
PANEL_SOFT = "#1d2734"
TEXT = "#edf2f7"
MUTED = "#9aa8b7"
ACCENT = "#3b82f6"
SUCCESS = "#2fb67c"
WARNING = "#d89a28"
DANGER = "#e05a63"
STATUS_COLORS = {
    "Pending": "#7d8b9d",
    "Processing": WARNING,
    "Completed": SUCCESS,
    "Failed": DANGER,
}


class MediaCoreApp(DnDCTk):
    """CustomTkinter desktop shell for threaded batch media conversion."""

    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__()

        self.title(f"{__app_name__} {__version__}")
        self.geometry("1220x780")
        self.minsize(1060, 680)
        self.configure(fg_color=BG)

        self.cpu_count = max(1, os.cpu_count() or 4)
        self.index_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="indexer")
        self.batch_executor: ThreadPoolExecutor | None = None
        self.converter = ConversionEngine()
        self.telemetry = TelemetryLogger()
        self.ui_events: queue.Queue[tuple[str, Any]] = queue.Queue()

        self.queue_items: dict[str, QueueItem] = {}
        self.queued_paths: set[Path] = set()
        self.row_widgets: dict[str, dict[str, ctk.CTkLabel]] = {}
        self.active_futures: list[Future] = []
        self.running = False
        self.closing = False
        self.completed_count = 0
        self.success_count = 0
        self.failed_count = 0
        self.total_count = 0

        self.output_dir_var = ctk.StringVar(value=str(Path.cwd() / "converted"))
        self.output_format_var = ctk.StringVar(value="MP4")
        self.strip_exif_var = ctk.BooleanVar(value=True)
        self.video_preset_var = ctk.StringVar(value="Fast")

        self._build_ui()
        self._enable_drop_target()
        self._start_ffmpeg_check()
        self._refresh_history()
        self.after(50, self._process_ui_events)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = ctk.CTkFrame(self, width=230, fg_color=PANEL, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_rowconfigure(8, weight=1)

        self.main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.grid_columnconfigure(0, weight=1)
        self.main.grid_rowconfigure(1, weight=1)

        self._build_sidebar()
        self._build_header()
        self._build_dashboard()
        self._build_history()
        self._show_view("dashboard")

    def _build_sidebar(self) -> None:
        brand = ctk.CTkLabel(
            self.sidebar,
            text="MediaCore\nUltra Studio",
            justify="left",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=TEXT,
        )
        brand.grid(row=0, column=0, padx=22, pady=(28, 20), sticky="w")

        self.dashboard_button = ctk.CTkButton(
            self.sidebar,
            text="Dashboard",
            height=42,
            fg_color=ACCENT,
            hover_color="#2563eb",
            command=lambda: self._show_view("dashboard"),
        )
        self.dashboard_button.grid(row=1, column=0, padx=18, pady=(8, 6), sticky="ew")

        self.history_button = ctk.CTkButton(
            self.sidebar,
            text="History",
            height=42,
            fg_color=PANEL_SOFT,
            hover_color="#263445",
            command=lambda: self._show_view("history"),
        )
        self.history_button.grid(row=2, column=0, padx=18, pady=6, sticky="ew")

        self.ffmpeg_status = ctk.CTkLabel(
            self.sidebar,
            text="FFmpeg: checking",
            wraplength=185,
            justify="left",
            text_color=MUTED,
            font=ctk.CTkFont(size=12),
        )
        self.ffmpeg_status.grid(row=9, column=0, padx=20, pady=(10, 24), sticky="sw")

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self.main, fg_color=BG, corner_radius=0, height=82)
        header.grid(row=0, column=0, sticky="ew", padx=28, pady=(20, 0))
        header.grid_columnconfigure(0, weight=1)
        header.grid_propagate(False)

        title = ctk.CTkLabel(
            header,
            text="Batch Converter",
            font=ctk.CTkFont(size=28, weight="bold"),
            text_color=TEXT,
        )
        title.grid(row=0, column=0, sticky="w")

        self.notification_label = ctk.CTkLabel(
            header,
            text="Ready",
            text_color=MUTED,
            font=ctk.CTkFont(size=13),
        )
        self.notification_label.grid(row=1, column=0, sticky="w", pady=(8, 0))

    def _build_dashboard(self) -> None:
        self.dashboard_view = ctk.CTkFrame(self.main, fg_color=BG, corner_radius=0)
        self.dashboard_view.grid_columnconfigure(0, weight=3)
        self.dashboard_view.grid_columnconfigure(1, weight=2)
        self.dashboard_view.grid_rowconfigure(2, weight=1)

        self._build_input_panel()
        self._build_settings_panel()
        self._build_progress_panel()

    def _build_input_panel(self) -> None:
        input_panel = ctk.CTkFrame(self.dashboard_view, fg_color=PANEL, corner_radius=8)
        input_panel.grid(row=0, column=0, padx=(28, 14), pady=(12, 14), sticky="nsew")
        input_panel.grid_columnconfigure(0, weight=1)

        label = ctk.CTkLabel(
            input_panel,
            text="Input",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=TEXT,
        )
        label.grid(row=0, column=0, padx=18, pady=(16, 8), sticky="w")

        self.drop_zone = ctk.CTkFrame(input_panel, fg_color=PANEL_ALT, corner_radius=8, height=86)
        self.drop_zone.grid(row=1, column=0, padx=18, pady=(0, 14), sticky="ew")
        self.drop_zone.grid_columnconfigure(0, weight=1)
        self.drop_zone.grid_propagate(False)

        drop_text = "Drop files or folders" if DND_AVAILABLE else "File and folder selectors"
        self.drop_label = ctk.CTkLabel(
            self.drop_zone,
            text=drop_text,
            text_color=MUTED,
            font=ctk.CTkFont(size=15, weight="bold"),
        )
        self.drop_label.grid(row=0, column=0, padx=16, pady=26)

        action_row = ctk.CTkFrame(input_panel, fg_color="transparent")
        action_row.grid(row=2, column=0, padx=18, pady=(0, 18), sticky="ew")
        action_row.grid_columnconfigure((0, 1, 2), weight=1)

        ctk.CTkButton(action_row, text="Files", height=38, command=self._select_files).grid(
            row=0, column=0, padx=(0, 8), sticky="ew"
        )
        ctk.CTkButton(action_row, text="Folder", height=38, command=self._select_folder).grid(
            row=0, column=1, padx=8, sticky="ew"
        )
        self.clear_button = ctk.CTkButton(
            action_row,
            text="Clear",
            height=38,
            fg_color=PANEL_SOFT,
            hover_color="#263445",
            command=self._clear_queue,
        )
        self.clear_button.grid(row=0, column=2, padx=(8, 0), sticky="ew")

    def _build_settings_panel(self) -> None:
        settings = ctk.CTkFrame(self.dashboard_view, fg_color=PANEL, corner_radius=8)
        settings.grid(row=0, column=1, rowspan=2, padx=(14, 28), pady=(12, 14), sticky="nsew")
        settings.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            settings,
            text="Settings",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=TEXT,
        ).grid(row=0, column=0, padx=18, pady=(16, 10), sticky="w")

        ctk.CTkLabel(settings, text="Target format", text_color=MUTED).grid(
            row=1, column=0, padx=18, pady=(4, 4), sticky="w"
        )
        self.output_format_menu = ctk.CTkOptionMenu(
            settings,
            values=list(ALL_OUTPUT_FORMATS),
            variable=self.output_format_var,
            height=36,
        )
        self.output_format_menu.grid(row=2, column=0, padx=18, pady=(0, 12), sticky="ew")

        quality_row = ctk.CTkFrame(settings, fg_color="transparent")
        quality_row.grid(row=3, column=0, padx=18, pady=(2, 4), sticky="ew")
        quality_row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(quality_row, text="Image quality", text_color=MUTED).grid(row=0, column=0, sticky="w")
        self.quality_value = ctk.CTkLabel(quality_row, text="85%", text_color=TEXT)
        self.quality_value.grid(row=0, column=1, sticky="e")

        self.quality_slider = ctk.CTkSlider(
            settings,
            from_=1,
            to=100,
            number_of_steps=99,
            command=lambda value: self.quality_value.configure(text=f"{int(float(value))}%"),
        )
        self.quality_slider.set(85)
        self.quality_slider.grid(row=4, column=0, padx=18, pady=(0, 14), sticky="ew")

        self.strip_exif_checkbox = ctk.CTkCheckBox(
            settings,
            text="Strip EXIF metadata",
            variable=self.strip_exif_var,
            text_color=TEXT,
            border_color="#526173",
        )
        self.strip_exif_checkbox.grid(row=5, column=0, padx=18, pady=(0, 14), sticky="w")

        ctk.CTkLabel(settings, text="Video preset", text_color=MUTED).grid(
            row=6, column=0, padx=18, pady=(0, 4), sticky="w"
        )
        self.video_preset_menu = ctk.CTkOptionMenu(
            settings,
            values=["Fast", "Medium", "High Quality"],
            variable=self.video_preset_var,
            height=36,
        )
        self.video_preset_menu.grid(row=7, column=0, padx=18, pady=(0, 12), sticky="ew")

        worker_row = ctk.CTkFrame(settings, fg_color="transparent")
        worker_row.grid(row=8, column=0, padx=18, pady=(2, 4), sticky="ew")
        worker_row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(worker_row, text="Worker threads", text_color=MUTED).grid(row=0, column=0, sticky="w")
        self.worker_value = ctk.CTkLabel(worker_row, text=str(min(4, self.cpu_count)), text_color=TEXT)
        self.worker_value.grid(row=0, column=1, sticky="e")

        self.worker_slider = ctk.CTkSlider(
            settings,
            from_=1,
            to=self.cpu_count,
            number_of_steps=max(1, self.cpu_count - 1),
            command=lambda value: self.worker_value.configure(text=str(max(1, int(round(float(value)))))),
        )
        self.worker_slider.set(min(4, self.cpu_count))
        self.worker_slider.grid(row=9, column=0, padx=18, pady=(0, 14), sticky="ew")

        ctk.CTkLabel(settings, text="Output folder", text_color=MUTED).grid(
            row=10, column=0, padx=18, pady=(0, 4), sticky="w"
        )
        folder_row = ctk.CTkFrame(settings, fg_color="transparent")
        folder_row.grid(row=11, column=0, padx=18, pady=(0, 18), sticky="ew")
        folder_row.grid_columnconfigure(0, weight=1)
        self.output_entry = ctk.CTkEntry(folder_row, textvariable=self.output_dir_var, height=36)
        self.output_entry.grid(row=0, column=0, padx=(0, 8), sticky="ew")
        ctk.CTkButton(folder_row, text="Browse", width=84, height=36, command=self._select_output_dir).grid(
            row=0, column=1
        )

        self.start_button = ctk.CTkButton(
            settings,
            text="Start Batch",
            height=42,
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._start_batch,
        )
        self.start_button.grid(row=12, column=0, padx=18, pady=(0, 18), sticky="ew")

    def _build_progress_panel(self) -> None:
        progress = ctk.CTkFrame(self.dashboard_view, fg_color=PANEL, corner_radius=8)
        progress.grid(row=1, column=0, padx=(28, 14), pady=(0, 14), sticky="nsew")
        progress.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            progress,
            text="Progress",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=TEXT,
        ).grid(row=0, column=0, padx=18, pady=(16, 10), sticky="w")

        summary = ctk.CTkFrame(progress, fg_color="transparent")
        summary.grid(row=1, column=0, padx=18, pady=(0, 10), sticky="ew")
        summary.grid_columnconfigure((0, 1, 2), weight=1)
        self.total_label = ctk.CTkLabel(summary, text="Queued 0", text_color=MUTED)
        self.total_label.grid(row=0, column=0, sticky="w")
        self.success_label = ctk.CTkLabel(summary, text="Completed 0", text_color=SUCCESS)
        self.success_label.grid(row=0, column=1)
        self.failed_label = ctk.CTkLabel(summary, text="Failed 0", text_color=DANGER)
        self.failed_label.grid(row=0, column=2, sticky="e")

        self.master_progress = ctk.CTkProgressBar(progress, height=14)
        self.master_progress.grid(row=2, column=0, padx=18, pady=(0, 18), sticky="ew")
        self.master_progress.set(0)

        queue_panel = ctk.CTkFrame(self.dashboard_view, fg_color=PANEL, corner_radius=8)
        queue_panel.grid(row=2, column=0, columnspan=2, padx=28, pady=(0, 24), sticky="nsew")
        queue_panel.grid_columnconfigure(0, weight=1)
        queue_panel.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(
            queue_panel,
            text="Queue",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=TEXT,
        ).grid(row=0, column=0, padx=18, pady=(16, 8), sticky="w")

        header = ctk.CTkFrame(queue_panel, fg_color=PANEL_SOFT, corner_radius=6, height=36)
        header.grid(row=1, column=0, padx=18, pady=(0, 8), sticky="ew")
        header.grid_propagate(False)
        self._configure_queue_grid(header)
        for column, text in enumerate(("Filename", "Status", "Duration", "Size Delta")):
            ctk.CTkLabel(header, text=text, text_color=MUTED, font=ctk.CTkFont(size=12, weight="bold")).grid(
                row=0, column=column, padx=10, sticky="w"
            )

        self.queue_scroll = ctk.CTkScrollableFrame(queue_panel, fg_color="transparent")
        self.queue_scroll.grid(row=2, column=0, padx=18, pady=(0, 18), sticky="nsew")
        self.queue_scroll.grid_columnconfigure(0, weight=1)

    def _build_history(self) -> None:
        self.history_view = ctk.CTkFrame(self.main, fg_color=BG, corner_radius=0)
        self.history_view.grid_columnconfigure(0, weight=1)
        self.history_view.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(self.history_view, fg_color=PANEL, corner_radius=8)
        top.grid(row=0, column=0, padx=28, pady=(12, 14), sticky="ew")
        top.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            top,
            text="Database History",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=TEXT,
        ).grid(row=0, column=0, padx=18, pady=16, sticky="w")
        ctk.CTkButton(top, text="Refresh", width=110, command=self._refresh_history).grid(
            row=0, column=1, padx=18, pady=14, sticky="e"
        )

        header = ctk.CTkFrame(self.history_view, fg_color=PANEL_SOFT, corner_radius=6, height=36)
        header.grid(row=1, column=0, padx=28, pady=(0, 8), sticky="ew")
        header.grid_propagate(False)
        self._configure_history_grid(header)
        for column, text in enumerate(("File", "Output", "Status", "Compression", "Duration", "Timestamp")):
            ctk.CTkLabel(header, text=text, text_color=MUTED, font=ctk.CTkFont(size=12, weight="bold")).grid(
                row=0, column=column, padx=8, sticky="w"
            )

        self.history_scroll = ctk.CTkScrollableFrame(self.history_view, fg_color=PANEL, corner_radius=8)
        self.history_scroll.grid(row=2, column=0, padx=28, pady=(0, 24), sticky="nsew")
        self.history_scroll.grid_columnconfigure(0, weight=1)

    def _configure_queue_grid(self, frame: ctk.CTkFrame) -> None:
        frame.grid_columnconfigure(0, weight=5, minsize=360)
        frame.grid_columnconfigure(1, weight=2, minsize=130)
        frame.grid_columnconfigure(2, weight=1, minsize=100)
        frame.grid_columnconfigure(3, weight=3, minsize=230)

    def _configure_history_grid(self, frame: ctk.CTkFrame) -> None:
        frame.grid_columnconfigure(0, weight=4, minsize=280)
        frame.grid_columnconfigure(1, weight=1, minsize=80)
        frame.grid_columnconfigure(2, weight=1, minsize=90)
        frame.grid_columnconfigure(3, weight=2, minsize=130)
        frame.grid_columnconfigure(4, weight=1, minsize=95)
        frame.grid_columnconfigure(5, weight=3, minsize=210)

    def _show_view(self, name: str) -> None:
        self.dashboard_view.grid_remove()
        self.history_view.grid_remove()

        active = ACCENT
        inactive = PANEL_SOFT
        self.dashboard_button.configure(fg_color=active if name == "dashboard" else inactive)
        self.history_button.configure(fg_color=active if name == "history" else inactive)

        if name == "history":
            self.history_view.grid(row=1, column=0, sticky="nsew")
            self._refresh_history()
        else:
            self.dashboard_view.grid(row=1, column=0, sticky="nsew")

    def _enable_drop_target(self) -> None:
        if not DND_AVAILABLE or DND_FILES is None:
            return

        try:
            self.drop_zone.drop_target_register(DND_FILES)
            self.drop_zone.dnd_bind("<<Drop>>", self._handle_drop)
            self.drop_label.drop_target_register(DND_FILES)
            self.drop_label.dnd_bind("<<Drop>>", self._handle_drop)
        except Exception:
            self.drop_label.configure(text="File and folder selectors")

    def _handle_drop(self, event) -> None:
        self._submit_indexing(parse_dropped_paths(event.data))

    def _select_files(self) -> None:
        selected = filedialog.askopenfilenames(title="Select media files")
        if selected:
            self._submit_indexing([Path(path) for path in selected])

    def _select_folder(self) -> None:
        selected = filedialog.askdirectory(title="Select media folder")
        if selected:
            self._submit_indexing([Path(selected)])

    def _select_output_dir(self) -> None:
        selected = filedialog.askdirectory(title="Select output folder")
        if selected:
            self.output_dir_var.set(selected)

    def _submit_indexing(self, paths: list[Path]) -> None:
        if not paths:
            return
        self._notify("Indexing media files...", MUTED)
        future = self.index_executor.submit(discover_media_files, paths)
        future.add_done_callback(lambda completed: self.ui_events.put(("indexed", completed)))

    def _start_ffmpeg_check(self) -> None:
        future = self.index_executor.submit(check_ffmpeg_available)
        future.add_done_callback(lambda completed: self.ui_events.put(("ffmpeg_checked", completed)))

    def _start_batch(self) -> None:
        if self.running:
            return
        if not self.queue_items:
            self._notify("Add media files before starting a batch.", WARNING)
            return

        output_dir = Path(self.output_dir_var.get()).expanduser()
        settings = ConversionSettings(
            output_format=self.output_format_var.get(),
            output_dir=output_dir,
            image_quality=int(round(float(self.quality_slider.get()))),
            strip_exif=bool(self.strip_exif_var.get()),
            video_preset=self.video_preset_var.get(),
        )

        workers = max(1, int(round(float(self.worker_slider.get()))))
        self.batch_executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="converter")
        self.active_futures.clear()
        self.running = True
        self.completed_count = 0
        self.success_count = 0
        self.failed_count = 0
        self.total_count = len(self.queue_items)
        self.master_progress.set(0)
        self.start_button.configure(state="disabled", text="Running")
        self.clear_button.configure(state="disabled")

        for item in self.queue_items.values():
            item.status = "Pending"
            item.duration_seconds = 0.0
            item.converted_size_mb = 0.0
            item.compression_ratio = 0.0
            item.error_message = ""
            item.output_path = None
            self._update_queue_row(item)
            future = self.batch_executor.submit(self._conversion_worker, item.source_path, item.task_id, settings)
            self.active_futures.append(future)

        self._update_summary()
        self._notify(f"Batch started with {workers} worker thread(s).", ACCENT)

    def _conversion_worker(self, source_path: Path, task_id: str, settings: ConversionSettings) -> None:
        self.ui_events.put(("started", task_id))
        result = self.converter.convert(source_path, settings, task_id)
        self.telemetry.log_async(result)
        self.ui_events.put(("finished", result))

    def _refresh_history(self) -> None:
        self._set_history_loading()
        future = self.telemetry.fetch_recent_async(limit=100)
        future.add_done_callback(lambda completed: self.ui_events.put(("history_loaded", completed)))

    def _process_ui_events(self) -> None:
        if self.closing:
            return

        try:
            while True:
                name, payload = self.ui_events.get_nowait()
                if name == "indexed":
                    self._handle_indexed(payload)
                elif name == "ffmpeg_checked":
                    self._handle_ffmpeg_checked(payload)
                elif name == "started":
                    self._handle_started(payload)
                elif name == "finished":
                    self._handle_finished(payload)
                elif name == "history_loaded":
                    self._handle_history_loaded(payload)
        except queue.Empty:
            pass

        self.after(50, self._process_ui_events)

    def _handle_indexed(self, future: Future) -> None:
        try:
            files = future.result()
        except Exception as exc:
            self._notify(f"Indexing failed: {exc}", DANGER)
            return

        added = 0
        for path in files:
            if path in self.queued_paths:
                continue
            item = QueueItem(source_path=path)
            try:
                item.original_size_mb = path.stat().st_size / (1024 * 1024)
            except OSError:
                continue
            self.queue_items[item.task_id] = item
            self.queued_paths.add(path)
            self._add_queue_row(item)
            added += 1

        self.total_count = len(self.queue_items)
        self._update_summary()
        self._notify(f"Added {added} file(s). Queue size: {len(self.queue_items)}.", SUCCESS if added else WARNING)

    def _handle_ffmpeg_checked(self, future: Future) -> None:
        try:
            available, detail = future.result()
        except Exception as exc:
            available, detail = False, f"FFmpeg validation failed: {exc}"

        if available:
            self.ffmpeg_status.configure(text="FFmpeg: ready", text_color=SUCCESS)
            self._notify(detail, MUTED)
        else:
            self.ffmpeg_status.configure(text="FFmpeg: unavailable", text_color=WARNING)
            self._notify(detail, WARNING)

    def _handle_started(self, task_id: str) -> None:
        item = self.queue_items.get(task_id)
        if item is None:
            return
        item.status = "Processing"
        self._update_queue_row(item)

    def _handle_finished(self, result: ConversionResult) -> None:
        item = self.queue_items.get(result.task_id)
        if item is None:
            return

        item.status = "Completed" if result.status == "SUCCESS" else "Failed"
        item.duration_seconds = result.execution_time_seconds
        item.original_size_mb = result.original_size_mb
        item.converted_size_mb = result.converted_size_mb
        item.compression_ratio = result.compression_ratio
        item.error_message = result.error_message
        item.output_path = result.output_path
        self.completed_count += 1
        if result.status == "SUCCESS":
            self.success_count += 1
        else:
            self.failed_count += 1

        self._update_queue_row(item)
        self._update_summary()

        if self.completed_count >= self.total_count:
            self.running = False
            self.start_button.configure(state="normal", text="Start Batch")
            self.clear_button.configure(state="normal")
            if self.batch_executor is not None:
                self.batch_executor.shutdown(wait=False, cancel_futures=False)
                self.batch_executor = None
            self._notify(f"Batch complete: {self.success_count} completed, {self.failed_count} failed.", SUCCESS)
            self._refresh_history()

    def _handle_history_loaded(self, future: Future) -> None:
        try:
            records = future.result()
        except Exception as exc:
            self._render_history([])
            self._notify(f"History load failed: {exc}", WARNING)
            return
        self._render_history(records)

    def _add_queue_row(self, item: QueueItem) -> None:
        row = ctk.CTkFrame(self.queue_scroll, fg_color=PANEL_ALT, corner_radius=6, height=40)
        row.grid(row=len(self.row_widgets), column=0, sticky="ew", pady=4)
        row.grid_propagate(False)
        self._configure_queue_grid(row)

        labels = {
            "name": ctk.CTkLabel(row, text=item.file_name, anchor="w", text_color=TEXT),
            "status": ctk.CTkLabel(row, text=item.status, anchor="w", text_color=STATUS_COLORS[item.status]),
            "duration": ctk.CTkLabel(row, text="0.00s", anchor="w", text_color=MUTED),
            "delta": ctk.CTkLabel(row, text=self._format_delta(item), anchor="w", text_color=MUTED),
        }

        labels["name"].grid(row=0, column=0, padx=10, sticky="ew")
        labels["status"].grid(row=0, column=1, padx=10, sticky="ew")
        labels["duration"].grid(row=0, column=2, padx=10, sticky="ew")
        labels["delta"].grid(row=0, column=3, padx=10, sticky="ew")
        self.row_widgets[item.task_id] = labels

    def _update_queue_row(self, item: QueueItem) -> None:
        labels = self.row_widgets.get(item.task_id)
        if not labels:
            return
        labels["status"].configure(text=item.status, text_color=STATUS_COLORS[item.status])
        labels["duration"].configure(text=f"{item.duration_seconds:.2f}s")
        labels["delta"].configure(text=self._format_delta(item))

    def _format_delta(self, item: QueueItem) -> str:
        if item.status == "Failed":
            return item.error_message[:80] or "Failed"
        if item.converted_size_mb <= 0:
            return f"{item.original_size_mb:.3f} MB -> --"
        return f"{item.original_size_mb:.3f} MB -> {item.converted_size_mb:.3f} MB ({item.compression_ratio:.2f}%)"

    def _set_history_loading(self) -> None:
        for child in self.history_scroll.winfo_children():
            child.destroy()
        ctk.CTkLabel(
            self.history_scroll,
            text="Loading history...",
            text_color=MUTED,
        ).grid(row=0, column=0, padx=18, pady=18, sticky="w")

    def _render_history(self, records: list[dict[str, Any]]) -> None:
        for child in self.history_scroll.winfo_children():
            child.destroy()

        if not records:
            ctk.CTkLabel(
                self.history_scroll,
                text="No conversion logs found.",
                text_color=MUTED,
            ).grid(row=0, column=0, padx=18, pady=18, sticky="w")
            return

        for index, record in enumerate(records):
            row = ctk.CTkFrame(self.history_scroll, fg_color=PANEL_ALT, corner_radius=6, height=38)
            row.grid(row=index, column=0, sticky="ew", pady=4)
            row.grid_propagate(False)
            self._configure_history_grid(row)

            status = str(record.get("status", ""))
            values = (
                str(record.get("file_name", "")),
                str(record.get("output_format", "")),
                status,
                f"{self._safe_float(record.get('compression_ratio', 0.0)):.2f}%",
                f"{self._safe_float(record.get('execution_time_seconds', 0.0)):.2f}s",
                str(record.get("timestamp", "")),
            )
            for column, value in enumerate(values):
                history_color = SUCCESS if status == "SUCCESS" else DANGER if status == "FAILED" else MUTED
                color = history_color if column == 2 else TEXT
                ctk.CTkLabel(row, text=value, text_color=color, anchor="w").grid(
                    row=0, column=column, padx=8, sticky="ew"
                )

    def _safe_float(self, value: Any) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    def _clear_queue(self) -> None:
        if self.running:
            return
        self.queue_items.clear()
        self.queued_paths.clear()
        self.row_widgets.clear()
        for child in self.queue_scroll.winfo_children():
            child.destroy()
        self.completed_count = 0
        self.success_count = 0
        self.failed_count = 0
        self.total_count = 0
        self.master_progress.set(0)
        self._update_summary()
        self._notify("Queue cleared.", MUTED)

    def _update_summary(self) -> None:
        queued = len(self.queue_items)
        self.total_label.configure(text=f"Queued {queued}")
        self.success_label.configure(text=f"Completed {self.success_count}")
        self.failed_label.configure(text=f"Failed {self.failed_count}")
        if self.total_count > 0:
            self.master_progress.set(min(1.0, self.completed_count / self.total_count))
        elif queued == 0:
            self.master_progress.set(0)

    def _notify(self, message: str, color: str = MUTED) -> None:
        self.notification_label.configure(text=message, text_color=color)

    def _on_close(self) -> None:
        self.closing = True
        if self.batch_executor is not None:
            self.batch_executor.shutdown(wait=False, cancel_futures=True)
        self.index_executor.shutdown(wait=False, cancel_futures=True)
        self.telemetry.close()
        self.destroy()


def run() -> None:
    app = MediaCoreApp()
    app.mainloop()
