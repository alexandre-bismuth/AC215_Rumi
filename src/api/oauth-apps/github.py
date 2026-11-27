"""Run once, by a project owner: makes Rumi's GitHub App from github-manifest.json (GitHub's
manifest flow) and stores its settings in Secret Manager (store.sh).

    python3 github.py              # an app owned by your own account
    python3 github.py --org ORG    # or by an organization you administer

1. It serves a page on http://localhost:8765 that sends the manifest to GitHub, and opens it.
2. On GitHub, check the name (app names are unique on GitHub: change it if it's taken), then
   create the app.
3. GitHub comes back to localhost:8765 with a code, which this script trades for the app's
   settings (POST /app-manifests/{code}/conversions, within an hour). It keeps the client id,
   the client secret and the app's slug (for its install page). The private key and webhook
   secret GitHub also returns are dropped, never written anywhere: Rumi never acts as the app,
   only as a user who signed in.
Nothing is printed but the outcome. Python's standard library only.
"""

import html
import json
import secrets
import subprocess
import sys
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

HERE = Path(__file__).parent
PORT = 8765
STATE = secrets.token_urlsafe(16)  # GitHub sends it back: the answer is to this run's request
org = sys.argv[2] if sys.argv[1:2] == ["--org"] else None
new_app = f"https://github.com/{f'organizations/{org}/' if org else ''}settings/apps/new"
manifest = (HERE / "github-manifest.json").read_text()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path == "/":
            # A form posted at once: GitHub takes the manifest as a POSTed form field.
            self.answer(f"""<form id="f" method="post" action="{new_app}?state={STATE}">
                <input type="hidden" name="manifest" value="{html.escape(manifest)}">
                <button>Create the GitHub App</button></form>
                <script>document.getElementById("f").submit()</script>""")
        elif url.path == "/done" and query.get("state") == [STATE] and query.get("code"):
            app = convert(query["code"][0])
            settings = {
                "client_id": app["client_id"],
                "client_secret": app["client_secret"],
                "slug": app["slug"],
            }
            self.answer(f"Created {html.escape(app['slug'])}. Back to the terminal.")
            subprocess.run(
                [HERE / "store.sh", "github"], input=json.dumps(settings), text=True, check=True
            )
            raise SystemExit(0)
        else:
            self.answer("Not this page.", status=404)

    def answer(self, body: str, status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):  # the code is in the URL: not printed
        pass


def convert(code: str) -> dict:
    """The new app's settings, from the code GitHub sent back."""
    request = urllib.request.Request(
        f"https://api.github.com/app-manifests/{quote(code, safe='')}/conversions",
        method="POST",
        headers={"Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


if __name__ == "__main__":
    server = HTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Opening http://localhost:{PORT} to create the app on GitHub…")
    webbrowser.open(f"http://localhost:{PORT}")
    try:
        server.serve_forever()
    except SystemExit:
        print("Done: the next deploy of the api offers GitHub.")
