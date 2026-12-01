from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


SUPPORTED_SPEEDS = (1.1, 1.15, 1.2, 1.25, 1.5, 1.75, 2.0)
SUPPORTED_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".avi",
    ".mkv",
    ".webm",
    ".m4v",
    ".wmv",
    ".mpg",
    ".mpeg",
    ".ts",
    ".mts",
    ".m2ts",
}


class VideoProcessingError(RuntimeError):
    pass


class ProcessingCancelled(VideoProcessingError):
    pass


@dataclass(frozen=True)
class MediaInfo:
    duration_seconds: float
    has_audio: bool


@dataclass(frozen=True)
class ConversionResult:
    input_path: Path
    output_path: Path
    duration_seconds: float


ProgressCallback = Callable[[float], None]


def _hidden_process_options() -> dict[str, object]:
    if os.name != "nt":
        return {}
    return {"creationflags": subprocess.CREATE_NO_WINDOW}


def find_ffmpeg_tools() -> tuple[str, str]:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise VideoProcessingError(
            "FFmpegが見つかりません。FFmpegをインストールし、ffmpegとffprobeをPATHに追加してください。"
        )
    return ffmpeg, ffprobe


def probe_media(input_path: Path, ffprobe_path: str | None = None) -> MediaInfo:
    if not input_path.is_file():
        raise VideoProcessingError(f"入力ファイルが見つかりません: {input_path}")

    if ffprobe_path is None:
        _, ffprobe_path = find_ffmpeg_tools()

    command = [
        ffprobe_path,
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type,duration",
        "-of",
        "json",
        str(input_path),
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            **_hidden_process_options(),
        )
    except OSError as exc:
        raise VideoProcessingError(f"動画情報を取得できませんでした: {exc}") from exc

    if completed.returncode != 0:
        detail = completed.stderr.strip() or "対応していない、または破損した動画の可能性があります。"
        raise VideoProcessingError(f"動画情報を取得できませんでした: {detail}")

    try:
        data = json.loads(completed.stdout)
        streams = data.get("streams", [])
        duration_text = data.get("format", {}).get("duration")
        if not duration_text:
            duration_text = next(
                (stream.get("duration") for stream in streams if stream.get("duration")),
                None,
            )
        duration = float(duration_text)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise VideoProcessingError("動画の長さを取得できませんでした。") from exc

    if duration <= 0:
        raise VideoProcessingError("動画の長さが0秒のため処理できません。")

    has_audio = any(stream.get("codec_type") == "audio" for stream in streams)
    return MediaInfo(duration_seconds=duration, has_audio=has_audio)


def make_output_path(input_path: Path, output_dir: Path, speed: float) -> Path:
    speed_label = f"{speed:g}"
    candidate = output_dir / f"{input_path.stem}_{speed_label}x.mp4"
    sequence = 2
    while candidate.exists() or _temporary_path_for(candidate).exists():
        candidate = output_dir / f"{input_path.stem}_{speed_label}x_{sequence}.mp4"
        sequence += 1
    return candidate


def _temporary_path_for(output_path: Path) -> Path:
    # Keep .mp4 as the last suffix so FFmpeg can infer the output container.
    return output_path.with_name(f".{output_path.stem}.part{output_path.suffix}")


def build_ffmpeg_command(
    ffmpeg_path: str,
    input_path: Path,
    temporary_output: Path,
    speed: float,
    has_audio: bool,
) -> list[str]:
    if speed not in SUPPORTED_SPEEDS:
        raise ValueError(f"未対応の速度です: {speed}")

    video_filter = f"scale=trunc(iw/2)*2:trunc(ih/2)*2,setpts=PTS/{speed:g}"
    command = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(input_path),
        "-map",
        "0:v:0",
    ]
    if has_audio:
        command.extend(["-map", "0:a:0", "-filter:a", f"atempo={speed:g}"])

    command.extend(
        [
            "-filter:v",
            video_filter,
            "-map_metadata",
            "0",
            "-sn",
            "-dn",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
        ]
    )
    if has_audio:
        command.extend(["-c:a", "aac", "-b:a", "192k"])

    command.extend(
        [
            "-fps_mode",
            "vfr",
            "-movflags",
            "+faststart",
            "-avoid_negative_ts",
            "make_zero",
            "-progress",
            "pipe:1",
            "-nostats",
            str(temporary_output),
        ]
    )
    return command


def convert_video(
    input_path: Path,
    output_dir: Path,
    speed: float,
    *,
    progress_callback: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    ffmpeg_path: str | None = None,
    ffprobe_path: str | None = None,
    media_info: MediaInfo | None = None,
) -> ConversionResult:
    if ffmpeg_path is None or ffprobe_path is None:
        detected_ffmpeg, detected_ffprobe = find_ffmpeg_tools()
        ffmpeg_path = ffmpeg_path or detected_ffmpeg
        ffprobe_path = ffprobe_path or detected_ffprobe

    if media_info is None:
        media_info = probe_media(input_path, ffprobe_path)

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = make_output_path(input_path, output_dir, speed)
    temporary_output = _temporary_path_for(output_path)
    expected_duration = media_info.duration_seconds / speed
    command = build_ffmpeg_command(
        ffmpeg_path,
        input_path,
        temporary_output,
        speed,
        media_info.has_audio,
    )

    startupinfo = None
    if os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW

    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            startupinfo=startupinfo,
            **_hidden_process_options(),
        )
    except OSError as exc:
        raise VideoProcessingError(f"FFmpegを開始できませんでした: {exc}") from exc

    stderr_lines: queue.Queue[str] = queue.Queue()

    def collect_stderr() -> None:
        assert process.stderr is not None
        for stderr_line in process.stderr:
            stderr_lines.put(stderr_line.rstrip())

    stderr_thread = threading.Thread(target=collect_stderr, daemon=True)
    stderr_thread.start()

    if progress_callback:
        progress_callback(0.0)

    cancelled = False
    try:
        assert process.stdout is not None
        for line in process.stdout:
            if cancel_event and cancel_event.is_set():
                cancelled = True
                process.terminate()
                break

            key, separator, value = line.strip().partition("=")
            if not separator:
                continue
            if key in {"out_time_us", "out_time_ms"}:
                try:
                    output_seconds = int(value) / 1_000_000
                except ValueError:
                    continue
                percent = min(99.9, max(0.0, output_seconds / expected_duration * 100))
                if progress_callback:
                    progress_callback(percent)
            elif key == "progress" and value == "end":
                if progress_callback:
                    progress_callback(100.0)

        if cancelled:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            raise ProcessingCancelled("処理を停止しました。")

        return_code = process.wait()
        stderr_thread.join(timeout=1)
        if return_code != 0:
            errors: list[str] = []
            while not stderr_lines.empty():
                errors.append(stderr_lines.get())
            detail = "\n".join(errors[-8:]).strip() or f"終了コード: {return_code}"
            raise VideoProcessingError(f"動画変換に失敗しました。\n{detail}")

        temporary_output.replace(output_path)
        if progress_callback:
            progress_callback(100.0)
        return ConversionResult(input_path, output_path, media_info.duration_seconds)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        stderr_thread.join(timeout=2)
        if temporary_output.exists():
            # Windows can keep the output handle briefly after process exit.
            for attempt in range(10):
                try:
                    temporary_output.unlink()
                    break
                except OSError:
                    if attempt == 9:
                        break
                    time.sleep(0.1)
