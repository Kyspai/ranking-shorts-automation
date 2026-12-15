"""One-time local OAuth2 helper to obtain YOUTUBE_REFRESH_TOKEN for GitHub Secrets.

Usage:
  1. In Google Cloud Console -> APIs & Services -> Credentials -> Create OAuth Client ID (Desktop App).
  2. Run: python tools/get_youtube_token.py --set-gh-secrets Kyspai/ranking-shorts-automation
     (reads YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET / YOUTUBE_REDIRECT_URI from env or CLI flags).
  3. Approve access for your US-targeted YouTube channel in the browser.
"""

from __future__ import annotations

import argparse
import http.server
import os
import subprocess
import urllib.parse
import webbrowser
import requests

REDIRECT_PORT = 8765
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}/callback"
SCOPE = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.force-ssl"


def main() -> int:
    parser = argparse.ArgumentParser(description="Obtain YouTube OAuth2 refresh token for GitHub Secrets.")
    parser.add_argument("--client-id", default=os.environ.get("YOUTUBE_CLIENT_ID", ""))
    parser.add_argument("--client-secret", default=os.environ.get("YOUTUBE_CLIENT_SECRET", ""))
    parser.add_argument(
        "--redirect-uri",
        default=os.environ.get("YOUTUBE_REDIRECT_URI", REDIRECT_URI),
    )
    parser.add_argument(
        "--set-gh-secrets",
        default="",
        help="Optional GitHub repo (owner/repo) to save YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN via gh secret set.",
    )
    args = parser.parse_args()

    client_id = (args.client_id or "").strip()
    client_secret = (args.client_secret or "").strip()
    redirect_uri = (args.redirect_uri or REDIRECT_URI).strip()
    if not client_id or not client_secret:
        raise RuntimeError(
            "Missing YouTube OAuth client credentials. Pass --client-id/--client-secret or set YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET."
        )

    parsed_redirect = urllib.parse.urlparse(redirect_uri)
    port = parsed_redirect.port or REDIRECT_PORT

    auth_code_holder: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if "error" in qs:
                auth_code_holder["error"] = qs["error"][0]
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"<h2>YouTube OAuth failed. Check the terminal for details.</h2>")
            elif "code" in qs:
                auth_code_holder["code"] = qs["code"][0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"<h2>YouTube OAuth OK! You can close this tab and return to the terminal.</h2>")
            else:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Missing code parameter.")

        def log_message(self, format: str, *a: object) -> None:
            return

    auth_url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
        },
        quote_via=urllib.parse.quote,
    )

    server = http.server.HTTPServer(("127.0.0.1", port), Handler)
    print(f"Listening on http://127.0.0.1:{port} (redirect_uri={redirect_uri})")
    print("Opening browser for Google OAuth consent...")
    webbrowser.open(auth_url)

    while "code" not in auth_code_holder and "error" not in auth_code_holder:
        server.handle_request()
    server.server_close()

    if "error" in auth_code_holder:
        raise RuntimeError(f"Google OAuth authorization error: {auth_code_holder['error']}")

    resp = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": auth_code_holder["code"],
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=30,
    )
    resp.raise_for_status()
    tokens = resp.json()
    refresh_token = str(tokens.get("refresh_token", "")).strip()
    if not refresh_token:
        raise RuntimeError("Google OAuth response did not include a refresh_token.")

    if args.set_gh_secrets:
        secrets = {
            "YOUTUBE_CLIENT_ID": client_id,
            "YOUTUBE_CLIENT_SECRET": client_secret,
            "YOUTUBE_REFRESH_TOKEN": refresh_token,
        }
        for name, value in secrets.items():
            subprocess.run(
                ["gh", "secret", "set", name, "-R", args.set_gh_secrets],
                input=value,
                text=True,
                check=True,
            )
        print(f"Saved YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN to GitHub Secrets for {args.set_gh_secrets}.")
    else:
        print("\n=== ADD THESE TO GITHUB REPO SECRETS ===")
        print(f"YOUTUBE_CLIENT_ID     = {client_id}")
        print(f"YOUTUBE_CLIENT_SECRET = {client_secret}")
        print(f"YOUTUBE_REFRESH_TOKEN = {refresh_token}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
