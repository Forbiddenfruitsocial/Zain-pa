"""Google OAuth for a single user (the student), stored locally.

Files live in ~/.zain-pa/ (override with ZAIN_PA_HOME):
  client_secret.json  - OAuth "Desktop app" client downloaded from Google Cloud
  token.json          - created by `zain-pa login`
"""

from __future__ import annotations

import os
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

# Read-only scopes only. The PA can never change anything in Classroom.
SCOPES = [
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.me.readonly",
    "https://www.googleapis.com/auth/classroom.courseworkmaterials.readonly",
    "https://www.googleapis.com/auth/classroom.announcements.readonly",
    "https://www.googleapis.com/auth/classroom.topics.readonly",
    "https://www.googleapis.com/auth/classroom.rosters.readonly",
]


def home_dir() -> Path:
    d = Path(os.environ.get("ZAIN_PA_HOME", Path.home() / ".zain-pa"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def client_secret_path() -> Path:
    return home_dir() / "client_secret.json"


def token_path() -> Path:
    return home_dir() / "token.json"


class NotLoggedIn(RuntimeError):
    pass


def login() -> Credentials:
    """Open a browser for Google sign-in and save the token."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    secret = client_secret_path()
    if not secret.exists():
        raise SystemExit(
            f"Missing {secret}\n"
            "Download your OAuth client (type: Desktop app) from Google Cloud Console "
            "and save it at that path. See README.md, step 1."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    _save(creds)
    return creds


def load_credentials() -> Credentials:
    tp = token_path()
    if not tp.exists():
        raise NotLoggedIn("Not signed in to Google yet. Run: zain-pa login")
    creds = Credentials.from_authorized_user_file(str(tp), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            _save(creds)
        else:
            raise NotLoggedIn("Google sign-in expired. Run: zain-pa login")
    return creds


def _save(creds: Credentials) -> None:
    tp = token_path()
    tp.write_text(creds.to_json())
    try:
        tp.chmod(0o600)
    except OSError:
        pass


def classroom_service():
    return build("classroom", "v1", credentials=load_credentials(), cache_discovery=False)
