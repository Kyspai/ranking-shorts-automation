"""TTS narration & word-synced ASS karaoke subtitle generator."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import time
import wave
from pathlib import Path
from typing import Any

import edge_tts
import requests

import config


def _format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


def _probe_audio_duration(path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    return float(data.get("format", {}).get("duration") or 0.0)


def _write_karaoke_ass(
    word_timings: list[dict[str, Any]],
    ass_out: Path,
    total_duration: float,
    words_per_line: int = 4,
) -> Path:
    """Write a 1080x1920 ASS subtitle file with glowing word-by-word highlight."""
    # ASS colors are &HAABBGGRR&
    # Bright gold/yellow highlight (#FFD700 -> &H0000D7FF&), crisp white base (#FFFFFF -> &H00FFFFFF&)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {config.WIDTH}
PlayResY: {config.HEIGHT}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Karaoke,{config.SUBTITLE_FONT_NAME},64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,2,60,60,410,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    chunks = [
        word_timings[i : i + words_per_line]
        for i in range(0, len(word_timings), words_per_line)
    ]

    for chunk in chunks:
        if not chunk:
            continue
        for active_idx, word_info in enumerate(chunk):
            start_s = float(word_info["start"])
            if active_idx + 1 < len(chunk):
                end_s = max(start_s + 0.08, float(chunk[active_idx + 1]["start"]))
            else:
                end_s = max(start_s + 0.12, float(word_info["end"]))
            end_s = min(end_s, max(total_duration, end_s))

            parts: list[str] = []
            for j, w in enumerate(chunk):
                token = str(w["word"]).replace("{", "").replace("}", "")
                if j == active_idx:
                    parts.append(r"{\c&H0000D7FF&\fscx110\fscy110}" + token + r"{\c&H00FFFFFF&\fscx100\fscy100}")
                else:
                    parts.append(token)
            line_text = " ".join(parts)
            events.append(
                f"Dialogue: 0,{_format_ass_time(start_s)},{_format_ass_time(end_s)},Karaoke,,0,0,0,,{line_text}"
            )

    ass_out.parent.mkdir(parents=True, exist_ok=True)
    ass_out.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return ass_out


async def _synthesize_edge(text: str, voice: str, audio_out: Path) -> list[dict[str, Any]]:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate="+7%", boundary="WordBoundary")
    word_timings: list[dict[str, Any]] = []

    audio_out.parent.mkdir(parents=True, exist_ok=True)
    with open(audio_out, "wb") as f:
        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                f.write(chunk["data"])
            elif ctype == "WordBoundary":
                # edge-tts offsets and durations are in 100-nanosecond ticks (1e-7 s)
                start_s = float(chunk["offset"]) / 10_000_000.0
                dur_s = float(chunk["duration"]) / 10_000_000.0
                word_timings.append({
                    "word": chunk["text"],
                    "start": start_s,
                    "end": start_s + max(dur_s, 0.08),
                })
    return word_timings


def _extract_audio_b64(data: dict[str, Any]) -> str:
    for step in reversed(data.get("steps") or []):
        if step.get("type") == "model_output":
            for item in reversed(step.get("content") or []):
                if item.get("type") == "audio" and item.get("data"):
                    return str(item["data"])
    raise RuntimeError("No audio payload found in Gemini TTS response.")


def _synthesize_gemini(text: str, voice: str, wav_out: Path) -> float:
    """Synthesize speech using Gemini 3.8 Flash TTS -> Flash-Lite TTS via REST with fast 429 failover."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set")

    endpoint = "https://generativelanguage.googleapis.com/v1beta/interactions"
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    last_err = ""

    for model_name in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"):
        payload = {
            "model": model_name,
            "input": [{
                "type": "user_input",
                "content": [{
                    "type": "text",
                    "text": text,
                    "annotations": [{
                        "type": "speech_metadata",
                        "style": "energetic, natural, conversational American YouTube Shorts narrator with lively pacing and authentic excitement",
                    }],
                }],
            }],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": voice}]},
            "store": False,
        }
        try:
            resp = requests.post(endpoint, headers=headers, json=payload, timeout=30)
            if resp.status_code == 429:
                last_err = f"{model_name} 429 quota"
                print(f"[tts] {model_name} hit 429 quota, trying next model...")
                continue
            if resp.status_code != 200:
                last_err = f"{model_name} HTTP {resp.status_code}: {resp.text[:200]}"
                continue
            b64_audio = _extract_audio_b64(resp.json())
            audio_bytes = base64.b64decode(b64_audio)
            wav_out.parent.mkdir(parents=True, exist_ok=True)
            if audio_bytes[:4] == b"RIFF":
                wav_out.write_bytes(audio_bytes)
            else:
                with wave.open(str(wav_out), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(24000)
                    wf.writeframes(audio_bytes)
            return _probe_audio_duration(wav_out)
        except Exception as exc:
            last_err = f"{model_name}: {str(exc)[:150]}"

    raise RuntimeError(last_err or "All Gemini TTS models failed.")


def _even_word_timings(text: str, duration: float) -> list[dict[str, Any]]:
    words = [w for w in text.split() if w.strip()]
    if not words:
        return []
    usable = max(duration - 0.1, 0.2)
    step = usable / len(words)
    return [
        {"word": w, "start": i * step, "end": (i + 1) * step}
        for i, w in enumerate(words)
    ]


def generate_voiceover_and_ass(
    text: str,
    audio_out: Path,
    ass_out: Path,
    engine: str = "auto",
    voice: str | None = None,
    allow_fallback: bool = True,
) -> tuple[Path, Path, float]:
    """Generate TTS audio + word-synced ASS karaoke subtitles using a single voice."""
    chosen_engine = config.get_default_tts_engine() if engine == "auto" else engine
    clean_text = " ".join(text.strip().split())
    if not clean_text:
        raise ValueError("Voiceover text cannot be empty")

    if chosen_engine == "gemini":
        chosen_voice = voice or config.GEMINI_DEFAULT_VOICE
        wav_path = audio_out.with_suffix(".wav")
        try:
            duration = _synthesize_gemini(clean_text, chosen_voice, wav_path)
            timings = _even_word_timings(clean_text, duration)
            _write_karaoke_ass(timings, ass_out, duration)
            return wav_path, ass_out, duration
        except Exception as exc:
            if not allow_fallback:
                raise
            print(f"[tts] Gemini TTS fallback to edge-tts ({str(exc)[:100]})")
            chosen_engine = "edge"
            voice = config.EDGE_DEFAULT_VOICE

    chosen_voice = voice or config.EDGE_DEFAULT_VOICE
    mp3_path = audio_out.with_suffix(".mp3")
    last_err: Exception | None = None
    timings: list[dict[str, Any]] = []
    for attempt in range(3):
        try:
            timings = asyncio.run(_synthesize_edge(clean_text, chosen_voice, mp3_path))
            last_err = None
            break
        except Exception as exc:
            last_err = exc
            time.sleep(1.5 * (attempt + 1))
    if last_err is not None:
        raise last_err
    duration = _probe_audio_duration(mp3_path)
    if not timings:
        timings = _even_word_timings(clean_text, duration)
    _write_karaoke_ass(timings, ass_out, duration)
    return mp3_path, ass_out, duration
