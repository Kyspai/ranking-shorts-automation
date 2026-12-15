"""FFmpeg 9:16 vertical ranking Shorts composer."""

from __future__ import annotations

import json
import random
import subprocess
from pathlib import Path
from typing import Any

import config
from modules.clip_fetcher import detect_climax_start, fetch_clip, probe_video
from modules.overlay_renderer import render_step_overlay
from modules.tts_engine import generate_voiceover_and_ass, synthesize_batch_gemini


def resolve_playback_order(
    ranks: list[int], order_spec: str | list[int]
) -> list[int]:
    """Determine clip reveal order; 'shuffle' mixes 2..N and keeps rank 1 last."""
    unique_sorted = sorted(set(ranks))
    if isinstance(order_spec, list):
        if sorted(order_spec) != unique_sorted:
            raise ValueError(
                f"Custom playback_order {order_spec} must contain exact ranks {unique_sorted}"
            )
        return list(order_spec)

    mode = str(order_spec).strip().lower()
    if mode == "descending":
        return list(reversed(unique_sorted))
    if mode == "shuffle":
        non_top = [r for r in unique_sorted if r != 1]
        random.shuffle(non_top)
        if len(non_top) >= 3 and non_top == list(reversed(non_top)):
            non_top[0], non_top[1] = non_top[1], non_top[0]
        if 1 in unique_sorted:
            non_top.append(1)
        return non_top
    raise ValueError(f"Unsupported playback_order: {order_spec}")


def _build_video_filter(
    width: int, height: int, has_ass: bool, ass_filename: str | None
) -> str:
    """Create FFmpeg filtergraph for scaling/padding, overlay, and optional ASS burn-in."""
    is_vertical = (width / max(height, 1)) < 0.75
    if is_vertical:
        base = (
            f"[0:v]scale={config.WIDTH}:{config.HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={config.WIDTH}:{config.HEIGHT},setsar=1,fps={config.FPS},format=yuv420p[bg]"
        )
    else:
        base = (
            f"[0:v]scale={config.WIDTH}:{config.HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={config.WIDTH}:{config.HEIGHT},boxblur=22:8,eq=brightness=-0.12[blurbg];"
            f"[0:v]scale={config.WIDTH}:-2:force_original_aspect_ratio=decrease[fg];"
            f"[blurbg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps={config.FPS},format=yuv420p[bg]"
        )

    overlay_part = f";{base};[bg][1:v]overlay=0:0" if False else f"{base};[bg][1:v]overlay=0:0"
    if has_ass and ass_filename:
        return f"{overlay_part},ass={ass_filename},format=yuv420p[vout]"
    return f"{overlay_part},format=yuv420p[vout]"


def _render_segment(
    src_video: Path,
    overlay_png: Path,
    out_segment: Path,
    work_dir: Path,
    start_sec: float,
    target_duration: float,
    has_src_audio: bool,
    src_width: int,
    src_height: int,
    tts_audio: Path | None,
    ass_path: Path | None,
    sfx_enabled: bool,
) -> Path:
    """Render one normalized 1080x1920 30fps H.264/AAC segment."""
    cmd: list[str] = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{start_sec:.3f}",
        "-t",
        f"{target_duration:.3f}",
        "-i",
        str(src_video.resolve()),
        "-loop",
        "1",
        "-t",
        f"{target_duration:.3f}",
        "-i",
        str(overlay_png.resolve()),
    ]

    # Audio input index tracking
    next_idx = 2
    if has_src_audio:
        base_audio_expr = (
            f"[0:a]aformat=sample_fmts=fltp:sample_rates={config.AUDIO_SAMPLE_RATE}:channel_layouts=stereo,"
            f"apad=whole_dur={target_duration:.3f},atrim=0:{target_duration:.3f}"
        )
    else:
        cmd.extend([
            "-f",
            "lavfi",
            "-t",
            f"{target_duration:.3f}",
            "-i",
            f"anullsrc=r={config.AUDIO_SAMPLE_RATE}:cl=stereo",
        ])
        anull_idx = next_idx
        next_idx += 1
        base_audio_expr = f"[{anull_idx}:a]"

    tts_idx: int | None = None
    if tts_audio is not None:
        cmd.extend(["-i", str(tts_audio.resolve())])
        tts_idx = next_idx
        next_idx += 1

    sfx_idx: int | None = None
    if sfx_enabled:
        cmd.extend([
            "-f",
            "lavfi",
            "-t",
            "0.18",
            "-i",
            f"sine=frequency=880:sample_rate={config.AUDIO_SAMPLE_RATE}",
        ])
        sfx_idx = next_idx
        next_idx += 1

    v_filter = _build_video_filter(
        src_width,
        src_height,
        has_ass=ass_path is not None,
        ass_filename=ass_path.name if ass_path is not None else None,
    )

    audio_filters: list[str] = []
    mix_inputs: list[str] = []

    if tts_idx is not None:
        audio_filters.append(f"{base_audio_expr},volume=0.22[base_a]")
        audio_filters.append(
            f"[{tts_idx}:a]aformat=sample_fmts=fltp:sample_rates={config.AUDIO_SAMPLE_RATE}:channel_layouts=stereo,"
            f"apad=whole_dur={target_duration:.3f},atrim=0:{target_duration:.3f},volume=1.05[tts_a]"
        )
        mix_inputs.extend(["[base_a]", "[tts_a]"])
    else:
        audio_filters.append(f"{base_audio_expr},volume=0.90[base_a]")
        mix_inputs.append("[base_a]")

    if sfx_idx is not None:
        audio_filters.append(
            f"[{sfx_idx}:a]aformat=sample_fmts=fltp:sample_rates={config.AUDIO_SAMPLE_RATE}:channel_layouts=stereo,"
            f"afade=t=out:st=0.05:d=0.12,volume=0.28,"
            f"apad=whole_dur={target_duration:.3f},atrim=0:{target_duration:.3f}[sfx_a]"
        )
        mix_inputs.append("[sfx_a]")

    if len(mix_inputs) > 1:
        audio_filters.append(
            f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:normalize=0[aout]"
        )
    else:
        audio_filters.append(f"{mix_inputs[0]}acopy[aout]")

    full_filter = f"{v_filter};{';'.join(audio_filters)}"

    cmd.extend([
        "-filter_complex",
        full_filter,
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        str(config.CRF),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(config.FPS),
        "-c:a",
        "aac",
        "-b:a",
        config.AUDIO_BITRATE,
        "-ar",
        str(config.AUDIO_SAMPLE_RATE),
        "-ac",
        "2",
        "-shortest",
        str(out_segment.resolve()),
    ])

    subprocess.run(cmd, cwd=str(work_dir), check=True, capture_output=True, text=True)
    return out_segment


def build_ranking_video(
    manifest_path: Path,
    mode_override: str | None = None,
    order_override: str | None = None,
    tts_engine: str = "auto",
    voice_override: str | None = None,
) -> dict[str, Any]:
    """Build a full 9:16 ranking Short from a project.json manifest."""
    manifest_path = Path(manifest_path).resolve()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))

    name = data.get("name") or manifest_path.stem
    mode = (mode_override or data.get("mode") or "pure").strip().lower()
    if mode not in ("pure", "voiceover"):
        raise ValueError(f"Invalid mode '{mode}'. Use 'pure' or 'voiceover'.")

    title_line1 = data.get("title_line1", "RANKING BEST")
    title_line2 = data.get("title_line2", "MOMENTS")
    highlight_words = data.get("highlight_words", title_line2)
    highlight_color = data.get("highlight_color", config.HIGHLIGHT_COLOR)
    channel_handle = data.get("channel_handle", "")
    sfx_enabled = bool(data.get("sfx_enabled", True))
    bgm_enabled = bool(data.get("bgm_enabled", True))
    bgm_override = str(data.get("bgm_track") or "").strip()
    bgm_path: Path | None = None
    if bgm_enabled:
        if bgm_override:
            cand_bgm = Path(bgm_override)
            if not cand_bgm.is_absolute():
                cand_bgm = config.BASE_DIR / cand_bgm
            if cand_bgm.exists() and cand_bgm.is_file():
                bgm_path = cand_bgm
        if bgm_path is None:
            bgm_path = config.pick_bgm_track(name)
    clips_list = data.get("clips") or []
    if not clips_list:
        raise ValueError("Manifest contains no clips.")

    clip_by_rank: dict[int, dict[str, Any]] = {int(c["rank"]): c for c in clips_list}
    total_ranks = max(clip_by_rank.keys())
    order_spec = order_override or data.get("playback_order") or "shuffle"
    play_order = resolve_playback_order(list(clip_by_rank.keys()), order_spec)

    # Lock a single voice for the entire video (Tek Ses Garantisi)
    chosen_engine = config.get_default_tts_engine() if tts_engine == "auto" else tts_engine
    locked_voice = voice_override or data.get("voice") or (
        config.GEMINI_DEFAULT_VOICE if chosen_engine == "gemini" else config.EDGE_DEFAULT_VOICE
    )

    work_dir = config.WORK_DIR / f"{name}_{mode}"
    work_dir.mkdir(parents=True, exist_ok=True)
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    revealed_map: dict[int, str] = {}
    segment_paths: list[Path] = []

    # Pre-synthesize all voiceovers before rendering so the entire video uses ONE consistent voice
    voice_tracks: dict[int, tuple[Path, Path, float]] = {}
    if mode == "voiceover":
        items_needing_tts = [
            (step_idx, rank, str(clip_by_rank[rank].get("commentary", "")).strip())
            for step_idx, rank in enumerate(play_order, start=1)
            if str(clip_by_rank[rank].get("commentary", "")).strip()
        ]
        if items_needing_tts:
            try:
                if chosen_engine == "gemini" and len(items_needing_tts) > 1:
                    voice_tracks = synthesize_batch_gemini(items_needing_tts, locked_voice, work_dir)
                else:
                    for step_idx, rank, text in items_needing_tts:
                        voice_tracks[rank] = generate_voiceover_and_ass(
                            text=text,
                            audio_out=work_dir / f"tts_{step_idx:02d}_rank_{rank}.mp3",
                            ass_out=work_dir / f"sub_{step_idx:02d}_rank_{rank}.ass",
                            engine=chosen_engine,
                            voice=locked_voice,
                            allow_fallback=False,
                        )
            except Exception as exc:
                if chosen_engine == "edge":
                    raise
                print(f"[tts] Switching entire video to single Edge voice ({config.EDGE_DEFAULT_VOICE}): {str(exc)[:100]}")
                locked_voice = config.EDGE_DEFAULT_VOICE
                voice_tracks.clear()
                for step_idx, rank, text in items_needing_tts:
                    voice_tracks[rank] = generate_voiceover_and_ass(
                        text=text,
                        audio_out=work_dir / f"tts_{step_idx:02d}_rank_{rank}.mp3",
                        ass_out=work_dir / f"sub_{step_idx:02d}_rank_{rank}.ass",
                        engine="edge",
                        voice=locked_voice,
                        allow_fallback=False,
                    )

    for step_idx, rank in enumerate(play_order, start=1):
        clip = clip_by_rank[rank]
        revealed_map[rank] = str(clip["label"])

        raw_clip_path = work_dir / f"raw_rank_{rank}.mp4"
        fetched_path = fetch_clip(str(clip["source"]), raw_clip_path, cache_dir=config.CACHE_DIR)
        meta = probe_video(fetched_path)

        requested_dur = float(clip.get("duration", 5.0))
        raw_start = clip.get("start", 0.0)
        if isinstance(raw_start, str) and raw_start.strip().lower() == "auto":
            start_sec = detect_climax_start(fetched_path, requested_dur, float(meta["duration"]))
        else:
            start_sec = float(raw_start)
        avail_dur = max(0.5, float(meta["duration"]) - start_sec)
        clip_dur = min(requested_dur, avail_dur) if meta["duration"] > 0 else requested_dur

        overlay_path = work_dir / f"overlay_{step_idx:02d}_rank_{rank}.png"
        render_step_overlay(
            title_line1=title_line1,
            title_line2=title_line2,
            highlight_words=highlight_words,
            highlight_color=highlight_color,
            total_ranks=total_ranks,
            revealed_map=revealed_map,
            active_rank=rank,
            channel_handle=channel_handle,
            out_path=overlay_path,
        )

        tts_audio: Path | None = None
        ass_path: Path | None = None
        if mode == "voiceover" and rank in voice_tracks:
            tts_audio, ass_path, tts_dur = voice_tracks[rank]
            clip_dur = max(clip_dur, tts_dur + 0.35)
            # Cap by available source video only if source is shorter; loop/clamp if needed
            if meta["duration"] > 0 and start_sec + clip_dur > meta["duration"]:
                start_sec = max(0.0, meta["duration"] - clip_dur)
                clip_dur = min(clip_dur, meta["duration"])

        seg_path = work_dir / f"seg_{step_idx:02d}_rank_{rank}.mp4"
        _render_segment(
            src_video=fetched_path,
            overlay_png=overlay_path,
            out_segment=seg_path,
            work_dir=work_dir,
            start_sec=start_sec,
            target_duration=clip_dur,
            has_src_audio=bool(meta["has_audio"]),
            src_width=int(meta["width"] or config.WIDTH),
            src_height=int(meta["height"] or config.HEIGHT),
            tts_audio=tts_audio,
            ass_path=ass_path,
            sfx_enabled=sfx_enabled,
        )
        segment_paths.append(seg_path)

    concat_list = work_dir / "concat.txt"
    concat_lines = [f"file '{p.name}'" for p in segment_paths]
    concat_list.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    out_video = config.OUTPUT_DIR / f"{name}_{mode}.mp4"
    concat_target = (work_dir / "concat_raw.mp4") if bgm_path is not None else out_video
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_list.name,
            "-c",
            "copy",
            str(concat_target.resolve()),
        ],
        cwd=str(work_dir),
        check=True,
        capture_output=True,
        text=True,
    )

    if bgm_path is not None:
        raw_meta = probe_video(concat_target)
        total_dur = max(0.5, float(raw_meta["duration"]))
        fade_out_start = max(0.0, total_dur - 0.8)
        default_vol = config.BGM_VOLUME_VOICEOVER if mode == "voiceover" else config.BGM_VOLUME_PURE
        vol = float(data["bgm_volume"]) if data.get("bgm_volume") is not None else default_vol
        sc_thresh = config.BGM_DUCK_THRESHOLD_VOICEOVER if mode == "voiceover" else config.BGM_DUCK_THRESHOLD_PURE
        sc_ratio = config.BGM_DUCK_RATIO_VOICEOVER if mode == "voiceover" else config.BGM_DUCK_RATIO_PURE
        filter_complex = (
            f"[0:a]aformat=sample_fmts=fltp:sample_rates={config.AUDIO_SAMPLE_RATE}:channel_layouts=stereo,asplit=2[main][sc];"
            f"[1:a]aformat=sample_fmts=fltp:sample_rates={config.AUDIO_SAMPLE_RATE}:channel_layouts=stereo,"
            f"atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,volume={vol},"
            f"afade=t=in:st=0:d=0.4,afade=t=out:st={fade_out_start:.3f}:d=0.8[bgm_raw];"
            f"[bgm_raw][sc]sidechaincompress=threshold={sc_thresh}:ratio={sc_ratio}:attack=20:release=300:makeup=1[bgm_ducked];"
            f"[main][bgm_ducked]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[aout]"
        )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(concat_target.resolve()),
                "-stream_loop",
                "-1",
                "-i",
                str(bgm_path.resolve()),
                "-filter_complex",
                filter_complex,
                "-map",
                "0:v",
                "-map",
                "[aout]",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                config.AUDIO_BITRATE,
                "-ar",
                str(config.AUDIO_SAMPLE_RATE),
                "-movflags",
                "+faststart",
                str(out_video.resolve()),
            ],
            cwd=str(work_dir),
            check=True,
            capture_output=True,
            text=True,
        )
        print(f"[builder] Mixed BGM track: {bgm_path.name} (vol={vol}, duck=on)")

    final_meta = probe_video(out_video)
    return {
        "output_path": str(out_video),
        "mode": mode,
        "play_order": play_order,
        "voice": locked_voice if mode == "voiceover" else None,
        "bgm_track": bgm_path.name if bgm_path else None,
        "duration": round(float(final_meta["duration"]), 2),
        "width": final_meta["width"],
        "height": final_meta["height"],
        "fps": final_meta["fps"],
        "video_codec": final_meta["video_codec"],
        "audio_codec": final_meta["audio_codec"],
        "exceeds_45s": float(final_meta["duration"]) > config.TARGET_SHORTS_MAX_SECONDS,
    }
