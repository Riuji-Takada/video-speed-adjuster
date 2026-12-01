from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from video_speed_adjuster import (
    SUPPORTED_EXTENSIONS,
    SUPPORTED_SPEEDS,
    ProcessingCancelled,
    VideoProcessingError,
    convert_video,
    find_ffmpeg_tools,
    probe_media,
)


class VideoSpeedAdjusterApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("動画倍速変換ツール")
        self.root.geometry("900x650")
        self.root.minsize(760, 560)

        self.files: list[Path] = []
        self.output_dir = tk.StringVar(value=str(Path.home() / "Videos"))
        self.speed = tk.StringVar(value="1.5")
        self.current_status = tk.StringVar(value="動画を追加してください。")
        self.current_percent = tk.DoubleVar(value=0.0)
        self.overall_percent = tk.DoubleVar(value=0.0)
        self.event_queue: queue.Queue[tuple] = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker: threading.Thread | None = None

        self._build_ui()
        self.root.after(100, self._process_events)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=16)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(2, weight=1)

        ttk.Label(outer, text="動画倍速変換ツール", font=("Yu Gothic UI", 18, "bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 4)
        )
        ttk.Label(
            outer,
            text="複数の動画を、音声を含めて指定速度のMP4へ変換します。",
        ).grid(row=1, column=0, sticky="w", pady=(0, 14))

        files_frame = ttk.LabelFrame(outer, text="1. 入力動画", padding=10)
        files_frame.grid(row=2, column=0, sticky="nsew")
        files_frame.columnconfigure(0, weight=1)
        files_frame.rowconfigure(0, weight=1)

        self.file_tree = ttk.Treeview(
            files_frame,
            columns=("name", "status", "progress"),
            show="headings",
            selectmode="extended",
            height=9,
        )
        self.file_tree.heading("name", text="ファイル")
        self.file_tree.heading("status", text="状態")
        self.file_tree.heading("progress", text="進捗")
        self.file_tree.column("name", width=520, anchor="w")
        self.file_tree.column("status", width=110, anchor="center")
        self.file_tree.column("progress", width=70, anchor="e")
        self.file_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(files_frame, orient="vertical", command=self.file_tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.file_tree.configure(yscrollcommand=scrollbar.set)

        file_buttons = ttk.Frame(files_frame)
        file_buttons.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.add_button = ttk.Button(file_buttons, text="動画を追加...", command=self._add_files)
        self.add_button.pack(side="left")
        self.remove_button = ttk.Button(file_buttons, text="選択を削除", command=self._remove_selected)
        self.remove_button.pack(side="left", padx=(8, 0))
        self.clear_button = ttk.Button(file_buttons, text="すべて削除", command=self._clear_files)
        self.clear_button.pack(side="left", padx=(8, 0))

        settings_frame = ttk.LabelFrame(outer, text="2. 変換設定", padding=10)
        settings_frame.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        settings_frame.columnconfigure(3, weight=1)

        ttk.Label(settings_frame, text="再生速度:").grid(row=0, column=0, sticky="w")
        self.speed_combo = ttk.Combobox(
            settings_frame,
            textvariable=self.speed,
            values=[f"{value:g}" for value in SUPPORTED_SPEEDS],
            width=8,
            state="readonly",
        )
        self.speed_combo.grid(row=0, column=1, sticky="w", padx=(8, 24))
        ttk.Label(settings_frame, text="倍").grid(row=0, column=2, sticky="w", padx=(0, 24))

        ttk.Label(settings_frame, text="出力先:").grid(row=1, column=0, sticky="w", pady=(10, 0))
        self.output_entry = ttk.Entry(settings_frame, textvariable=self.output_dir)
        self.output_entry.grid(row=1, column=1, columnspan=3, sticky="ew", padx=(8, 8), pady=(10, 0))
        self.output_button = ttk.Button(settings_frame, text="選択...", command=self._choose_output_dir)
        self.output_button.grid(row=1, column=4, pady=(10, 0))

        progress_frame = ttk.LabelFrame(outer, text="3. 処理状況", padding=10)
        progress_frame.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        progress_frame.columnconfigure(1, weight=1)
        ttk.Label(progress_frame, text="現在:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Progressbar(progress_frame, variable=self.current_percent, maximum=100).grid(
            row=0, column=1, sticky="ew"
        )
        self.current_percent_label = ttk.Label(progress_frame, text="0.0%", width=8, anchor="e")
        self.current_percent_label.grid(row=0, column=2, padx=(8, 0))
        ttk.Label(progress_frame, text="全体:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(8, 0))
        ttk.Progressbar(progress_frame, variable=self.overall_percent, maximum=100).grid(
            row=1, column=1, sticky="ew", pady=(8, 0)
        )
        self.overall_percent_label = ttk.Label(progress_frame, text="0.0%", width=8, anchor="e")
        self.overall_percent_label.grid(row=1, column=2, padx=(8, 0), pady=(8, 0))
        ttk.Label(progress_frame, textvariable=self.current_status).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(8, 0)
        )

        actions = ttk.Frame(outer)
        actions.grid(row=5, column=0, sticky="ew", pady=(14, 0))
        self.start_button = ttk.Button(actions, text="変換を開始", command=self._start, width=18)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(actions, text="停止", command=self._stop, state="disabled", width=12)
        self.stop_button.pack(side="left", padx=(8, 0))
        self.open_button = ttk.Button(actions, text="出力フォルダを開く", command=self._open_output_dir)
        self.open_button.pack(side="right")

    def _add_files(self) -> None:
        patterns = " ".join(f"*{extension}" for extension in sorted(SUPPORTED_EXTENSIONS))
        selected = filedialog.askopenfilenames(
            title="動画を選択",
            filetypes=[("動画ファイル", patterns), ("すべてのファイル", "*.*")],
        )
        existing = {path.resolve() for path in self.files}
        for raw_path in selected:
            path = Path(raw_path)
            if path.resolve() in existing:
                continue
            self.files.append(path)
            existing.add(path.resolve())
            self.file_tree.insert("", "end", iid=str(len(self.files) - 1), values=(path.name, "待機中", "0.0%"))
        if self.files:
            self.current_status.set(f"{len(self.files)}件の動画を選択しています。")

    def _remove_selected(self) -> None:
        selected_indexes = sorted((int(item) for item in self.file_tree.selection()), reverse=True)
        for index in selected_indexes:
            del self.files[index]
        self._rebuild_tree()

    def _clear_files(self) -> None:
        self.files.clear()
        self._rebuild_tree()
        self.current_status.set("動画を追加してください。")

    def _rebuild_tree(self) -> None:
        self.file_tree.delete(*self.file_tree.get_children())
        for index, path in enumerate(self.files):
            self.file_tree.insert("", "end", iid=str(index), values=(path.name, "待機中", "0.0%"))

    def _choose_output_dir(self) -> None:
        selected = filedialog.askdirectory(title="出力先フォルダを選択", initialdir=self.output_dir.get())
        if selected:
            self.output_dir.set(selected)

    def _start(self) -> None:
        if not self.files:
            messagebox.showwarning("入力動画なし", "変換する動画を1件以上追加してください。")
            return
        output_text = self.output_dir.get().strip()
        if not output_text:
            messagebox.showwarning("出力先なし", "出力先フォルダを選択してください。")
            return
        output_dir = Path(output_text)
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
            ffmpeg_path, ffprobe_path = find_ffmpeg_tools()
        except (OSError, VideoProcessingError) as exc:
            messagebox.showerror("開始できません", str(exc))
            return

        self.cancel_event.clear()
        self.current_percent.set(0.0)
        self.overall_percent.set(0.0)
        self._set_running(True)
        self._rebuild_tree()
        speed = float(self.speed.get())
        files = list(self.files)
        self.worker = threading.Thread(
            target=self._run_batch,
            args=(files, output_dir, speed, ffmpeg_path, ffprobe_path),
            daemon=True,
        )
        self.worker.start()

    def _run_batch(
        self,
        files: list[Path],
        output_dir: Path,
        speed: float,
        ffmpeg_path: str,
        ffprobe_path: str,
    ) -> None:
        media_infos = []
        valid_durations: list[float] = []
        errors: list[str] = []

        for index, path in enumerate(files):
            if self.cancel_event.is_set():
                self.event_queue.put(("cancelled",))
                return
            self.event_queue.put(("file_status", index, "確認中", "0.0%"))
            try:
                info = probe_media(path, ffprobe_path)
                media_infos.append(info)
                valid_durations.append(info.duration_seconds)
                self.event_queue.put(("file_status", index, "待機中", "0.0%"))
            except VideoProcessingError as exc:
                media_infos.append(None)
                valid_durations.append(0.0)
                errors.append(f"{path.name}: {exc}")
                self.event_queue.put(("file_status", index, "エラー", "--"))

        total_duration = sum(valid_durations)
        completed_duration = 0.0
        completed_count = 0

        for index, (path, info) in enumerate(zip(files, media_infos)):
            if info is None:
                continue
            if self.cancel_event.is_set():
                self.event_queue.put(("cancelled",))
                return

            self.event_queue.put(("current_file", path.name))

            def report(percent: float, *, item_index: int = index, item_duration: float = info.duration_seconds) -> None:
                overall = (
                    (completed_duration + item_duration * percent / 100) / total_duration * 100
                    if total_duration
                    else 0.0
                )
                self.event_queue.put(("progress", item_index, percent, overall))

            try:
                result = convert_video(
                    path,
                    output_dir,
                    speed,
                    progress_callback=report,
                    cancel_event=self.cancel_event,
                    ffmpeg_path=ffmpeg_path,
                    ffprobe_path=ffprobe_path,
                    media_info=info,
                )
                completed_duration += info.duration_seconds
                completed_count += 1
                self.event_queue.put(("file_done", index, str(result.output_path)))
            except ProcessingCancelled:
                self.event_queue.put(("file_status", index, "停止", "--"))
                self.event_queue.put(("cancelled",))
                return
            except VideoProcessingError as exc:
                completed_duration += info.duration_seconds
                errors.append(f"{path.name}: {exc}")
                self.event_queue.put(("file_status", index, "エラー", "--"))

        self.event_queue.put(("finished", completed_count, len(errors), errors))

    def _process_events(self) -> None:
        try:
            while True:
                event = self.event_queue.get_nowait()
                event_type = event[0]
                if event_type == "file_status":
                    _, index, status, progress = event
                    if self.file_tree.exists(str(index)):
                        values = list(self.file_tree.item(str(index), "values"))
                        values[1:] = [status, progress]
                        self.file_tree.item(str(index), values=values)
                elif event_type == "current_file":
                    self.current_status.set(f"変換中: {event[1]}")
                elif event_type == "progress":
                    _, index, current, overall = event
                    self.current_percent.set(current)
                    self.overall_percent.set(overall)
                    self.current_percent_label.configure(text=f"{current:.1f}%")
                    self.overall_percent_label.configure(text=f"{overall:.1f}%")
                    if self.file_tree.exists(str(index)):
                        values = list(self.file_tree.item(str(index), "values"))
                        values[1:] = ["変換中", f"{current:.1f}%"]
                        self.file_tree.item(str(index), values=values)
                elif event_type == "file_done":
                    _, index, _output_path = event
                    if self.file_tree.exists(str(index)):
                        values = list(self.file_tree.item(str(index), "values"))
                        values[1:] = ["完了", "100.0%"]
                        self.file_tree.item(str(index), values=values)
                elif event_type == "cancelled":
                    self.current_status.set("処理を停止しました。")
                    self._set_running(False)
                elif event_type == "finished":
                    _, completed_count, error_count, errors = event
                    self.current_percent.set(100.0 if completed_count else 0.0)
                    self.overall_percent.set(100.0)
                    self.current_percent_label.configure(text=f"{self.current_percent.get():.1f}%")
                    self.overall_percent_label.configure(text="100.0%")
                    self.current_status.set(f"完了: {completed_count}件成功 / {error_count}件エラー")
                    self._set_running(False)
                    if errors:
                        messagebox.showwarning("変換完了（一部エラー）", "\n\n".join(errors[:6]))
                    else:
                        messagebox.showinfo("変換完了", f"{completed_count}件の動画を変換しました。")
        except queue.Empty:
            pass
        self.root.after(100, self._process_events)

    def _stop(self) -> None:
        self.cancel_event.set()
        self.stop_button.configure(state="disabled")
        self.current_status.set("停止処理中です...")

    def _set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.start_button.configure(state=state)
        self.add_button.configure(state=state)
        self.remove_button.configure(state=state)
        self.clear_button.configure(state=state)
        self.output_entry.configure(state=state)
        self.output_button.configure(state=state)
        self.speed_combo.configure(state="disabled" if running else "readonly")
        self.stop_button.configure(state="normal" if running else "disabled")

    def _open_output_dir(self) -> None:
        output_dir = Path(self.output_dir.get().strip())
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
            os.startfile(output_dir)
        except OSError as exc:
            messagebox.showerror("フォルダを開けません", str(exc))

    def _on_close(self) -> None:
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("終了確認", "変換中です。処理を停止して終了しますか？"):
                return
            self.cancel_event.set()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    app = VideoSpeedAdjusterApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
