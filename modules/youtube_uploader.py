"""Lightweight YouTube Data API v3 resumable uploader using requests."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import requests

OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
YT_RESUMABLE_UPLOAD_URL = (
    "https://www.googleapis.com/upload/youtube/v3/videos"
    "?uploadType=resumable&part=snippet,status"
)
YT_COMMENT_THREADS_URL = "https://www.googleapis.com/youtube/v3/commentThreads?part=snippet"


def has_youtube_credentials() -> bool:
    return bool(
        os.environ.get("YOUTUBE_CLIENT_ID")
        and os.environ.get("YOUTUBE_CLIENT_SECRET")
        and os.environ.get("YOUTUBE_REFRESH_TOKEN")
    )


def _get_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    resp = requests.post(
        OAUTH_TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"YouTube OAuth token refresh failed ({resp.status_code}): {resp.text[:300]}")
    token = resp.json().get("access_token")
    if not token:
        raise RuntimeError("No access_token returned from Google OAuth endpoint.")
    return str(token)


def upload_short(
    video_path: Path,
    title: str,
    description: str,
    tags: list[str] | None = None,
    privacy: str = "public",
    category_id: str = "24",
    default_language: str = "en-US",
) -> dict[str, Any]:
    """Upload a vertical MP4 to YouTube Shorts via Data API v3 resumable upload."""
    video_path = Path(video_path)
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError(
            "Missing YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, or YOUTUBE_REFRESH_TOKEN in environment."
        )

    access_token = _get_access_token(client_id, client_secret, refresh_token)
    file_size = video_path.stat().st_size

    metadata = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": (tags or [])[:25],
            "categoryId": category_id,
            "defaultLanguage": default_language,
            "defaultAudioLanguage": default_language,
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    init_resp = requests.post(
        YT_RESUMABLE_UPLOAD_URL,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(file_size),
            "X-Upload-Content-Type": "video/mp4",
        },
        json=metadata,
        timeout=30,
    )
    if init_resp.status_code not in (200, 201):
        raise RuntimeError(
            f"YouTube upload session init failed ({init_resp.status_code}): {init_resp.text[:400]}"
        )

    upload_url = init_resp.headers.get("Location")
    if not upload_url:
        raise RuntimeError("YouTube resumable upload response missing Location header.")

    with open(video_path, "rb") as fh:
        up_resp = requests.put(
            upload_url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Length": str(file_size),
                "Content-Type": "video/mp4",
            },
            data=fh,
            timeout=300,
        )

    if up_resp.status_code not in (200, 201):
        raise RuntimeError(
            f"YouTube video binary upload failed ({up_resp.status_code}): {up_resp.text[:400]}"
        )

    data = up_resp.json()
    video_id = data.get("id", "")
    return {
        "video_id": video_id,
        "url": f"https://www.youtube.com/shorts/{video_id}" if video_id else "",
        "privacy": privacy,
    }


def post_hook_comment(video_id: str, text: str) -> dict[str, Any]:
    """Post a top-level hook comment on an uploaded YouTube Short via Data API v3."""
    clean_vid = (video_id or "").strip()
    clean_text = " ".join((text or "").split())[:500]
    if not clean_vid:
        raise ValueError("Missing video_id for YouTube comment.")
    if not clean_text:
        raise ValueError("Hook comment text cannot be empty.")

    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError(
            "Missing YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, or YOUTUBE_REFRESH_TOKEN in environment."
        )

    access_token = _get_access_token(client_id, client_secret, refresh_token)
    payload = {
        "snippet": {
            "videoId": clean_vid,
            "topLevelComment": {
                "snippet": {
                    "textOriginal": clean_text,
                }
            },
        }
    }

    last_err = ""
    for attempt in range(1, 4):
        resp = requests.post(
            YT_COMMENT_THREADS_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json=payload,
            timeout=30,
        )
        if resp.status_code in (200, 201):
            body = resp.json()
            return {
                "comment_id": str(body.get("id", "")),
                "video_id": clean_vid,
                "text": clean_text,
            }

        err_body = resp.text[:400]
        lower_err = err_body.lower()
        if (
            "insufficientpermissions" in lower_err
            or "insufficient authentication scopes" in lower_err
        ):
            raise RuntimeError(
                "YouTube OAuth token lacks youtube.force-ssl scope. "
                "Re-run python tools/get_youtube_token.py to refresh YOUTUBE_REFRESH_TOKEN."
            )

        last_err = f"HTTP {resp.status_code}: {err_body}"
        if resp.status_code in (403, 404) or resp.status_code >= 500:
            if attempt < 3:
                time.sleep(4)
                continue
        raise RuntimeError(f"YouTube comment failed ({last_err})")

    raise RuntimeError(f"YouTube comment failed after 3 attempts ({last_err})")
