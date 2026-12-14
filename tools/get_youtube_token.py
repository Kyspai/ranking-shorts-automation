"""One-time local OAuth2 helper to obtain YOUTUBE_REFRESH_TOKEN for GitHub Secrets.

Usage:
  1. In Google Cloud Console -> APIs & Services -> Credentials -> Create OAuth Client ID (Desktop App).
  2. Run: python tools/get_youtube_token.py --client-id "..." --client-secret "..."
  3. Approve access for your US-targeted YouTube channel in the browser.
  4. Copy the printed YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN into GitHub Secrets.
"""

from __future__ import annotations

import argparse
import http.server
import urllib.parse
import webbrowser
import requests

REDIRECT_PORT = 8765
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}/callback"
SCOPE = "https://www.googleapis.com/auth/youtube.upload"


def main() -> int:
    parser = argparse.ArgumentParser(description="Obtain YouTube OAuth2 refresh token for GitHub Secrets.")
    parser.add_argument("--client-id", required=True)
    parser.add_argument("--client-secret", required=True)
    args = parser.parse_args()

    auth_code_holder: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if "code" in qs:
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

    auth_url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": args.client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
    })

    print("Opening browser for Google OAuth consent...")
    print("If it does not open automatically, visit:\n", auth_url)
    webbrowser.open(auth_url)

    server = http.server.HTTPServer(("127.0.0.1", REDIRECT_PORT), Handler)
    while "code" not in auth_code_holder:
        server.handle_request()
    server.server_close()

    resp = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": auth_code_holder["code"],
            "client_id": args.client_id,
            "client_secret": args.client_secret,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        },
        timeout=30,
    )
    resp.raise_for_status()
    tokens = resp.json()

    print("\n=== ADD THESE TO GITHUB REPO SECRETS ===")
    print(f"YOUTUBE_CLIENT_ID     = {args.client_id}")
    print(f"YOUTUBE_CLIENT_SECRET = {args.client_secret}")
    print(f"YOUTUBE_REFRESH_TOKEN = {tokens.get('refresh_token', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
