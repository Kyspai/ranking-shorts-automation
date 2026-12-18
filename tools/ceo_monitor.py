"""Cloud-based CEO Monitor, Auto-Healer & Daily Reporter running on GitHub Actions."""

from __future__ import annotations

import io
import json
import os
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

DEFAULT_REPO = "Kyspai/ranking-shorts-automation"
AUTOPILOT_WORKFLOW = "daily-usa-autopilot.yml"
ISSUE_TITLE = "Peak Reflexes — Günlük CEO Raporları"
BASE_DIR = Path(__file__).resolve().parent.parent
REPORT_PATH = BASE_DIR / "reports" / "daily_ceo_report.md"
STATE_PATH = BASE_DIR / "state" / "autopilot_state.json"

PERMANENT_AUTH_MARKERS = (
    "sign in to confirm",
    "insufficientpermissions",
    "insufficient authentication scopes",
    "invalid_grant",
    "missing youtube_client_id",
    "youtube oauth token refresh failed",
    "cookies are invalid",
)


def _gh_headers(token: str, accept: str = "application/vnd.github+json") -> dict[str, str]:
    headers = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _fetch_latest_autopilot_run(repo: str, token: str) -> dict[str, Any] | None:
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{AUTOPILOT_WORKFLOW}/runs?per_page=5"
    resp = requests.get(url, headers=_gh_headers(token), timeout=30)
    resp.raise_for_status()
    runs = resp.json().get("workflow_runs") or []
    return runs[0] if runs else None


def _download_run_logs(repo: str, run_id: int, token: str) -> str:
    url = f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/logs"
    resp = requests.get(url, headers=_gh_headers(token), allow_redirects=True, timeout=60)
    if resp.status_code != 200:
        return f"[ceo] Log zip unavailable (HTTP {resp.status_code})"
    chunks: list[str] = []
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        for name in sorted(zf.namelist()):
            if name.endswith(".txt"):
                chunks.append(zf.read(name).decode("utf-8", errors="replace"))
    return "\n".join(chunks)


def _parse_autopilot_log(log_text: str) -> dict[str, Any]:
    lines = log_text.splitlines()
    parsed: dict[str, Any] = {
        "topic": None,
        "clips_summary": None,
        "vision_status": "unknown",
        "vision_detail": "",
        "bgm_summary": None,
        "duration": None,
        "youtube_url": None,
        "hook_comment": None,
        "hook_warning": None,
        "error_lines": [],
        "permanent_auth_issue": False,
    }

    low_all = log_text.lower()
    parsed["permanent_auth_issue"] = any(marker in low_all for marker in PERMANENT_AUTH_MARKERS)

    for line in lines:
        if "[autopilot] Selected US topic:" in line:
            parsed["topic"] = line.split("[autopilot] Selected US topic:", 1)[1].strip()
        elif "[autopilot] Selected " in line and "clips (" in line:
            parsed["clips_summary"] = line.split("[autopilot] ", 1)[1].strip()
        elif "[autopilot] Gemini Vision" in line and "directed cuts:" in line:
            parsed["vision_status"] = "ok"
            parsed["vision_detail"] = line.split("[autopilot] ", 1)[1].strip()
        elif "[autopilot] Gemini Vision" in line and "directed start/end" in line:
            parsed["vision_status"] = "ok"
            parsed["vision_detail"] = line.split("[autopilot] ", 1)[1].strip()
        elif "[autopilot] Clip-aware script fallback" in line:
            parsed["vision_status"] = "fallback"
            parsed["vision_detail"] = line.split("[autopilot] ", 1)[1].strip()
        elif "[builder] Mixed BGM track:" in line:
            parsed["bgm_summary"] = line.split("[builder] Mixed BGM track:", 1)[1].strip()
        elif "Specs:" in line and "|" in line:
            m = re.search(r"\|\s*([0-9]+(?:\.[0-9]+)?s)", line)
            if m:
                parsed["duration"] = m.group(1)
        elif "[autopilot] Published:" in line:
            parsed["youtube_url"] = line.split("[autopilot] Published:", 1)[1].strip()
        elif "[autopilot] Posted hook comment:" in line:
            parsed["hook_comment"] = line.split("[autopilot] Posted hook comment:", 1)[1].strip()
        elif "[autopilot] Hook comment warning:" in line:
            parsed["hook_warning"] = line.split("[autopilot] Hook comment warning:", 1)[1].strip()

        low_line = line.lower()
        if any(tok in low_line for tok in ("traceback", "runtimeerror:", "error:", "##[error]", "exception")):
            parsed["error_lines"].append(line.strip()[-220:])

    parsed["error_lines"] = parsed["error_lines"][-15:]
    return parsed


def _check_youtube_oembed(youtube_url: str | None) -> str:
    if not youtube_url:
        return "Yayın URL bulunamadı"
    try:
        resp = requests.get(
            "https://www.youtube.com/oembed",
            params={"url": youtube_url, "format": "json"},
            timeout=15,
        )
        if resp.status_code == 200:
            title = resp.json().get("title", "")
            return f"Aktif (`200 OK` · {title[:60]})"
        return f"Uyarı (`HTTP {resp.status_code}`)"
    except Exception as exc:
        return f"Kontrol edilemedi ({str(exc)[:80]})"


def _rerun_failed_jobs(repo: str, run_id: int, token: str, conclusion: str = "failure") -> str:
    endpoint = "rerun" if conclusion == "cancelled" else "rerun-failed-jobs"
    url = f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/{endpoint}"
    resp = requests.post(url, headers=_gh_headers(token), timeout=30)
    if resp.status_code in (201, 202, 204):
        return f"Geçici hata/timeout olasılığına karşı `run {run_id}` otomatik yeniden tetiklendi (`{endpoint}`)."
    return f"Otomatik yeniden başlatma başarısız (`HTTP {resp.status_code}`: {resp.text[:140]})."


def _gemini_diagnose(conclusion: str, parsed: dict[str, Any]) -> str | None:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        from google import genai

        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta", "timeout": 120000})
        snippet = "\n".join(parsed["error_lines"]) or parsed["vision_detail"] or parsed["hook_warning"] or "No traceback captured."
        prompt = (
            "Sen bir YouTube Shorts Python/FFmpeg/yt-dlp otomasyonunun baş mühendisisin.\n"
            f"Run conclusion: {conclusion}\n"
            f"Vision status: {parsed['vision_status']} ({parsed['vision_detail']})\n"
            f"Hook warning: {parsed['hook_warning']}\n"
            f"Error lines:\n{snippet}\n\n"
            "Türkçe olarak en fazla 3 maddede kök nedeni ve uygulanacak net hotfix aksiyonunu yaz."
        )
        for model_name in ("gemini-3.5-flash", "gemini-3.5-flash-lite"):
            try:
                inter = client.interactions.create(
                    model=model_name,
                    input=[{"type": "text", "text": prompt}],
                    store=False,
                )
                txt = (getattr(inter, "output_text", None) or "").strip()
                if txt:
                    return txt[:1200]
            except Exception:
                continue
    except Exception:
        return None
    return None


def _read_state_summary() -> tuple[int, int]:
    if not STATE_PATH.exists():
        return (0, 0)
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return (len(data.get("published") or []), len(data.get("used_video_ids") or []))
    except Exception:
        return (0, 0)


def _upsert_daily_report(date_str: str, section_md: str) -> bool:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    header = "# Peak Reflexes — Günlük CEO & Sistem Raporu\n\n"
    if not REPORT_PATH.exists():
        new_content = header + section_md.strip() + "\n"
        REPORT_PATH.write_text(new_content, encoding="utf-8")
        return True

    existing = REPORT_PATH.read_text(encoding="utf-8")
    body = existing[len(header):] if existing.startswith(header) else existing
    pattern = re.compile(
        rf"^## {re.escape(date_str)}\b.*?(?=^## \d{{4}}-\d{{2}}-\d{{2}}\b|\Z)",
        flags=re.MULTILINE | re.DOTALL,
    )
    cleaned_body = pattern.sub("", body).strip()
    new_content = header + section_md.strip() + ("\n\n" + cleaned_body + "\n" if cleaned_body else "\n")
    if new_content == existing:
        return False
    REPORT_PATH.write_text(new_content, encoding="utf-8")
    return True


def _post_issue_comment(repo: str, token: str, body: str) -> str:
    if not token:
        return "GITHUB_TOKEN yok; issue yorumu atlandı."
    list_url = f"https://api.github.com/repos/{repo}/issues?state=open&per_page=30"
    resp = requests.get(list_url, headers=_gh_headers(token), timeout=30)
    resp.raise_for_status()
    issue_num = None
    for iss in resp.json():
        if iss.get("title") == ISSUE_TITLE and "pull_request" not in iss:
            issue_num = iss["number"]
            break

    if issue_num is None:
        create_resp = requests.post(
            f"https://api.github.com/repos/{repo}/issues",
            headers=_gh_headers(token),
            json={
                "title": ISSUE_TITLE,
                "body": "Bu issue bulut tabanlı `Daily CEO Monitor & Auto-Healer` tarafından günlük rapor ve otomatik teşhis bildirimleri için kullanılır.",
            },
            timeout=30,
        )
        create_resp.raise_for_status()
        issue_num = create_resp.json()["number"]

    comm_resp = requests.post(
        f"https://api.github.com/repos/{repo}/issues/{issue_num}/comments",
        headers=_gh_headers(token),
        json={"body": body},
        timeout=30,
    )
    comm_resp.raise_for_status()
    return f"Issue #{issue_num} yorumu gönderildi ({comm_resp.json().get('html_url', '')})"


def main() -> int:
    repo = os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO).strip() or DEFAULT_REPO
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    event_name = os.environ.get("GITHUB_EVENT_NAME", "workflow_dispatch").strip()

    latest = _fetch_latest_autopilot_run(repo, token)
    if not latest:
        print("[ceo] No autopilot workflow runs found yet.")
        return 0

    run_id = int(latest["id"])
    run_attempt = int(latest.get("run_attempt") or 1)
    conclusion = str(latest.get("conclusion") or latest.get("status") or "unknown")
    created_at = str(latest.get("createdAt") or latest.get("created_at") or "")
    run_url = str(latest.get("html_url") or "")

    log_text = _download_run_logs(repo, run_id, token)
    parsed = _parse_autopilot_log(log_text)
    oembed_status = _check_youtube_oembed(parsed["youtube_url"]) if conclusion == "success" else "Atlandı (run başarısız)"
    pub_count, clip_count = _read_state_summary()

    has_warning = (
        conclusion != "success"
        or parsed["vision_status"] == "fallback"
        or bool(parsed["hook_warning"])
        or "Uyarı" in oembed_status
    )

    heal_action = "Müdahale gerekmedi."
    ai_diagnosis = None

    if conclusion in ("failure", "cancelled"):
        if run_attempt == 1 and not parsed["permanent_auth_issue"] and token:
            heal_action = _rerun_failed_jobs(repo, run_id, token, conclusion=conclusion)
        else:
            heal_action = "Kalıcı hata veya tekrar başarısızlığı — kullanıcı/kod müdahalesi gerekiyor."
            ai_diagnosis = _gemini_diagnose(conclusion, parsed)
    elif parsed["vision_status"] == "fallback" or parsed["hook_warning"]:
        heal_action = "Uyarı tespit edildi (Vision fallback veya hook yorum uyarısı)."
        ai_diagnosis = _gemini_diagnose(conclusion, parsed)

    if event_name == "workflow_run" and not has_warning:
        print(f"[ceo] Post-run check passed cleanly for run {run_id}; morning schedule will post daily digest.")
        return 0

    now_utc = datetime.now(timezone.utc)
    date_str = now_utc.strftime("%Y-%m-%d")
    time_utc = now_utc.strftime("%H:%M UTC")
    status_badge = "SAĞLIKLI" if not has_warning else ("HATA" if conclusion != "success" else "UYARI")

    vision_line = (
        f"Aktif (`{parsed['vision_detail']}`)"
        if parsed["vision_status"] == "ok"
        else f"{parsed['vision_status'].upper()} (`{parsed['vision_detail'] or 'bilgi yok'}`)"
    )
    hook_line = (
        f"Atıldı (`{parsed['hook_comment']}`)"
        if parsed["hook_comment"]
        else f"Uyarı (`{parsed['hook_warning'] or 'atılmadı'}`)"
    )

    lines = [
        f"## {date_str} ({time_utc} · {status_badge})",
        "",
        f"- **Tetikleyen:** `{event_name}` | **Son Autopilot Run:** [{run_id}]({run_url}) (`{conclusion}`, deneme `{run_attempt}`, `{created_at}`)",
        f"- **Konu & Video:** `{parsed['topic'] or 'bilinmiyor'}` | Süre: `{parsed['duration'] or '—'}` | YouTube: {parsed['youtube_url'] or '—'} ({oembed_status})",
        f"- **Klipler & Müzik:** `{parsed['clips_summary'] or '—'}` | BGM: `{parsed['bgm_summary'] or '—'}`",
        f"- **Gemini Vision Kesim:** {vision_line}",
        f"- **Hook Yorum:** {hook_line}",
        f"- **Kanal Stoku:** `{pub_count}` yayınlanmış Shorts · `{clip_count}` benzersiz klip kullanıldı",
        f"- **Auto-Healer:** {heal_action}",
    ]
    if ai_diagnosis:
        lines.extend(["", "### Gemini Kök Neden & Hotfix Önerisi", ai_diagnosis])

    section_md = "\n".join(lines)
    changed = _upsert_daily_report(date_str, section_md)
    print(f"[ceo] Report file updated={changed} -> {REPORT_PATH}")

    issue_status = _post_issue_comment(repo, token, section_md)
    print(f"[ceo] {issue_status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
