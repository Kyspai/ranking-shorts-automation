"""Autonomous US-targeted Ranking Shorts pipeline with viral outlier radar & clip-aware scripting."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yt_dlp

import config
from modules.clip_fetcher import detect_climax_start, fetch_clip, get_ytdlp_cookiefile, probe_video
from modules.competitor_analyzer import analyze_channel
from modules.video_builder import build_ranking_video
from modules.youtube_uploader import has_youtube_credentials, post_hook_comment, upload_short

TOPICS_PATH = config.BASE_DIR / "data" / "usa_topics.json"
COMPETITORS_PATH = config.BASE_DIR / "data" / "competitor_channels.json"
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
    "captain tsubasa",
    "ctdt",
    "dream team",
    "anime",
    "video game",
    "cartoon",
    "fortnite",
    "valorant",
    "pubg",
    "call of duty",
    "warzone",
    "apex legends",
    "overwatch",
    "headshot",
    "no scope",
    "commercial",
    "sponsored",
    "promo",
    "formula 1",
    "formula one",
    "premier league",
    "champions league",
    "super bowl",
    "touchdown",
    "interception",
    "highlights",
    "broadcast",
    "fox sports",
    "cbs sports",
    "nbc sports",
)
BANNED_TITLE_REGEX = re.compile(
    r"\b(ad|ads|advert|advertisement|nfl|nba|mlb|nhl|f1|ufc|wwe|espn|nascar|uefa|cod|csgo|cs2|tfue)\b",
    re.IGNORECASE,
)


def _load_topics() -> list[dict[str, Any]]:
    return json.loads(TOPICS_PATH.read_text(encoding="utf-8"))


def _save_topics(topics: list[dict[str, Any]]) -> None:
    TOPICS_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOPICS_PATH.write_text(json.dumps(topics, indent=2, ensure_ascii=False), encoding="utf-8")


def _load_competitors() -> list[str]:
    if not COMPETITORS_PATH.exists():
        return ["@DailyDoseOfInternet", "@FailArmy", "@PeopleAreAwesome"]
    return json.loads(COMPETITORS_PATH.read_text(encoding="utf-8"))


def _load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {"used_topics": [], "used_video_ids": [], "published": []}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def _save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def _fetch_public_stats(video_id: str) -> dict[str, Any] | None:
    """Read public view/like/comment counts for one of our Shorts via yt-dlp (no extra OAuth scope)."""
    opts: dict[str, Any] = {"quiet": True, "no_warnings": True, "skip_download": True}
    cookiefile = get_ytdlp_cookiefile()
    if cookiefile:
        opts["cookiefile"] = cookiefile
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/shorts/{video_id}", download=False)
        return {
            "views": int(info.get("view_count") or 0),
            "likes": int(info.get("like_count") or 0),
            "comments": int(info.get("comment_count") or 0),
            "title": str(info.get("title") or ""),
        }
    except Exception as exc:
        print(f"[memory] Stats fetch failed for {video_id}: {str(exc)[:80]}")
        return None


def _refresh_performance(state: dict[str, Any]) -> None:
    """Update every published entry in state with fresh public stats and its age in hours."""
    now = datetime.now(timezone.utc)
    for entry in state.get("published") or []:
        url = str(entry.get("youtube_url") or "")
        vid = url.rstrip("/").rsplit("/", 1)[-1] if url else ""
        if not vid:
            continue
        stats = _fetch_public_stats(vid)
        if not stats:
            continue
        try:
            published_at = datetime.fromisoformat(str(entry.get("timestamp_utc")))
            age_h = round((now - published_at).total_seconds() / 3600, 1)
        except Exception:
            age_h = None
        entry["stats"] = {**stats, "age_hours": age_h, "checked_utc": now.isoformat()}
        if not entry.get("yt_title"):
            entry["yt_title"] = stats["title"]
        print(f"[memory] {vid} ({entry.get('slug')}): {stats['views']:,} views after {age_h}h")


def _build_performance_context(state: dict[str, Any], min_age_hours: float = 24.0) -> str:
    """Summarize this channel's own winners and losers so Gemini learns from real results."""
    matured = [
        e for e in state.get("published") or []
        if e.get("stats") and (e["stats"].get("age_hours") or 0) >= min_age_hours
    ]
    if not matured:
        return ""
    matured.sort(key=lambda e: int(e["stats"]["views"]), reverse=True)
    best_views = int(matured[0]["stats"]["views"])

    def _fmt(e: dict[str, Any]) -> str:
        s = e["stats"]
        hook = e.get("hook_comment") or ""
        line = f"- '{e.get('yt_title') or s.get('title')}' (topic={e.get('slug')}, {s['views']:,} views, {s.get('likes', 0)} likes)"
        return line + (f" | hook comment: '{hook}'" if hook else "")

    winners = [e for e in matured if int(e["stats"]["views"]) >= max(300, best_views * 0.5)][:3]
    losers = [e for e in matured if int(e["stats"]["views"]) < max(100, best_views * 0.1) and e not in winners][:3]

    parts = ["OUR CHANNEL'S REAL RESULTS (learn from them):"]
    if winners:
        parts.append("WINNERS - copy their title style, energy and topic angle:")
        parts.extend(_fmt(e) for e in winners)
    if losers:
        parts.append("FLOPS - avoid their title style and angle:")
        parts.extend(_fmt(e) for e in losers)
    return "\n".join(parts) if (winners or losers) else ""


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s[:40] or "viral_topic"


def _synthesize_topics_from_outliers(
    outliers: list[dict[str, Any]],
    existing_slugs: set[str],
    count: int,
) -> list[dict[str, Any]]:
    """Generate fresh US ranking topic specs from competitor outliers (Gemini or template fallback)."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key and outliers:
        try:
            from google import genai

            client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta", "timeout": 120000})
            summary_lines = "\n".join(
                f"- [{o['channel']}] {o['title']} ({o['views']:,} views, {o['outlier_ratio']}x median)"
                for o in outliers[:15]
            )
            prompt = (
                f"You are a viral US YouTube Shorts producer. Based on these high-performing outlier Shorts:\n"
                f"{summary_lines}\n\n"
                f"Create {count} brand-new, advertiser-friendly US ranking Short topics (real-life saves, reflexes, "
                f"animal intelligence, unbelievable luck, or trick shots — NO gaming/violence). "
                f"Avoid slugs already used: {sorted(existing_slugs)}.\n"
                f"Return a JSON array of objects, each with exact keys:\n"
                f"- slug (snake_case)\n"
                f"- title_line1 (2 words ALL CAPS, e.g. 'RANKING CRAZIEST')\n"
                f"- title_line2 (2-3 words ALL CAPS, e.g. 'BEACH RESCUES')\n"
                f"- highlight_words (exact match of title_line2)\n"
                f"- search_queries (array of 2 YouTube #shorts search queries)\n"
                f"- labels (array of 5 crisp 2-word fallback labels)\n"
                f"- commentaries (array of 5 short US English fallback sentences for ranks 5..1)\n"
                f"- yt_title (high-CTR English title under 75 chars with #shorts)\n"
                f"- yt_tags (array of 6 lowercase tags without #)"
            )
            interaction = client.interactions.create(
                model="gemini-3.5-flash-lite",
                input=prompt,
                response_format={"type": "text", "mime_type": "application/json"},
                store=False,
            )
            parsed = json.loads(interaction.output_text)
            valid: list[dict[str, Any]] = []
            if isinstance(parsed, list):
                for item in parsed:
                    if not isinstance(item, dict):
                        continue
                    slug = _slugify(str(item.get("slug") or item.get("title_line2") or ""))
                    if not slug or slug in existing_slugs:
                        continue
                    if not (
                        isinstance(item.get("search_queries"), list)
                        and len(item["search_queries"]) >= 1
                        and isinstance(item.get("labels"), list)
                        and len(item["labels"]) == 5
                        and isinstance(item.get("commentaries"), list)
                        and len(item["commentaries"]) == 5
                    ):
                        continue
                    item["slug"] = slug
                    existing_slugs.add(slug)
                    valid.append(item)
            if valid:
                return valid[:count]
        except Exception as exc:
            print(f"[radar] Gemini topic synthesis fallback ({str(exc)[:80]})")

    # Deterministic outlier-driven template fallback (works without GEMINI_API_KEY)
    generated: list[dict[str, Any]] = []
    for idx, o in enumerate(outliers):
        if len(generated) >= count:
            break
        raw_title = re.sub(r"#\w+", "", str(o.get("title") or "")).strip()
        words = [w for w in re.findall(r"[A-Za-z]+", raw_title) if len(w) > 2]
        if len(words) < 2:
            continue
        core = " ".join(words[:2]).upper()
        slug = _slugify(f"viral_{core}_{idx}")
        if slug in existing_slugs:
            continue
        existing_slugs.add(slug)
        query_base = " ".join(words[:4]).lower()
        generated.append({
            "slug": slug,
            "title_line1": "RANKING UNREAL",
            "title_line2": core,
            "highlight_words": core,
            "search_queries": [
                f"{query_base} caught on camera #shorts",
                f"unbelievable {query_base} #shorts",
            ],
            "labels": ["Wild Start", "Close Call", "Quick Move", "Shocking Twist", "Pure Legend"],
            "commentaries": [
                f"Starting at number five, watch how fast this {core.lower()} moment unfolds.",
                "At number four, split second timing turns chaos into pure amazement.",
                "Number three proves you always have to keep your eyes open.",
                "Coming in at number two, nobody expected it to end like this.",
                f"And taking number one, the craziest {core.lower()} clip caught on camera.",
            ],
            "yt_title": f"Ranking Unreal {core.title()} Caught On Camera 🤯 #shorts",
            "yt_tags": ["shorts", "caughtoncamera", "unbelievable", "ranking", "viral", "usa"],
        })
    return generated


def refresh_viral_topics(count: int = 5, dry_run: bool = False) -> list[dict[str, Any]]:
    """Scan competitor channels for high-outlier Shorts and append new viral topics."""
    competitors = _load_competitors()
    existing = _load_topics()
    existing_slugs = {t["slug"] for t in existing}

    all_outliers: list[dict[str, Any]] = []
    for ch in competitors:
        try:
            print(f"[radar] Scanning competitor {ch}...")
            report = analyze_channel(ch, limit=12)
            picks = [v for v in report.get("outliers", []) if v.get("outlier_ratio", 0) >= 1.5]
            if not picks:
                picks = report.get("top_videos", [])[:3]
            for v in picks[:4]:
                all_outliers.append({
                    "channel": ch,
                    "title": v.get("title", ""),
                    "views": int(v.get("views") or 0),
                    "outlier_ratio": float(v.get("outlier_ratio") or 1.0),
                })
        except Exception as exc:
            print(f"[radar] Competitor {ch} skipped: {str(exc)[:80]}")

    all_outliers.sort(key=lambda x: (x["outlier_ratio"], x["views"]), reverse=True)
    print(f"[radar] Collected {len(all_outliers)} competitor outlier signals.")

    new_topics = _synthesize_topics_from_outliers(all_outliers, existing_slugs, count=count)
    if new_topics and not dry_run:
        existing.extend(new_topics)
        _save_topics(existing)
        print(f"[radar] Appended {len(new_topics)} new viral topics to {TOPICS_PATH}.")
    return new_topics


def _select_topic(
    topics: list[dict[str, Any]],
    state: dict[str, Any],
    requested_slug: str | None,
) -> dict[str, Any]:
    if requested_slug:
        for t in topics:
            if t["slug"] == requested_slug:
                return t
        raise ValueError(f"Unknown US topic slug '{requested_slug}'. Available: {[t['slug'] for t in topics]}")

    used = set(state.get("used_topics") or [])
    unused = [t for t in topics if t["slug"] not in used]

    # Auto-refill topic bank from competitor outliers when queue gets low
    if len(unused) < 3:
        print(f"[autopilot] Unused topic queue low ({len(unused)} left); running Competitor Outlier Radar...")
        added = refresh_viral_topics(count=5, dry_run=False)
        if added:
            topics = _load_topics()
            unused = [t for t in topics if t["slug"] not in used]

    if unused:
        return unused[0]

    state["used_topics"] = []
    return topics[0]


def _discover_real_clips(
    queries: list[str],
    used_ids: set[str],
    needed: int = config.AUTOPILOT_CLIP_COUNT,
) -> list[dict[str, Any]]:
    """Search YouTube, sort candidates by view_count descending, and verify top clips."""
    candidates: list[dict[str, Any]] = []
    seen_ids = set(used_ids)
    ydl_opts: dict[str, Any] = {"extract_flat": True, "quiet": True, "no_warnings": True}
    cookiefile = get_ytdlp_cookiefile()
    if cookiefile:
        ydl_opts["cookiefile"] = cookiefile
    ydl = yt_dlp.YoutubeDL(ydl_opts)

    def _collect_from_query(q_str: str) -> None:
        print(f"[autopilot] Searching: {q_str}")
        res = ydl.extract_info(f"ytsearch30:{q_str}", download=False)
        for entry in res.get("entries") or []:
            if not entry:
                continue
            vid_id = entry.get("id") or ""
            title = (entry.get("title") or "").strip()
            dur = float(entry.get("duration") or 0.0)
            views = int(entry.get("view_count") or 0)
            url = entry.get("url") or (f"https://www.youtube.com/watch?v={vid_id}" if vid_id else "")

            if not vid_id or vid_id in seen_ids:
                continue
            seen_ids.add(vid_id)

            low_title = title.lower()
            if any(bad in low_title for bad in BANNED_TITLE_TERMS) or BANNED_TITLE_REGEX.search(title):
                continue
            if dur and (dur < 6.0 or dur > 60.0):
                continue

            candidates.append({
                "id": vid_id,
                "url": url,
                "title": title,
                "views": views,
                "dur": dur,
            })

    for q in queries:
        _collect_from_query(q)

    # Auto-broaden overly specific queries (e.g. strip 'caught on camera' / '#shorts') if pool is too thin
    if len(candidates) < needed * 2:
        broad_queries: list[str] = []
        for q in queries:
            cleaned = re.sub(r"(?i)(?:\bcaught on camera\b|#shorts\b|\bshorts\b)", "", q)
            cleaned = " ".join(cleaned.split())
            if cleaned and cleaned.lower() not in {x.lower() for x in queries} and cleaned not in broad_queries:
                broad_queries.append(cleaned)
            short_q = " ".join(cleaned.split()[:3])
            if short_q and len(short_q.split()) >= 2 and short_q not in broad_queries:
                broad_queries.append(short_q)
        for bq in broad_queries:
            if len(candidates) >= needed * 3:
                break
            _collect_from_query(bq)

    # Prefer proven (>=50K views) tight single-action Shorts (<=28s) first; everything else by view_count.
    # The view floor stops near-zero-view random uploads from jumping the queue just for being short.
    candidates.sort(
        key=lambda x: (
            0 if (x["dur"] and 6.0 <= x["dur"] <= 28.0 and x["views"] >= 50_000) else 1,
            -x["views"],
        )
    )
    print(f"[autopilot] Ranked {len(candidates)} candidate clips by view_count (top={candidates[0]['views']:,} views)" if candidates else "[autopilot] No candidates found")

    hd_clips: list[dict[str, Any]] = []
    sd_fallback: list[dict[str, Any]] = []
    max_attempts = max(needed * 3, 15)
    attempts = 0
    temp_dir = config.WORK_DIR / "autopilot_candidates"
    temp_dir.mkdir(parents=True, exist_ok=True)

    for cand in candidates:
        if len(hd_clips) >= needed:
            break
        if attempts >= max_attempts and len(hd_clips) + len(sd_fallback) >= needed:
            break
        attempts += 1
        vid_id = cand["id"]
        try:
            dest = temp_dir / f"{vid_id}.mp4"
            fetched = fetch_clip(cand["url"], dest, cache_dir=config.CACHE_DIR)
            meta = probe_video(fetched)
            if meta["width"] < 480 or meta["height"] < 360 or meta["duration"] < 6.0:
                continue
            item = {
                "id": vid_id,
                "url": cand["url"],
                "title": cand["title"],
                "views": cand["views"],
                "local_path": fetched,
                "meta": meta,
            }
            is_hd = min(meta["width"], meta["height"]) >= 720
            if is_hd:
                hd_clips.append(item)
                tier = "HD"
            else:
                sd_fallback.append(item)
                tier = "SD fallback"
            print(
                f"[autopilot] Verified [{tier}] (HD={len(hd_clips)}/{needed}, SD={len(sd_fallback)}): {vid_id} "
                f"[{meta['width']}x{meta['height']}, {meta['duration']:.1f}s, {cand['views']:,} views] "
                f"{cand['title'][:50]}"
            )
        except Exception as exc:
            print(f"[autopilot] Skipping {vid_id}: {str(exc)[:80]}")

    verified = hd_clips[:needed]
    if len(verified) < needed:
        verified.extend(sd_fallback[: needed - len(verified)])
    sd_used = max(0, len(verified) - min(len(hd_clips), needed))
    hd_used = len(verified) - sd_used
    print(f"[autopilot] Selected {len(verified)}/{needed} clips (HD={hd_used}, SD fallback={sd_used})")

    if len(verified) < needed:
        raise RuntimeError(f"Only found {len(verified)}/{needed} valid clips for queries: {queries}")
    return verified


def _build_timestamped_contact_sheet(
    video_path: Path,
    total_dur: float,
    out_jpg: Path,
    cols: int = 6,
    rows: int = 4,
) -> bytes | None:
    """Create a 6x4 timestamped contact sheet across the clip so Gemini can pick exact start/end."""
    from PIL import Image, ImageDraw, ImageFont

    total_tiles = cols * rows
    tile_dir = out_jpg.parent / f"tiles_{video_path.stem}"
    tile_dir.mkdir(parents=True, exist_ok=True)
    for old in tile_dir.glob("*.jpg"):
        old.unlink()

    start_t = min(0.3, total_dur * 0.05)
    end_t = max(start_t + 0.5, total_dur - 0.3)
    span = max(0.5, end_t - start_t)
    fps_val = total_tiles / span

    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{start_t:.2f}",
                "-t",
                f"{span:.2f}",
                "-i",
                str(video_path),
                "-vf",
                f"fps={fps_val:.4f},scale=256:-2",
                "-frames:v",
                str(total_tiles),
                str(tile_dir / "tile_%02d.jpg"),
            ],
            check=True,
            capture_output=True,
        )
        tile_files = sorted(tile_dir.glob("tile_*.jpg"))[:total_tiles]
        if not tile_files:
            return None

        sample = Image.open(tile_files[0])
        tw, th = sample.size
        sample.close()

        sheet = Image.new("RGB", (tw * cols, th * rows), (12, 12, 12))
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.truetype(config.LABEL_FONT_PATH, size=22) if config.LABEL_FONT_PATH else ImageFont.load_default()

        for idx, tf in enumerate(tile_files):
            r = idx // cols
            c = idx % cols
            x0, y0 = c * tw, r * th
            with Image.open(tf) as im:
                sheet.paste(im.resize((tw, th)), (x0, y0))
            ts = start_t + (idx + 0.5) * (span / len(tile_files))
            ts = min(ts, total_dur)
            label = f"{ts:.1f}s"
            bbox = draw.textbbox((0, 0), label, font=font)
            lw, lh = bbox[2] - bbox[0], bbox[3] - bbox[1]
            draw.rectangle([x0 + 4, y0 + 4, x0 + lw + 14, y0 + lh + 12], fill=(0, 0, 0))
            draw.text((x0 + 9, y0 + 6), label, font=font, fill=(255, 225, 0))

        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out_jpg, format="JPEG", quality=85)
        return out_jpg.read_bytes()
    except Exception:
        return None


def _strip_json_fences(raw_text: str) -> str:
    txt = (raw_text or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
        txt = re.sub(r"\s*```$", "", txt)
    return txt.strip()


def _parse_and_validate_ai_script(
    raw_text: str,
    clips: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    """Parse Gemini Vision JSON, normalize 1-based indices if needed, and anchor payoff windows."""
    try:
        parsed = json.loads(_strip_json_fences(raw_text))
    except Exception as exc:
        return None, f"invalid JSON ({str(exc)[:80]})"

    if not isinstance(parsed, dict):
        return None, f"expected JSON object, got {type(parsed).__name__}"

    ordered = parsed.get("ordered_clips")
    if not isinstance(ordered, list) or len(ordered) != len(clips):
        actual = len(ordered) if isinstance(ordered, list) else type(ordered).__name__
        return None, f"ordered_clips must have {len(clips)} items, got {actual}"

    raw_indices: list[int] = []
    for item in ordered:
        if not isinstance(item, dict):
            return None, "ordered_clips item is not an object"
        try:
            raw_indices.append(int(item.get("clip_index", -1)))
        except (TypeError, ValueError):
            return None, f"non-integer clip_index={item.get('clip_index')!r}"

    # Auto-normalize 1-based clip_index ({1..5} -> {0..4}) if returned by the model
    if set(raw_indices) == set(range(1, len(clips) + 1)):
        for item in ordered:
            item["clip_index"] = int(item["clip_index"]) - 1

    seen_idx: set[int] = set()
    seen_rank: set[int] = set()
    for item in ordered:
        c_idx = int(item.get("clip_index", -1))
        try:
            rk = int(item.get("rank", -1))
        except (TypeError, ValueError):
            return None, f"non-integer rank={item.get('rank')!r}"
        lbl = str(item.get("label") or "").strip()
        comm = str(item.get("commentary") or "").strip()
        if c_idx not in range(len(clips)):
            return None, f"invalid clip_index={c_idx}"
        if rk not in range(1, len(clips) + 1):
            return None, f"invalid rank={rk}"
        if not lbl or not comm:
            return None, f"missing label or commentary for clip_index={c_idx}"

        total_dur = float(clips[c_idx]["meta"]["duration"])
        raw_start = float(item.get("start_sec", 0.0))
        raw_end = float(item.get("end_sec", raw_start + 7.0))
        # Add +1.0s post-payoff reaction buffer and anchor end_s so payoff is never cut mid-action
        end_s = max(min(total_dur, raw_end + 1.0), min(total_dur, 6.5))
        win = max(6.5, min(8.8, end_s - max(0.0, raw_start)))
        start_s = max(0.0, end_s - win)
        win = min(win, max(0.5, total_dur - start_s))
        item["start_sec"] = round(start_s, 2)
        item["duration"] = round(win, 2)

        seen_idx.add(c_idx)
        seen_rank.add(rk)

    if len(seen_idx) != len(clips) or len(seen_rank) != len(clips):
        return None, f"duplicate/missing clip_index={sorted(seen_idx)} or rank={sorted(seen_rank)}"

    # Keep total duration <= AUTOPILOT_MAX_TOTAL_SECONDS while preserving end_s payoffs (trim from start_sec)
    total_win = sum(float(it["duration"]) for it in ordered)
    max_total = float(getattr(config, "AUTOPILOT_MAX_TOTAL_SECONDS", 33.5))
    if total_win > max_total:
        excess = total_win - max_total
        for it in ordered:
            trim = min(excess, max(0.0, float(it["duration"]) - 6.0))
            if trim > 0:
                it["start_sec"] = round(float(it["start_sec"]) + trim, 2)
                it["duration"] = round(float(it["duration"]) - trim, 2)
                excess -= trim

    return parsed, None


def _generate_clip_aware_script(
    topic: dict[str, Any],
    clips: list[dict[str, Any]],
    performance_context: str = "",
) -> dict[str, Any] | None:
    """Use Gemini Vision on each clip's 6x4 timestamped contact sheet to pick start/end, labels & script."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("[autopilot] Gemini Vision skipped: missing GEMINI_API_KEY")
        return None

    try:
        from google import genai

        frame_dir = config.WORK_DIR / "script_frames"
        input_blocks: list[dict[str, Any]] = []
        clip_lines: list[str] = []

        for idx, c in enumerate(clips):
            dur = float(c["meta"]["duration"])
            jpg_bytes = _build_timestamped_contact_sheet(
                c["local_path"], dur, frame_dir / f"sheet_{c['id']}.jpg"
            )
            clip_lines.append(
                f"Clip {idx}: total_duration={dur:.1f}s, title='{c['title']}', views={c['views']:,}"
            )
            if jpg_bytes:
                input_blocks.append({"type": "text", "text": f"Clip {idx} 24-frame timestamped timeline (0s to {dur:.1f}s):"})
                input_blocks.append({
                    "type": "image",
                    "data": base64.b64encode(jpg_bytes).decode("ascii"),
                    "mime_type": "image/jpeg",
                })

        n_clips = len(clips)
        prompt = (
            f"You are directing a viral US YouTube Ranking Short titled "
            f"'{topic['title_line1']} {topic['title_line2']}'.\n"
            f"Here are the {n_clips} verified clips:\n" + "\n".join(clip_lines) + "\n\n"
            + (f"{performance_context}\n\n" if performance_context else "")
            + f"Read the yellow timestamps (e.g. '12.4s') on each 6x4 contact sheet carefully. "
            f"Return a JSON object with:\n"
            f"1) 'ordered_clips': array of exactly {n_clips} objects covering clip_index 0..{n_clips - 1}, ranked {n_clips} down to 1 "
            f"(rank 1 MUST be the most shocking/impressive clip):\n"
            f"   - clip_index (int 0..{n_clips - 1})\n"
            f"   - rank (int 1..{n_clips}, unique)\n"
            f"   - start_sec (float >= 0, right before the buildup/action starts)\n"
            f"   - end_sec (float <= total_duration, MUST be STRICTLY AFTER the save/catch/escape/payoff is 100% "
            f"COMPLETE plus reaction — NEVER cut mid-action! Choose end_sec - start_sec between 6.5 and 8.5 seconds)\n"
            f"   - label (2 crisp words describing what actually happens in THAT clip)\n"
            f"   - commentary (9-13 words punchy US English narration specifically describing THAT clip. "
            f"CRITICAL: NEVER start any line with filler like 'At number four...', 'Coming in at...', or 'Starting off...'. "
            f"Start IMMEDIATELY in the first 3 words with the shocking action itself, e.g. 'He caught the falling kid in half a second.' — "
            f"only mention 'number one' naturally on rank 1!)\n"
            f"2) 'yt_title': high-CTR English title under 75 chars ending with #shorts.\n"
            f"3) 'hook_comment': 1 short, natural, debate-sparking US English top comment "
            f"(under 140 chars, no hashtags, max 1 emoji) referencing specific ranks (like #1 vs #2) to drive replies."
        )
        input_blocks.insert(0, {"type": "text", "text": prompt})

        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta", "timeout": 120000})
        models_to_try = ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3-flash-preview"]

        for model_name in models_to_try:
            try:
                interaction = client.interactions.create(
                    model=model_name,
                    input=input_blocks,
                    response_format={"type": "text", "mime_type": "application/json"},
                    store=False,
                )
                raw_text = getattr(interaction, "output_text", None) or ""
                parsed, err_reason = _parse_and_validate_ai_script(raw_text, clips)
                if parsed is not None:
                    win_summary = ", ".join(
                        f"#{it['rank']}=clip{it['clip_index']}[{it['start_sec']:.1f}..{it['start_sec'] + it['duration']:.1f}s]"
                        for it in sorted(parsed["ordered_clips"], key=lambda x: -int(x["rank"]))
                    )
                    print(f"[autopilot] Gemini Vision ({model_name}) directed cuts: {win_summary}")
                    return parsed
                print(f"[autopilot] Gemini Vision ({model_name}) rejected output: {err_reason}")
            except Exception as exc:
                print(f"[autopilot] Gemini Vision ({model_name}) request failed: {str(exc)[:100]}")

        print("[autopilot] Clip-aware script fallback: all Vision attempts failed")
        return None
    except Exception as exc:
        print(f"[autopilot] Clip-aware script fallback ({str(exc)[:100]})")
        return None


def _build_hook_comment(
    topic: dict[str, Any],
    manifest_clips: list[dict[str, Any]],
    ai_script: dict[str, Any] | None,
) -> str:
    """Return a short debate-sparking US English hook comment, using AI output or deterministic fallback."""
    if ai_script:
        raw = " ".join(str(ai_script.get("hook_comment") or "").split()).strip()
        if raw and len(raw) <= 220:
            return raw

    by_rank = {int(c.get("rank", 0)): str(c.get("label") or "").strip() for c in manifest_clips}
    r1 = by_rank.get(1) or "#1"
    r2 = by_rank.get(2) or "#2"
    slug = str(topic.get("slug") or "")

    templates = [
        f"Wait, did {r1} really beat {r2} for #1? Let me know your order",
        f"Unpopular opinion: {r2} should have been #1 over {r1}. Agree or disagree?",
        f"That #{1} ({r1}) was unreal — which rank actually surprised you the most?",
        f"Be honest, did #1 deserve the crown or did {r2} get robbed?",
        f"Replayed {r1} three times already. What’s your honest #1?",
        f"Hot take: #2 and #1 should swap spots. Drop your ranking below",
    ]
    idx = int(hashlib.md5(slug.encode("utf-8")).hexdigest(), 16) % len(templates)
    return templates[idx][:220]


def _hours_since_last_publish(state: dict[str, Any]) -> float | None:
    """Return hours elapsed since the most recent published YouTube Short in state."""
    now = datetime.now(timezone.utc)
    latest_ts: datetime | None = None
    for entry in state.get("published") or []:
        if not entry.get("youtube_url"):
            continue
        raw_ts = str(entry.get("timestamp_utc") or "").strip()
        if not raw_ts:
            continue
        try:
            dt = datetime.fromisoformat(raw_ts)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if latest_ts is None or dt > latest_ts:
                latest_ts = dt
        except ValueError:
            continue
    if latest_ts is None:
        return None
    return max(0.0, (now - latest_ts).total_seconds() / 3600.0)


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

    min_hours = float(getattr(config, "MIN_HOURS_BETWEEN_PUBLISHES", 10.0))
    if publish and not topic_slug and min_hours > 0:
        elapsed_h = _hours_since_last_publish(state)
        if elapsed_h is not None and elapsed_h < min_hours:
            print(
                f"[autopilot] Skipping publish: last upload was {elapsed_h:.1f}h ago "
                f"(< {min_hours:.1f}h spacing guard)."
            )
            return {
                "skipped": True,
                "reason": "min_publish_spacing",
                "hours_since_last": round(elapsed_h, 2),
            }
    try:
        _refresh_performance(state)
    except Exception as exc:
        print(f"[memory] Performance refresh skipped: {str(exc)[:80]}")
    performance_context = _build_performance_context(state)
    if performance_context:
        print("[memory] Feeding channel winners/flops into Gemini:\n" + performance_context)
    used_ids = set(state.get("used_video_ids") or [])
    clip_count = int(getattr(config, "AUTOPILOT_CLIP_COUNT", 4))
    max_topic_tries = 1 if topic_slug else 3
    topic: dict[str, Any] | None = None
    slug = ""
    clips_found: list[dict[str, Any]] = []
    last_clip_err: Exception | None = None

    for attempt_idx in range(max_topic_tries):
        candidate_topic = _select_topic(topics, state, topic_slug)
        candidate_slug = candidate_topic["slug"]
        print(f"[autopilot] Selected US topic: {candidate_slug} ({candidate_topic['title_line1']} / {candidate_topic['title_line2']})")
        try:
            clips_found = _discover_real_clips(candidate_topic["search_queries"], used_ids=used_ids, needed=clip_count)
            topic = candidate_topic
            slug = candidate_slug
            break
        except RuntimeError as exc:
            last_clip_err = exc
            print(f"[autopilot] Topic '{candidate_slug}' had insufficient clips ({exc}); skipping to next topic...")
            if candidate_slug not in state["used_topics"]:
                state["used_topics"].append(candidate_slug)
            if update_state:
                _save_state(state)
            if attempt_idx == max_topic_tries - 1:
                raise

    if topic is None:
        raise last_clip_err or RuntimeError("Failed to select a valid topic with enough clips.")

    # Compute each clip's climax window upfront for both Gemini Vision & FFmpeg render
    for idx, c in enumerate(clips_found):
        target_dur = 8.0 if idx == clip_count - 1 else 7.2
        c["target_dur"] = target_dur
        c["start_sec"] = detect_climax_start(c["local_path"], target_dur, float(c["meta"]["duration"]))

    ai_script = _generate_clip_aware_script(topic, clips_found, performance_context)
    manifest_clips: list[dict[str, Any]] = []

    if ai_script:
        for item in ai_script["ordered_clips"]:
            c = clips_found[int(item["clip_index"])]
            rk = int(item["rank"])
            dur = float(item["duration"])
            start_s = float(item["start_sec"])
            manifest_clips.append({
                "rank": rk,
                "label": str(item["label"]).strip(),
                "source": c["url"],
                "start": start_s,
                "duration": dur,
                "commentary": str(item["commentary"]).strip(),
            })
        yt_title = str(ai_script.get("yt_title") or topic["yt_title"]).strip()
    else:
        labels = topic["labels"][-clip_count:]
        commentaries = topic["commentaries"][-clip_count:]
        for idx in range(clip_count):
            rank = clip_count - idx
            c = clips_found[idx]
            dur = 8.0 if rank == 1 else 7.2
            start_s = detect_climax_start(c["local_path"], dur, float(c["meta"]["duration"]))
            manifest_clips.append({
                "rank": rank,
                "label": labels[idx],
                "source": c["url"],
                "start": start_s,
                "duration": dur,
                "commentary": commentaries[idx],
            })
        yt_title = topic["yt_title"]

    project_name = f"usa_{slug}"
    config.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path = config.PROJECTS_DIR / f"{project_name}.json"
    manifest = {
        "name": project_name,
        "mode": mode,
        "title_line1": topic["title_line1"],
        "title_line2": topic["title_line2"],
        "highlight_words": topic["highlight_words"],
        "highlight_color": config.pick_accent_color(slug),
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

    yt_tags = topic.get("yt_tags") or ["shorts", "ranking", "caughtoncamera"]
    hashtags = " ".join(f"#{t.lstrip('#')}" for t in yt_tags[:6])
    yt_description = (
        f"Ranking the craziest {topic['title_line2'].lower()} caught on camera — "
        f"did #1 deserve the top spot? Comment your #1 below!\n\n{hashtags}"
    )
    hook_comment = _build_hook_comment(topic, manifest_clips, ai_script)

    meta_out = config.OUTPUT_DIR / f"{project_name}_meta.json"
    yt_meta = {
        "slug": slug,
        "title": yt_title,
        "description": yt_description,
        "hook_comment": hook_comment,
        "tags": yt_tags,
        "defaultLanguage": "en-US",
        "defaultAudioLanguage": "en-US",
        "used_ai_script": ai_script is not None,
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

        if upload_res.get("video_id"):
            time.sleep(4)
            try:
                comment_res = post_hook_comment(upload_res["video_id"], hook_comment)
                yt_meta["comment"] = comment_res
                print(f"[autopilot] Posted hook comment: {comment_res['text']}")
            except Exception as exc:
                yt_meta["comment_error"] = str(exc)
                print(f"[autopilot] Hook comment warning: {exc}")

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
            "mode": mode,
            "yt_title": yt_title,
            "hook_comment": hook_comment,
        })
        _save_state(state)

    return {
        "slug": slug,
        "manifest_path": str(manifest_path),
        "meta_path": str(meta_out),
        "render": render_res,
        "upload": upload_res,
    }
