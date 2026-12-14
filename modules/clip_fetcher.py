"""Clip downloading (local paths & URLs via yt-dlp) and ffprobe inspection."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yt_dlp

import config


def get_ytdlp_cookiefile() -> str | None:
    """Resolve an optional Netscape cookies.txt path for yt-dlp.

    Supports:
      1. YTDLP_COOKIES_FILE env var pointing to an existing file
      2. YOUTUBE_COOKIES env var containing raw or base64-encoded Netscape cookies
      3. Local cookies.txt at the project root
    """
    explicit = os.environ.get("YTDLP_COOKIES_FILE", "").strip()
    if explicit:
        exp_path = Path(explicit)
        if exp_path.exists() and exp_path.stat().st_size > 0:
            return str(exp_path)

    raw = os.environ.get("YOUTUBE_COOKIES", "").strip()
    if raw:
        text = raw
        if "# Netscape HTTP Cookie File" not in raw and "\t" not in raw:
            try:
                decoded = base64.b64decode(raw, validate=False).decode("utf-8", errors="ignore")
                if "\t" in decoded or "youtube.com" in decoded:
                    text = decoded
            except Exception:
                pass
        config.WORK_DIR.mkdir(parents=True, exist_ok=True)
        cookie_path = config.WORK_DIR / "yt_cookies.txt"
        cookie_path.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        if cookie_path.exists() and cookie_path.stat().st_size > 0:
            return str(cookie_path)

    local_cookies = config.BASE_DIR / "cookies.txt"
    if local_cookies.exists() and local_cookies.stat().st_size > 0:
        return str(local_cookies)

    return None


def is_url(source: str) -> bool:
    s = source.strip().lower()
    return s.startswith("http://") or s.startswith("https://")


def fetch_clip(source: str, dest_path: Path, cache_dir: Path | None = None) -> Path:
    """Resolve a local video file or download a remote video URL to dest_path."""
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    if not is_url(source):
        src_path = Path(source)
        if not src_path.exists():
            raise FileNotFoundError(f"Local clip source not found: {source}")
        if src_path.resolve() != dest_path.resolve():
            shutil.copy2(src_path, dest_path)
        return dest_path

    # Check cache first to avoid re-downloading identical URLs
    cache_file: Path | None = None
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        url_hash = hashlib.sha256(source.strip().encode("utf-8")).hexdigest()[:16]
        cache_file = cache_dir / f"{url_hash}.mp4"
        if cache_file.exists() and cache_file.stat().st_size > 0:
            shutil.copy2(cache_file, dest_path)
            return dest_path

    out_template = str(dest_path.with_suffix("")) + ".%(ext)s"
    ydl_opts: dict[str, Any] = {
        "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b/best",
        "merge_output_format": "mp4",
        "outtmpl": out_template,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "remote_components": ["ejs:github"],
        "js_runtimes": {"node": {}, "deno": {}},
        "extractor_args": {"youtube": {"player_client": ["tv", "web", "android_vr"]}},
    }
    cookiefile = get_ytdlp_cookiefile()
    if cookiefile:
        ydl_opts["cookiefile"] = cookiefile

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([source])
    except yt_dlp.utils.DownloadError as exc:
        if "Requested format is not available" not in str(exc):
            raise
        fallback_opts = dict(ydl_opts)
        fallback_opts["format"] = "b/bv*+ba/best"
        fallback_opts["extractor_args"] = {"youtube": {"player_client": ["web_safari", "mweb", "web"]}}
        with yt_dlp.YoutubeDL(fallback_opts) as ydl:
            ydl.download([source])

    if not dest_path.exists():
        # Fallback if yt-dlp saved under another extension before remux
        candidates = list(dest_path.parent.glob(f"{dest_path.stem}.*"))
        if not candidates:
            raise RuntimeError(f"yt-dlp completed but no output file found for {source}")
        downloaded = candidates[0]
        if downloaded.suffix.lower() != ".mp4":
            shutil.move(str(downloaded), str(dest_path))

    if cache_file is not None and dest_path.exists():
        shutil.copy2(dest_path, cache_file)

    return dest_path


def probe_video(path: Path) -> dict[str, Any]:
    """Inspect video metadata using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)

    streams = data.get("streams", [])
    fmt = data.get("format", {})

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    width = int(video_stream.get("width", 0)) if video_stream else 0
    height = int(video_stream.get("height", 0)) if video_stream else 0
    codec_name = video_stream.get("codec_name", "") if video_stream else ""

    duration = float(fmt.get("duration") or (video_stream or {}).get("duration") or 0.0)

    fps = 30.0
    if video_stream and video_stream.get("r_frame_rate"):
        num_str, _, den_str = video_stream["r_frame_rate"].partition("/")
        try:
            num, den = float(num_str), float(den_str or 1.0)
            if den > 0:
                fps = num / den
        except ValueError:
            pass

    return {
        "width": width,
        "height": height,
        "duration": duration,
        "fps": round(fps, 3),
        "video_codec": codec_name,
        "has_audio": audio_stream is not None,
        "audio_codec": audio_stream.get("codec_name", "") if audio_stream else "",
    }


def detect_climax_start(path: Path, target_duration: float, total_duration: float) -> float:
    """Estimate the best clip start time so the loudest climax moment lands ~65% into the window."""
    if total_duration <= 0 or total_duration <= target_duration:
        return 0.0

    max_start = max(0.0, total_duration - target_duration)
    fallback = round(max_start * 0.5, 2)

    try:
        import numpy as np

        sample_rate = 4000
        cmd = [
            "ffmpeg",
            "-v",
            "quiet",
            "-i",
            str(path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-f",
            "s16le",
            "-",
        ]
        res = subprocess.run(cmd, capture_output=True, check=True)
        samples = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32)
        num_secs = len(samples) // sample_rate
        if num_secs < 3:
            return fallback

        blocks = samples[: num_secs * sample_rate].reshape(num_secs, sample_rate)
        rms = np.sqrt(np.mean(blocks ** 2, axis=1))

        min_idx = min(int(max(1, total_duration * 0.2)), num_secs - 1)
        peak_sec = int(min_idx + np.argmax(rms[min_idx:])) + 0.5
        start = max(0.0, min(peak_sec - target_duration * 0.65, max_start))
        return round(float(start), 2)
    except Exception:
        return fallback
