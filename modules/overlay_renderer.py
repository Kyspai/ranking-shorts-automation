"""Transparent 1080x1920 RGBA overlay generator for RankReel-style ranking Shorts."""

from __future__ import annotations

from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont

import config


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(c * 2 for c in cleaned)
    r = int(cleaned[0:2], 16)
    g = int(cleaned[2:4], 16)
    b = int(cleaned[4:6], 16)
    return (r, g, b, alpha)


def _measure_text(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, stroke_width: int = 0
) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def _draw_top_scrim(img: Image.Image, height_px: int = 330) -> None:
    """Draw a smooth vertical dark gradient scrim at the top for title contrast."""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for y in range(height_px):
        alpha = int(175 * (1.0 - (y / height_px)) ** 1.35)
        draw.line([(0, y), (img.width, y)], fill=(0, 0, 0, alpha))
    img.alpha_composite(overlay)


def _tokenize_line_with_highlights(line: str, highlight_words: str) -> list[tuple[str, bool]]:
    """Split a title line into (token, is_highlighted) chunks, preserving spaces."""
    target = highlight_words.strip()
    if not target:
        return [(line, False)]

    pattern = re.compile(re.escape(target), re.IGNORECASE)
    tokens: list[tuple[str, bool]] = []
    pos = 0
    for m in pattern.finditer(line):
        if m.start() > pos:
            tokens.append((line[pos : m.start()], False))
        tokens.append((m.group(0), True))
        pos = m.end()
    if pos < len(line):
        tokens.append((line[pos:], False))

    if len(tokens) > 1 or (tokens and tokens[0][1]):
        return tokens

    # Fallback: match individual words from highlight_words
    hl_set = {w.lower() for w in re.findall(r"[a-zA-Z0-9']+", target)}
    parts = re.split(r"(\s+)", line)
    word_tokens: list[tuple[str, bool]] = []
    for part in parts:
        clean = re.sub(r"[^a-zA-Z0-9']", "", part).lower()
        word_tokens.append((part, bool(clean and clean in hl_set)))
    return word_tokens


def _fit_title_font(
    draw: ImageDraw.ImageDraw, lines: list[str], max_width: int, start_size: int = 86
) -> ImageFont.FreeTypeFont:
    size = start_size
    while size >= 44:
        font = ImageFont.truetype(config.TITLE_FONT_PATH, size=size)
        widest = max((_measure_text(draw, ln, font, stroke_width=6)[0] for ln in lines if ln), default=0)
        if widest <= max_width:
            return font
        size -= 4
    return ImageFont.truetype(config.TITLE_FONT_PATH, size=44)


def _draw_centered_highlighted_line(
    draw: ImageDraw.ImageDraw,
    line: str,
    y: int,
    font: ImageFont.FreeTypeFont,
    highlight_words: str,
    highlight_rgba: tuple[int, int, int, int],
    base_rgba: tuple[int, int, int, int],
) -> None:
    if not line.strip():
        return
    tokens = _tokenize_line_with_highlights(line, highlight_words)
    total_w, _ = _measure_text(draw, line, font, stroke_width=0)
    x = (config.WIDTH - total_w) // 2

    for chunk, is_hl in tokens:
        color = highlight_rgba if is_hl else base_rgba
        # Subtle drop shadow
        draw.text(
            (x + 3, y + 4),
            chunk,
            font=font,
            fill=(0, 0, 0, 190),
            stroke_width=6,
            stroke_fill=(0, 0, 0, 190),
        )
        draw.text(
            (x, y),
            chunk,
            font=font,
            fill=color,
            stroke_width=6,
            stroke_fill=(0, 0, 0, 255),
        )
        chunk_w = draw.textlength(chunk, font=font)
        x += int(round(chunk_w))


def render_step_overlay(
    title_line1: str,
    title_line2: str,
    highlight_words: str,
    highlight_color: str,
    total_ranks: int,
    revealed_map: dict[int, str],
    active_rank: int | None,
    channel_handle: str,
    out_path: Path,
) -> Path:
    """Render a transparent 1080x1920 PNG overlay for a ranking clip step."""
    img = Image.new("RGBA", (config.WIDTH, config.HEIGHT), (0, 0, 0, 0))
    _draw_top_scrim(img, height_px=340)

    draw = ImageDraw.Draw(img)
    hl_rgba = _hex_to_rgba(highlight_color, 255)
    white_rgba = _hex_to_rgba(config.TEXT_COLOR, 255)

    # 1. Two-line RankReel Title in top safe zone (y = 110..265)
    lines = [title_line1.strip(), title_line2.strip()]
    title_font = _fit_title_font(draw, lines, max_width=config.WIDTH - 96, start_size=84)
    _draw_centered_highlighted_line(
        draw, lines[0], y=108, font=title_font, highlight_words=highlight_words, highlight_rgba=hl_rgba, base_rgba=white_rgba
    )
    _draw_centered_highlighted_line(
        draw, lines[1], y=198, font=title_font, highlight_words=highlight_words, highlight_rgba=hl_rgba, base_rgba=white_rgba
    )

    # 2. Left-side vertical ranking list (1..total_ranks)
    rank_font = ImageFont.truetype(config.TITLE_FONT_PATH, size=50)
    label_font = ImageFont.truetype(config.LABEL_FONT_PATH, size=40)
    start_x = 46
    start_y = 355
    row_step = 86

    for rank in range(1, total_ranks + 1):
        row_y = start_y + (rank - 1) * row_step
        rank_hex = config.RANK_COLORS.get(rank, config.DEFAULT_RANK_COLOR)
        rank_rgba = _hex_to_rgba(rank_hex, 255)
        rank_str = f"{rank}."
        label = revealed_map.get(rank)
        is_active = active_rank == rank

        rank_w, rank_h = _measure_text(draw, rank_str, rank_font, stroke_width=4)

        if label:
            label_w, label_h = _measure_text(draw, label, label_font, stroke_width=3)
            pill_left = start_x - 14
            pill_top = row_y - 8
            pill_right = min(config.WIDTH - 240, start_x + rank_w + 22 + label_w + 24)
            pill_bottom = row_y + max(rank_h, label_h) + 14

            if is_active:
                pill_fill = _hex_to_rgba(highlight_color, 72)
                pill_outline = _hex_to_rgba(highlight_color, 235)
                draw.rounded_rectangle(
                    [pill_left, pill_top, pill_right, pill_bottom],
                    radius=16,
                    fill=pill_fill,
                    outline=pill_outline,
                    width=3,
                )
            else:
                draw.rounded_rectangle(
                    [pill_left, pill_top, pill_right, pill_bottom],
                    radius=16,
                    fill=(0, 0, 0, 125),
                )

        # Draw rank number
        draw.text(
            (start_x, row_y),
            rank_str,
            font=rank_font,
            fill=rank_rgba,
            stroke_width=4,
            stroke_fill=(0, 0, 0, 255),
        )

        # Draw revealed label
        if label:
            label_color = hl_rgba if is_active else white_rgba
            draw.text(
                (start_x + rank_w + 18, row_y + 6),
                label,
                font=label_font,
                fill=label_color,
                stroke_width=4,
                stroke_fill=(0, 0, 0, 255),
            )

    # 3. Optional subtle channel handle in safe zone
    if channel_handle.strip():
        handle_font = ImageFont.truetype(config.LABEL_FONT_PATH, size=28)
        handle_text = channel_handle.strip()
        hw, _ = _measure_text(draw, handle_text, handle_font, stroke_width=2)
        draw.text(
            ((config.WIDTH - hw) // 2, 1735),
            handle_text,
            font=handle_font,
            fill=(255, 255, 255, 165),
            stroke_width=2,
            stroke_fill=(0, 0, 0, 180),
        )

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")
    return out_path
