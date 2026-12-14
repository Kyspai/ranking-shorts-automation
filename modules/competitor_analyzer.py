"""YouTube Shorts competitor analyzer and viral ranking idea generator."""

from __future__ import annotations

import json
import os
import re
import statistics
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yt_dlp

import config
from modules.clip_fetcher import get_ytdlp_cookiefile

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "at", "for", "with",
    "is", "are", "was", "were", "be", "this", "that", "it", "from", "by", "as",
    "you", "your", "i", "my", "we", "they", "these", "those", "ever", "all",
    "shorts", "short", "youtube", "viral", "video",
}


def normalize_channel_shorts_url(channel: str) -> str:
    """Normalize a channel @handle, ID, or URL to its YouTube /shorts tab URL."""
    raw = channel.strip().rstrip("/")
    if raw.startswith("http://") or raw.startswith("https://"):
        base = re.sub(r"/(videos|shorts|streams|playlists|community|featured)$", "", raw)
        return f"{base}/shorts"
    if raw.startswith("@"):
        return f"https://www.youtube.com/{raw}/shorts"
    if raw.startswith("UC") and len(raw) >= 20:
        return f"https://www.youtube.com/channel/{raw}/shorts"
    return f"https://www.youtube.com/@{raw}/shorts"


def _safe_slug(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", text.strip()).strip("_")
    return slug[:64] or "channel"


def _extract_ngrams(titles: list[str], n: int = 2) -> list[tuple[str, int]]:
    counts: Counter[str] = Counter()
    for title in titles:
        words = [
            w for w in re.findall(r"[a-zA-Z0-9']+", title.lower())
            if w not in STOPWORDS and len(w) > 1
        ]
        for i in range(len(words) - n + 1):
            counts[" ".join(words[i : i + n])] += 1
    return counts.most_common(12)


def _generate_template_ideas(outliers: list[dict[str, Any]], top_bigrams: list[tuple[str, int]]) -> list[dict[str, str]]:
    """Generate actionable English 2-line ranking ideas from competitor outlier patterns."""
    ideas: list[dict[str, str]] = []
    seen_titles: set[str] = set()

    # Derive topic ideas directly from top outlier themes
    for item in outliers[:6]:
        title = item["title"]
        cleaned = re.sub(r"#\w+", "", title).strip()
        cleaned = re.sub(r"[\|\[\]\(\)]", " ", cleaned)
        words = [w for w in cleaned.split() if len(w) > 1]
        if len(words) < 2:
            continue
        topic_core = " ".join(words[-3:] if len(words) >= 3 else words).upper()
        line1 = "RANKING THE CRAZIEST"
        line2 = topic_core[:26]
        full = f"{line1} {line2}"
        if full not in seen_titles:
            seen_titles.add(full)
            ideas.append({
                "title_line1": line1,
                "title_line2": line2,
                "highlight_words": line2,
                "inspiration": f"Outlier ({item['outlier_ratio']}x median): {title}",
            })

    # Add bigram-driven ranking formulas
    prefixes = [
        "RANKING FUNNIEST",
        "RANKING UNREAL",
        "RANKING INSANE",
        "TOP 6 WILDEST",
    ]
    for idx, (bg, count) in enumerate(top_bigrams[:4]):
        line1 = prefixes[idx % len(prefixes)]
        line2 = bg.upper()
        full = f"{line1} {line2}"
        if full not in seen_titles:
            seen_titles.add(full)
            ideas.append({
                "title_line1": line1,
                "title_line2": line2,
                "highlight_words": line2,
                "inspiration": f"Recurring winning phrase ({count}x in top titles): '{bg}'",
            })

    # Always ensure high-RPM evergreen global ranking fallbacks if list is short
    fallbacks = [
        ("RANKING CRAZIEST", "NEAR MISSES", "NEAR MISSES", "High-retention dashcam/traffic evergreen"),
        ("RANKING FUNNIEST", "FOOTBALL MOMENTS", "FOOTBALL MOMENTS", "Global sports highlight evergreen"),
        ("RANKING SMARTEST", "ANIMAL ESCAPES", "ANIMAL ESCAPES", "Broad family-friendly global Shorts niche"),
        ("RANKING WILDEST", "INSTANT KARMA", "INSTANT KARMA", "High replay & comment-bait ranking angle"),
    ]
    for l1, l2, hw, reason in fallbacks:
        if len(ideas) >= 8:
            break
        full = f"{l1} {l2}"
        if full not in seen_titles:
            seen_titles.add(full)
            ideas.append({
                "title_line1": l1,
                "title_line2": l2,
                "highlight_words": hw,
                "inspiration": reason,
            })

    return ideas[:10]


def _enrich_ideas_with_gemini(channel_name: str, outliers: list[dict[str, Any]]) -> list[dict[str, str]] | None:
    """Optionally enrich topic ideas with Gemini when GEMINI_API_KEY is configured."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key or not outliers:
        return None
    try:
        from google import genai

        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        titles_block = "\n".join(
            f"- {o['title']} ({o['views']:,} views, {o['outlier_ratio']}x median)"
            for o in outliers[:10]
        )
        prompt = (
            f"Analyze these top outlier YouTube Shorts from {channel_name} and output 6 original, "
            f"high-CTR English ranking Short title pairs as JSON array of objects with keys "
            f"title_line1, title_line2, highlight_words, inspiration. "
            f"Keep title_line1 and title_line2 short (2-3 words each, ALL CAPS).\n\n{titles_block}"
        )
        interaction = client.interactions.create(
            model="gemini-3.5-flash-lite",
            input=prompt,
            response_format={"type": "text", "mime_type": "application/json"},
            store=False,
        )
        parsed = json.loads(interaction.output_text)
        if isinstance(parsed, list) and parsed:
            return parsed[:8]
    except Exception:
        return None
    return None


def analyze_channel(channel: str, limit: int = 30, output_dir: Path | None = None) -> dict[str, Any]:
    """Fetch a channel's Shorts metadata via yt-dlp and compute a competitor breakdown."""
    url = normalize_channel_shorts_url(channel)
    cookiefile = get_ytdlp_cookiefile()
    ydl_opts: dict[str, Any] = {
        "extract_flat": True,
        "playlistend": limit,
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
    }
    if cookiefile:
        ydl_opts["cookiefile"] = cookiefile

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    entries = info.get("entries") or []
    channel_title = info.get("channel") or info.get("uploader") or info.get("title") or channel

    videos: list[dict[str, Any]] = []
    for entry in entries:
        if not entry:
            continue
        vid_id = entry.get("id") or ""
        views = int(entry.get("view_count") or 0)
        videos.append({
            "id": vid_id,
            "title": entry.get("title") or "",
            "views": views,
            "duration": entry.get("duration"),
            "url": entry.get("url") or (f"https://www.youtube.com/shorts/{vid_id}" if vid_id else ""),
        })

    # YouTube's /shorts flat-playlist omits view_count; hydrate entries concurrently when missing
    missing_indices = [i for i, v in enumerate(videos) if v["views"] == 0 and v["url"]]
    if missing_indices:
        def _hydrate(idx: int) -> tuple[int, dict[str, Any]]:
            item_url = videos[idx]["url"]
            opts: dict[str, Any] = {"quiet": True, "no_warnings": True, "skip_download": True}
            if cookiefile:
                opts["cookiefile"] = cookiefile
            try:
                with yt_dlp.YoutubeDL(opts) as item_ydl:
                    meta = item_ydl.extract_info(item_url, download=False)
                return idx, meta or {}
            except Exception:
                return idx, {}

        with ThreadPoolExecutor(max_workers=6) as pool:
            for idx, meta in pool.map(_hydrate, missing_indices):
                if meta:
                    videos[idx]["views"] = int(meta.get("view_count") or 0)
                    videos[idx]["duration"] = meta.get("duration") or videos[idx]["duration"]
                    if not videos[idx]["title"] and meta.get("title"):
                        videos[idx]["title"] = meta["title"]

    view_values = [v["views"] for v in videos if v["views"] > 0]
    median_views = float(statistics.median(view_values)) if view_values else 0.0
    mean_views = float(statistics.mean(view_values)) if view_values else 0.0

    for v in videos:
        v["outlier_ratio"] = round(v["views"] / median_views, 2) if median_views > 0 else 0.0

    sorted_videos = sorted(videos, key=lambda x: x["views"], reverse=True)
    outliers = [v for v in sorted_videos if v["outlier_ratio"] >= 1.5] or sorted_videos[:5]
    top_titles = [v["title"] for v in sorted_videos[: max(5, len(sorted_videos) // 2)]]
    top_bigrams = _extract_ngrams(top_titles, n=2)
    top_unigrams = _extract_ngrams(top_titles, n=1)

    ideas = _enrich_ideas_with_gemini(channel_title, outliers) or _generate_template_ideas(
        outliers, top_bigrams
    )

    report = {
        "channel_input": channel,
        "channel_name": channel_title,
        "shorts_url": url,
        "total_fetched": len(videos),
        "median_views": round(median_views, 1),
        "mean_views": round(mean_views, 1),
        "top_videos": sorted_videos[:10],
        "outliers": outliers[:10],
        "recurring_bigrams": [{"phrase": p, "count": c} for p, c in top_bigrams],
        "recurring_keywords": [{"word": w, "count": c} for w, c in top_unigrams],
        "recommended_ideas": ideas,
    }

    out_dir = output_dir or config.REPORTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = _safe_slug(channel_title or channel)

    json_path = out_dir / f"{slug}_breakdown.json"
    md_path = out_dir / f"{slug}_breakdown.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    md_path.write_text(_format_markdown_report(report), encoding="utf-8")

    report["report_json"] = str(json_path)
    report["report_md"] = str(md_path)
    return report


def _format_markdown_report(report: dict[str, Any]) -> str:
    lines = [
        f"# Competitor Breakdown: {report['channel_name']}",
        "",
        f"- **Source URL:** {report['shorts_url']}",
        f"- **Videos Analyzed:** {report['total_fetched']}",
        f"- **Median Views:** {report['median_views']:,.0f}",
        f"- **Mean Views:** {report['mean_views']:,.0f}",
        "",
        "## Top Performing Shorts (Outliers)",
        "",
        "| Views | Outlier | Title | URL |",
        "|---:|---:|---|---|",
    ]
    for v in report["top_videos"]:
        safe_title = v["title"].replace("|", "/")
        lines.append(
            f"| {v['views']:,} | {v['outlier_ratio']}x | {safe_title} | {v['url']} |"
        )

    lines.extend(["", "## Recurring Title Patterns", ""])
    if report["recurring_bigrams"]:
        for b in report["recurring_bigrams"]:
            lines.append(f"- `{b['phrase']}` ({b['count']}x)")
    else:
        lines.append("- No strong bigram repeats found in sample.")

    lines.extend(["", "## Generated Ranking Video Ideas", ""])
    for i, idea in enumerate(report["recommended_ideas"], start=1):
        lines.append(
            f"{i}. **{idea['title_line1']} / `{idea['title_line2']}`** — _{idea['inspiration']}_"
        )

    return "\n".join(lines) + "\n"
