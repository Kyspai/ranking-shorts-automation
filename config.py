"""Global configuration for Ranking Shorts Automation."""

from pathlib import Path
import hashlib
import os
import random

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and v:
            os.environ.setdefault(k, v)


_load_dotenv(BASE_DIR / ".env")

REPORTS_DIR = BASE_DIR / "reports"
PROJECTS_DIR = BASE_DIR / "projects"
OUTPUT_DIR = BASE_DIR / "output"
WORK_DIR = BASE_DIR / "work"
CACHE_DIR = BASE_DIR / "cache"
ASSETS_DIR = BASE_DIR / "assets"
BGM_DIR = ASSETS_DIR / "bgm"

# Video canvas & encoding settings (9:16 YouTube Shorts)
WIDTH = 1080
HEIGHT = 1920
FPS = 30
CRF = 19
AUDIO_BITRATE = "192k"
AUDIO_SAMPLE_RATE = 48000
TARGET_SHORTS_MAX_SECONDS = 45.0

# Typography (cross-platform: Windows + Linux/GitHub Actions runners)
_WIN_FONT_DIR = Path(r"C:\Windows\Fonts")
_LINUX_FONT_DIRS = [
    Path("/usr/share/fonts/truetype/liberation"),
    Path("/usr/share/fonts/truetype/liberation2"),
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/truetype"),
    Path("/usr/share/fonts"),
]


def resolve_font(candidates: list[str]) -> str:
    """Return the first existing font path across Windows and Linux font dirs."""
    search_dirs = [_WIN_FONT_DIR] if os.name == "nt" else _LINUX_FONT_DIRS
    for name in candidates:
        p = Path(name)
        if p.is_absolute() and p.exists():
            return str(p)
        for d in search_dirs:
            candidate_path = d / name
            if candidate_path.exists():
                return str(candidate_path)
    for d in search_dirs:
        if d.exists():
            for ttf in d.rglob("*.ttf"):
                return str(ttf)
    return ""


TITLE_FONT_PATH = resolve_font([
    "impact.ttf",
    "arialbd.ttf",
    "segoeuib.ttf",
    "LiberationSans-Bold.ttf",
    "DejaVuSans-Bold.ttf",
])
LABEL_FONT_PATH = resolve_font([
    "arialbd.ttf",
    "segoeuib.ttf",
    "bahnschrift.ttf",
    "LiberationSans-Bold.ttf",
    "DejaVuSans-Bold.ttf",
])
SUBTITLE_FONT_NAME = "Arial" if os.name == "nt" else "DejaVu Sans"

# Visual palette
ACCENT_PALETTE = [
    "#38BDF8",  # Soft Sky Blue
    "#F59E0B",  # Warm Amber
    "#FB7185",  # Soft Coral Rose
    "#34D399",  # Mint Emerald
    "#A78BFA",  # Soft Violet
    "#FDE047",  # Pale Gold
]
HIGHLIGHT_COLOR = ACCENT_PALETTE[0]
TEXT_COLOR = "#FFFFFF"
OUTLINE_COLOR = "#000000"


def pick_accent_color(seed: str = "") -> str:
    """Pick a deterministic soft-punchy accent color for a topic slug, or random if empty."""
    if not seed:
        return random.choice(ACCENT_PALETTE)
    idx = int(hashlib.md5(seed.encode("utf-8")).hexdigest(), 16) % len(ACCENT_PALETTE)
    return ACCENT_PALETTE[idx]

RANK_COLORS = {
    1: "#FFD700",  # Gold
    2: "#E0E0E0",  # Silver
    3: "#CD7F32",  # Bronze
}
DEFAULT_RANK_COLOR = "#FFFFFF"

# TTS configuration (single consistent voice per video)
EDGE_DEFAULT_VOICE = "en-US-BrianMultilingualNeural"
GEMINI_DEFAULT_VOICE = "Sadaltager"


def get_default_tts_engine() -> str:
    """Select gemini when GEMINI_API_KEY is available, otherwise edge."""
    return "gemini" if os.environ.get("GEMINI_API_KEY") else "edge"


# Background music configuration
BGM_VOLUME_VOICEOVER = 0.15
BGM_VOLUME_PURE = 0.18
BGM_DUCK_THRESHOLD_VOICEOVER = 0.04
BGM_DUCK_RATIO_VOICEOVER = 5.0
BGM_DUCK_THRESHOLD_PURE = 0.06
BGM_DUCK_RATIO_PURE = 3.5

# Autopilot clip pacing (4 full clips x ~7.5s = ~30s for higher retention without mid-action cutoffs)
AUTOPILOT_CLIP_COUNT = 4
AUTOPILOT_MAX_TOTAL_SECONDS = 33.5
MIN_HOURS_BETWEEN_PUBLISHES = 10.0


def pick_bgm_track(seed: str = "") -> Path | None:
    """Pick a deterministic copyright-free BGM track from BGM_DIR, or random if empty."""
    if not BGM_DIR.exists():
        return None
    tracks = sorted(
        p for p in BGM_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".mp3", ".wav"}
    )
    if not tracks:
        return None
    if not seed:
        return random.choice(tracks)
    idx = int(hashlib.md5(seed.encode("utf-8")).hexdigest(), 16) % len(tracks)
    return tracks[idx]
