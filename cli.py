"""CLI entrypoint for Ranking Shorts Automation."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import config
from modules.autopilot import refresh_viral_topics, run_usa_autopilot
from modules.competitor_analyzer import analyze_channel
from modules.video_builder import build_ranking_video


def _cmd_analyze(args: argparse.Namespace) -> int:
    print(f"[analyze] Inspecting Shorts from: {args.channel} (limit={args.limit})")
    report = analyze_channel(args.channel, limit=args.limit)

    print(f"\nChannel: {report['channel_name']} ({report['total_fetched']} Shorts)")
    print(f"Median Views: {report['median_views']:,.0f} | Mean Views: {report['mean_views']:,.0f}\n")

    print("Top Outliers:")
    for item in report["top_videos"][:5]:
        print(f"  - {item['views']:>10,} ({item['outlier_ratio']:>4}x) | {item['title'][:65]}")

    print("\nRecommended 2-Line Ranking Ideas:")
    for idx, idea in enumerate(report["recommended_ideas"][:5], start=1):
        print(f"  {idx}. {idea['title_line1']} / {idea['title_line2']}")

    print(f"\nSaved JSON: {report['report_json']}")
    print(f"Saved MD:   {report['report_md']}")
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    config.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = config.PROJECTS_DIR / f"{args.project_name}.json"
    if out_path.exists() and not args.force:
        print(f"Project already exists: {out_path} (use --force to overwrite)", file=sys.stderr)
        return 1

    template = {
        "name": args.project_name,
        "mode": args.mode,
        "title_line1": "RANKING BEST",
        "title_line2": "FOOTBALL MOMENTS",
        "highlight_words": "FOOTBALL MOMENTS",
        "highlight_color": config.HIGHLIGHT_COLOR,
        "playback_order": "shuffle",
        "channel_handle": "",
        "sfx_enabled": True,
        "clips": [
            {
                "rank": 5,
                "label": "Last Minute Save",
                "source": "https://www.tiktok.com/@example/video/1",
                "start": 0,
                "duration": 5.5,
                "commentary": "Starting off at number five, an unreal goal line clearance.",
            },
            {
                "rank": 4,
                "label": "Nutmeg Magic",
                "source": "https://www.tiktok.com/@example/video/2",
                "start": 0,
                "duration": 5.5,
                "commentary": "Number four leaves the defender completely frozen.",
            },
            {
                "rank": 3,
                "label": "Bicycle Kick",
                "source": "https://www.tiktok.com/@example/video/3",
                "start": 0,
                "duration": 5.5,
                "commentary": "At number three, pure acrobatic perfection.",
            },
            {
                "rank": 2,
                "label": "Red Card Chaos",
                "source": "https://www.tiktok.com/@example/video/4",
                "start": 0,
                "duration": 5.5,
                "commentary": "Number two turns chaotic in seconds.",
            },
            {
                "rank": 1,
                "label": "Instant Karma",
                "source": "https://www.tiktok.com/@example/video/5",
                "start": 0,
                "duration": 6.0,
                "commentary": "And at number one, the fastest instant karma ever caught on camera.",
            },
        ],
    }
    out_path.write_text(json.dumps(template, indent=2), encoding="utf-8")
    print(f"Created project manifest: {out_path}")
    return 0


def _print_render_summary(res: dict) -> None:
    print("\nRender Complete!")
    print(f"  Output:   {res['output_path']}")
    print(f"  Mode:     {res['mode']}")
    print(f"  Order:    {res['play_order']}")
    if res.get("voice"):
        print(f"  Voice:    {res['voice']}")
    print(
        f"  Specs:    {res['width']}x{res['height']} @ {res['fps']}fps | "
        f"{res['video_codec']}/{res['audio_codec']} | {res['duration']}s"
    )
    if res["exceeds_45s"]:
        print(
            f"  [WARNING] Duration {res['duration']}s exceeds {config.TARGET_SHORTS_MAX_SECONDS}s viral Shorts target!"
        )


def _cmd_render(args: argparse.Namespace) -> int:
    res = build_ranking_video(
        manifest_path=Path(args.project_json),
        mode_override=args.mode,
        order_override=args.order,
        tts_engine=args.tts,
        voice_override=args.voice,
    )
    _print_render_summary(res)
    return 0


def _generate_synthetic_clip(out_path: Path, bg_color: str, freq_hz: int, duration: float = 5.0) -> None:
    """Create a synthetic test clip with moving pattern + sine audio via FFmpeg."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=720x1280:rate=30:duration={duration}",
        "-f",
        "lavfi",
        "-i",
        f"color=c={bg_color}:size=720x1280:rate=30:duration={duration}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={freq_hz}:sample_rate=48000:duration={duration}",
        "-filter_complex",
        "[0:v][1:v]blend=all_mode=overlay:all_opacity=0.55,format=yuv420p[v];[2:a]volume=0.12[a]",
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-c:a",
        "aac",
        "-shortest",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def _cmd_demo(args: argparse.Namespace) -> int:
    demo_dir = config.WORK_DIR / "demo_assets"
    demo_dir.mkdir(parents=True, exist_ok=True)
    config.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)

    specs = [
        (5, "Close Call", "navy", 220, "Starting at five, this driver barely missed the barrier by inches."),
        (4, "Wild Reflex", "darkgreen", 260, "Number four shows absurd reflexes when the ball bounces back."),
        (3, "Spin Move", "purple", 310, "At number three, a clean spin move leaves everyone watching."),
        (2, "Double Dodge", "darkred", 350, "Number two pulls off a ridiculous double dodge at full speed."),
        (1, "Instant Karma", "teal", 440, "And taking number one, the fastest instant karma you will see all week."),
    ]

    clips = []
    print("[demo] Generating 5 synthetic test clips...")
    for rank, label, color, freq, commentary in specs:
        clip_path = demo_dir / f"demo_clip_{rank}.mp4"
        if not clip_path.exists():
            _generate_synthetic_clip(clip_path, bg_color=color, freq_hz=freq, duration=5.0)
        clips.append({
            "rank": rank,
            "label": label,
            "source": str(clip_path),
            "start": 0.0,
            "duration": 5.0,
            "commentary": commentary,
        })

    manifest_path = config.PROJECTS_DIR / "demo.json"
    manifest = {
        "name": "demo",
        "mode": args.mode,
        "title_line1": "RANKING CRAZIEST",
        "title_line2": "CLUTCH MOMENTS",
        "highlight_words": "CLUTCH MOMENTS",
        "highlight_color": config.HIGHLIGHT_COLOR,
        "playback_order": args.order or "shuffle",
        "channel_handle": "@RankFactory",
        "sfx_enabled": True,
        "clips": clips,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print(f"[demo] Rendering mode={args.mode}...")
    res = build_ranking_video(
        manifest_path=manifest_path,
        mode_override=args.mode,
        order_override=args.order or "shuffle",
        tts_engine=args.tts,
    )
    _print_render_summary(res)
    return 0


def _cmd_autopilot(args: argparse.Namespace) -> int:
    res = run_usa_autopilot(
        topic_slug=args.topic or None,
        mode=args.mode,
        order=args.order,
        tts_engine=args.tts,
        publish=args.publish,
        privacy=args.privacy,
        update_state=not args.no_state,
    )
    if res.get("skipped"):
        print(f"\nAutopilot skipped cleanly: {res.get('reason')} (hours_since_last={res.get('hours_since_last')}h)")
        return 0
    _print_render_summary(res["render"])
    print(f"  Manifest: {res['manifest_path']}")
    print(f"  Metadata: {res['meta_path']}")
    if res.get("upload"):
        print(f"  YouTube:  {res['upload']['url']} ({res['upload']['privacy']})")
    return 0


def _cmd_refresh_topics(args: argparse.Namespace) -> int:
    added = refresh_viral_topics(count=args.count, dry_run=args.dry_run)
    print(f"\nGenerated {len(added)} viral US topics (dry_run={args.dry_run}):")
    for idx, t in enumerate(added, start=1):
        print(f"  {idx}. [{t['slug']}] {t['title_line1']} / {t['title_line2']} -> {t['search_queries'][0]}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ranking-shorts",
        description="End-to-end RankReel-style YouTube Shorts automation (competitor research + 9:16 video engine).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_analyze = sub.add_parser("analyze", help="Analyze a YouTube channel's Shorts and extract viral ranking ideas")
    p_analyze.add_argument("channel", help="Channel @handle, URL, or UC... ID")
    p_analyze.add_argument("--limit", type=int, default=30, help="Max Shorts to inspect (default: 30)")
    p_analyze.set_defaults(func=_cmd_analyze)

    p_init = sub.add_parser("init", help="Create a starter project.json manifest")
    p_init.add_argument("project_name", help="Project slug (e.g. football_moments)")
    p_init.add_argument("--mode", choices=["pure", "voiceover"], default="pure")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing manifest")
    p_init.set_defaults(func=_cmd_init)

    p_render = sub.add_parser("render", help="Render a 9:16 ranking Short from project.json")
    p_render.add_argument("project_json", help="Path to project JSON manifest")
    p_render.add_argument("--mode", choices=["pure", "voiceover"], default=None)
    p_render.add_argument("--order", choices=["shuffle", "descending"], default=None)
    p_render.add_argument("--tts", choices=["auto", "edge", "gemini"], default="auto")
    p_render.add_argument("--voice", default=None, help="Override TTS voice name")
    p_render.set_defaults(func=_cmd_render)

    p_demo = sub.add_parser("demo", help="Generate synthetic clips and render an end-to-end demo Short")
    p_demo.add_argument("--mode", choices=["pure", "voiceover"], default="pure")
    p_demo.add_argument("--order", choices=["shuffle", "descending"], default="shuffle")
    p_demo.add_argument("--tts", choices=["auto", "edge", "gemini"], default="auto")
    p_demo.set_defaults(func=_cmd_demo)

    p_auto = sub.add_parser("autopilot", help="Run US-targeted autonomous Shorts discovery, render, and optional upload")
    p_auto.add_argument("--topic", default="", help="Topic slug from data/usa_topics.json (blank = next unused)")
    p_auto.add_argument("--mode", choices=["pure", "voiceover"], default="voiceover")
    p_auto.add_argument("--order", choices=["shuffle", "descending"], default="shuffle")
    p_auto.add_argument("--tts", choices=["auto", "edge", "gemini"], default="auto")
    p_auto.add_argument("--publish", action="store_true", help="Upload rendered Short to YouTube")
    p_auto.add_argument("--privacy", choices=["public", "unlisted", "private"], default="public")
    p_auto.add_argument("--no-state", action="store_true", help="Do not mutate state/autopilot_state.json")
    p_auto.set_defaults(func=_cmd_autopilot)

    p_ref = sub.add_parser("refresh-topics", help="Scan competitor outliers and generate new viral US topics")
    p_ref.add_argument("--count", type=int, default=5, help="Number of new topics to generate (default: 5)")
    p_ref.add_argument("--dry-run", action="store_true", help="Preview generated topics without saving data/usa_topics.json")
    p_ref.set_defaults(func=_cmd_refresh_topics)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
