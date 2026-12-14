"""Autonomous US-targeted Ranking Shorts pipeline (discover -> build -> metadata -> upload)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yt_dlp

import config
from modules.clip_fetcher import fetch_clip, probe_video
from modules.video_builder import build_ranking_video
from modules.youtube_uploader import has_youtube_credentials, upload_short

TOPICS_PATH = config.BASE_DIR / "data" / "usa_topics.json"
STATE_PATH = config.BASE_DIR / "state" / "autopilot_state.json"

BANNED_TITLE_TERMS = (
    "minecraft",
    "roblox",
    "gta",
    "fifa",
    "efootball",
    "fc mobile",
    "gameplay",
    "animated",
    "animation",
    "ai generated",
    "full movie",
    "reaction compilation",
)


def _load_topics() -> list[dict[str, Any]]:
    return json.loads(TOPICS_PATH.read_text(encoding="utf-8"))


def _load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {"used_topics": [], "used_video_ids": [], "published": []}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def _save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def _select_topic(topics: list[dict[str, Any]], state: dict[str, Any], requested_slug: str | None) -> dict[str, Any]:
    if requested_slug:
        for t in topics:
            if t["slug"] == requested_slug:
                return t
        raise ValueError(f"Unknown US topic slug '{requested_slug}'. Available: {[t['slug'] for t in topics]}")

    used = set(state.get("used_topics") or [])
    for t in topics:
        if t["slug"] not in used:
            return t

    # Cycle cleanly when all topics have been used once
    state["used_topics"] = []
    return topics[0]


def _discover_real_clips(
    queries: list[str],
    used_ids: set[str],
    needed: int = 5,
) -> list[dict[str, Any]]:
    """Search YouTube and download/probe until `needed` valid real-life clips are verified."""
    verified: list[dict[str, Any]] = []
    seen_ids = set(used_ids)
    temp_dir = config.WORK_DIR / "autopilot_candidates"
    temp_dir.mkdir(parents=True, exist_ok=True)

    ydl = yt_dlp.YoutubeDL({"extract_flat": True, "quiet": True, "no_warnings": True})

    for q in queries:
        if len(verified) >= needed:
            break
        print(f"[autopilot] Searching: {q}")
        res = ydl.extract_info(f"ytsearch18:{q}", download=False)
        entries = res.get("entries") or []
        for entry in entries:
            if len(verified) >= needed:
                break
            if not entry:
                continue
            vid_id = entry.get("id") or ""
            title = (entry.get("title") or "").strip()
            dur = float(entry.get("duration") or 0.0)
            url = entry.get("url") or (f"https://www.youtube.com/watch?v={vid_id}" if vid_id else "")

            if not vid_id or vid_id in seen_ids:
                continue
            seen_ids.add(vid_id)

            low_title = title.lower()
            if any(bad in low_title for bad in BANNED_TITLE_TERMS):
                continue
            if dur and (dur < 6.0 or dur > 90.0):
                continue

            try:
                dest = temp_dir / f"{vid_id}.mp4"
                fetched = fetch_clip(url, dest, cache_dir=config.CACHE_DIR)
                meta = probe_video(fetched)
                if meta["width"] < 480 or meta["height"] < 360 or meta["duration"] < 6.0:
                    continue
                verified.append({
                    "id": vid_id,
                    "url": url,
                    "title": title,
                    "meta": meta,
                })
                print(
                    f"[autopilot] Verified ({len(verified)}/{needed}): {vid_id} "
                    f"[{meta['width']}x{meta['height']}, {meta['duration']:.1f}s] {title[:55]}"
                )
            except Exception as exc:
                print(f"[autopilot] Skipping {vid_id}: {str(exc)[:80]}")

    if len(verified) < needed:
        raise RuntimeError(f"Only found {len(verified)}/{needed} valid clips for queries: {queries}")
    return verified


def run_usa_autopilot(
    topic_slug: str | None = None,
    mode: str = "voiceover",
    order: str = "shuffle",
    tts_engine: str = "auto",
    publish: bool = False,
    privacy: str = "public",
    update_state: bool = True,
) -> dict[str, Any]:
    """Run one complete US-targeted Ranking Short production (and optional YouTube upload) cycle."""
    topics = _load_topics()
    state = _load_state()
    topic = _select_topic(topics, state, topic_slug)
    slug = topic["slug"]

    print(f"[autopilot] Selected US topic: {slug} ({topic['title_line1']} / {topic['title_line2']})")
    used_ids = set(state.get("used_video_ids") or [])
    clips_found = _discover_real_clips(topic["search_queries"], used_ids=used_ids, needed=5)

    # Map found clips to ranks 5 -> 1 (preferring highest duration/resolution or natural order)
    labels = topic["labels"]
    commentaries = topic["commentaries"]
    manifest_clips: list[dict[str, Any]] = []
    for idx in range(5):
        rank = 5 - idx
        c = clips_found[idx]
        manifest_clips.append({
            "rank": rank,
            "label": labels[idx],
            "source": c["url"],
            "start": "auto",
            "duration": 7.2 if rank == 1 else 6.4,
            "commentary": commentaries[idx],
        })

    project_name = f"usa_{slug}"
    config.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path = config.PROJECTS_DIR / f"{project_name}.json"
    manifest = {
        "name": project_name,
        "mode": mode,
        "title_line1": topic["title_line1"],
        "title_line2": topic["title_line2"],
        "highlight_words": topic["highlight_words"],
        "highlight_color": config.HIGHLIGHT_COLOR,
        "playback_order": order,
        "channel_handle": "",
        "sfx_enabled": True,
        "clips": manifest_clips,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    render_res = build_ranking_video(
        manifest_path=manifest_path,
        mode_override=mode,
        order_override=order,
        tts_engine=tts_engine,
    )

    yt_title = topic["yt_title"]
    yt_tags = topic.get("yt_tags") or ["shorts", "ranking", "caughtoncamera"]
    hashtags = " ".join(f"#{t.lstrip('#')}" for t in yt_tags[:6])
    yt_description = (
        f"Ranking the craziest {topic['title_line2'].lower()} caught on camera — "
        f"did #1 deserve the top spot? Comment your #1 below!\n\n{hashtags}"
    )

    meta_out = config.OUTPUT_DIR / f"{project_name}_meta.json"
    yt_meta = {
        "slug": slug,
        "title": yt_title,
        "description": yt_description,
        "tags": yt_tags,
        "defaultLanguage": "en-US",
        "defaultAudioLanguage": "en-US",
        "render": render_res,
    }

    upload_res: dict[str, Any] | None = None
    if publish:
        if not has_youtube_credentials():
            raise RuntimeError(
                "publish=True requested, but YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET / YOUTUBE_REFRESH_TOKEN are not set."
            )
        print(f"[autopilot] Uploading to YouTube Shorts (privacy={privacy}, lang=en-US)...")
        upload_res = upload_short(
            video_path=Path(render_res["output_path"]),
            title=yt_title,
            description=yt_description,
            tags=yt_tags,
            privacy=privacy,
            default_language="en-US",
        )
        yt_meta["upload"] = upload_res
        print(f"[autopilot] Published: {upload_res['url']}")

    meta_out.write_text(json.dumps(yt_meta, indent=2, ensure_ascii=False), encoding="utf-8")

    if update_state:
        if slug not in state["used_topics"]:
            state["used_topics"].append(slug)
        for c in clips_found:
            if c["id"] not in state["used_video_ids"]:
                state["used_video_ids"].append(c["id"])
        state["published"].append({
            "slug": slug,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "output_path": render_res["output_path"],
            "duration": render_res["duration"],
            "youtube_url": upload_res["url"] if upload_res else None,
        })
        _save_state(state)

    return {
        "slug": slug,
        "manifest_path": str(manifest_path),
        "meta_path": str(meta_out),
        "render": render_res,
        "upload": upload_res,
    }
