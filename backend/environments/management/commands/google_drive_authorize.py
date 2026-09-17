"""
One-time bootstrap for environments/backup_storage.py's GoogleDriveBackupStorage:
a Web application OAuth client needs a real user to grant offline (Drive
file) access once through a real consent screen before this platform can
upload/read/delete backups on their behalf -- there's no headless way to
get that first refresh_token. This spins up a temporary local HTTP server
to catch Google's redirect, exchanges the resulting code for tokens, and
prints the refresh_token to paste into Infrastructure > Integration
credentials (service=Google Drive, key=refresh_token) -- alongside
client_id/client_secret (same service) and an optional folder_id.

The --redirect-uri passed here MUST already be registered as an
"Authorized redirect URI" on this OAuth client in Google Cloud Console,
or Google returns redirect_uri_mismatch instead of a consent screen.
"""

import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests
from django.core.management.base import BaseCommand, CommandError

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"


class Command(BaseCommand):
    help = "One-time OAuth consent flow to obtain a Google Drive refresh_token for the backup-storage integration."

    def add_arguments(self, parser):
        parser.add_argument("--client-id", required=True)
        parser.add_argument("--client-secret", required=True)
        parser.add_argument(
            "--redirect-uri", default="http://localhost:8090/oauth2callback",
            help="Must already be registered as an Authorized redirect URI on this OAuth client.",
        )

    def handle(self, *args, **options):
        client_id = options["client_id"]
        client_secret = options["client_secret"]
        redirect_uri = options["redirect_uri"]
        parsed = urllib.parse.urlparse(redirect_uri)
        if parsed.hostname not in ("localhost", "127.0.0.1"):
            raise CommandError("--redirect-uri must point at localhost -- this command listens for the callback itself.")
        port = parsed.port or 80

        auth_url = f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode({
            'client_id': client_id,
            'redirect_uri': redirect_uri,
            'response_type': 'code',
            'scope': DRIVE_SCOPE,
            'access_type': 'offline',
            'prompt': 'consent',
        })}"

        self.stdout.write(self.style.SUCCESS("Open this URL in a browser and approve access:"))
        self.stdout.write(auth_url)
        self.stdout.write("Waiting for the redirect back to this machine...")

        code_holder = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                code_holder["code"] = qs.get("code", [None])[0]
                code_holder["error"] = qs.get("error", [None])[0]
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"Done -- you can close this tab and return to the terminal.")

        server = HTTPServer((parsed.hostname, port), Handler)
        server.handle_request()  # blocks for exactly one request, then returns
        server.server_close()

        if code_holder.get("error"):
            raise CommandError(f"Google returned an error: {code_holder['error']}")
        code = code_holder.get("code")
        if not code:
            raise CommandError("No authorization code received.")

        res = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
            timeout=15,
        )
        if res.status_code >= 400:
            raise CommandError(f"Token exchange failed: {res.text[:500]}")
        refresh_token = res.json().get("refresh_token")
        if not refresh_token:
            raise CommandError(
                "No refresh_token in the response -- if you've authorized this app before, revoke its access at "
                "https://myaccount.google.com/permissions and re-run this command (Google only issues a "
                "refresh_token on the first consent unless prompt=consent forces a new one)."
            )

        self.stdout.write(self.style.SUCCESS("\nSuccess. Add these three IntegrationCredential rows (service=Google Drive):"))
        self.stdout.write(f"  key=client_id      value={client_id}")
        self.stdout.write(f"  key=client_secret  value={client_secret}")
        self.stdout.write(f"  key=refresh_token  value={refresh_token}")
