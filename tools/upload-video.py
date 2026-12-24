#!/usr/bin/env python3
"""
Upload lesson videos to YouTube from ~/Movies/CFI Uploads (outside iCloud and outside this project).

Put three files in the folder, all named after the lesson file:
  02-Some Lesson.mp4     the video (.mp4, .mov or .m4v)
  02-Some Lesson.txt     first line = YouTube title; the rest = description, with chapters
  02-Some Lesson.jpg     the cover picture (.jpg or .png)

  python3 tools/upload-video.py login ~/Downloads/client_secret_XXXX.json    once: connect the channel
                                    (from a phone: login-link KEYFILE, approve, then login-finish "ADDRESS")
  python3 tools/upload-video.py check                                        what's ready, what's missing
  python3 tools/upload-video.py upload "02-Some Lesson"                      uploads as PUBLIC
  python3 tools/upload-video.py upload "02-Some Lesson" --at "2026-12-28 07:00"   private, then public at that time
  python3 tools/upload-video.py upload "02-Some Lesson" --private            only you can see it

An interrupted upload picks up where it stopped when you run the same command again. A finished one leaves
a "<name>.youtube.json" file beside the video, so it can't be uploaded twice.
Once a video is public, tools/add-video.py puts it on the site.

The sign-in is kept in ~/.config/cfi-youtube, never in this project. It can upload videos and read the
channel; it can't edit or delete existing videos.
"""
import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANNEL = "@NathanWakefieldCFI"  # the only channel this uploads to
FOLDER = Path.home() / "Movies" / "CFI Uploads"
CONFIG = Path.home() / ".config" / "cfi-youtube"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com"
SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"
VIDEO_EXTS = (".mp4", ".mov", ".m4v")
COVER_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
CHUNK = 16 * 1024 * 1024  # YouTube needs multiples of 256 KB
RETRY_WAIT = 2


def call(method: str, url: str, body: bytes | None = None, headers: dict | None = None):
    """Returns (status, headers, body). Error statuses are returned, not raised."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as err:
        return err.code, err.headers, err.read()


def fail(what: str, status: int, body: bytes):
    try:
        err = json.loads(body)
        detail = err["error"]["message"] if isinstance(err.get("error"), dict) else err.get("error_description", err.get("error"))
    except (ValueError, KeyError, AttributeError):
        detail = body[:300].decode("utf-8", "ignore")
    sys.exit(f"{what} failed (HTTP {status}): {detail}")


def save_private(f: Path, data: dict) -> None:
    f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        json.dump(data, out, indent=2)


# ---------- Sign-in ----------
_token = {"value": "", "until": 0.0}


def token() -> str:
    if time.time() < _token["until"]:
        return _token["value"]
    f = CONFIG / "login.json"
    if not f.exists():
        sys.exit("Not connected to YouTube yet. Run the login step first (see the top of this file).")
    saved = json.loads(f.read_text())
    status, _, body = call("POST", TOKEN_URL, urllib.parse.urlencode({**saved, "grant_type": "refresh_token"}).encode())
    if status == 400 and b"invalid_grant" in body:
        sys.exit("The YouTube sign-in has expired. Run the login step again.")
    if status != 200:
        fail("Signing in", status, body)
    got = json.loads(body)
    _token.update(value=got["access_token"], until=time.time() + got["expires_in"] - 120)
    return _token["value"]


def auth() -> dict:
    return {"Authorization": f"Bearer {token()}"}


def channel_name() -> str:
    status, _, body = call("GET", f"{API}/youtube/v3/channels?part=snippet&mine=true", headers=auth())
    if status != 200:
        fail("Reading the channel", status, body)
    items = json.loads(body).get("items")
    if not items:
        sys.exit("That Google account has no YouTube channel.")
    name, handle = items[0]["snippet"]["title"], items[0]["snippet"].get("customUrl", "")
    if handle.lower() != CHANNEL.lower():
        sys.exit(f"This sign-in is for {name} ({handle or 'no handle'}), not {CHANNEL}. Nothing was uploaded. "
                 f"Sign in again and choose {CHANNEL}.")
    return f"{name} ({handle})"


def read_key(secret_file: str) -> dict:
    client = json.loads(Path(secret_file).expanduser().read_text()).get("installed")
    if not client:
        sys.exit("That isn't a Desktop app key. In Google Cloud, create an OAuth client of type 'Desktop app'.")
    return client


def sign_in_url(client: dict, redirect: str, state: str, verifier: str) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": SCOPES,
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "consent"})


def finish_sign_in(client: dict, redirect: str, verifier: str, code: str) -> None:
    status, _, body = call("POST", TOKEN_URL, urllib.parse.urlencode({
        "client_id": client["client_id"], "client_secret": client["client_secret"], "code": code,
        "code_verifier": verifier, "redirect_uri": redirect, "grant_type": "authorization_code"}).encode())
    if status != 200:
        fail("Signing in", status, body)
    answer = json.loads(body)
    if not set(SCOPES.split()) <= set(answer.get("scope", "").split()):
        sys.exit("Both YouTube boxes need to be ticked on Google's permission page. Run login again.")
    _token.update(value=answer["access_token"], until=time.time() + answer["expires_in"] - 120)
    name = channel_name()  # stops here, keeping the old sign-in, if it's the wrong channel
    save_private(CONFIG / "login.json", {"client_id": client["client_id"], "client_secret": client["client_secret"],
                                         "refresh_token": answer["refresh_token"]})
    print(f"Connected to the channel: {name}")


def login_link(secret_file: str) -> None:
    """Sign in from another device: its last page won't load, but that page's address holds a one-time code.
    The code is useless without the key and verifier, which stay on this Mac."""
    pending = {"client": read_key(secret_file), "redirect": "http://127.0.0.1:8765",
               "state": secrets.token_urlsafe(24), "verifier": secrets.token_urlsafe(64)}
    save_private(CONFIG / "pending.json", pending)
    print(sign_in_url(**pending))


def login_finish(address: str) -> None:
    f = CONFIG / "pending.json"
    if not f.exists():
        sys.exit("Run login-link first.")
    p = json.loads(f.read_text())
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address.strip()).query))
    if not secrets.compare_digest(q.get("state", "").encode(), p["state"].encode()):
        sys.exit("That address doesn't belong to the latest sign-in link. Use the newest link.")
    if "code" not in q:
        sys.exit(f"Google didn't approve the sign-in: {q.get('error', 'no code in the address')}")
    finish_sign_in(p["client"], p["redirect"], p["verifier"], q["code"])
    f.unlink()


def login(secret_file: str) -> None:
    client = read_key(secret_file)
    got: dict = {}
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(64)

    class Back(BaseHTTPRequestHandler):
        def do_GET(self):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            ours = secrets.compare_digest(q.get("state", ""), state)
            if ours:
                got.update(q)
            self.send_response(200 if ours else 404)
            self.end_headers()
            self.wfile.write(b"Done. You can close this tab." if ours else b"")

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Back)
    server.timeout = 5
    redirect = f"http://127.0.0.1:{server.server_port}"
    url = sign_in_url(client, redirect, state, verifier)
    print(f"Opening Google sign-in in your browser. If it doesn't open, go to:\n{url}\n", flush=True)
    webbrowser.open(url)
    stop = time.time() + 300
    while not got and time.time() < stop:
        server.handle_request()
    server.server_close()
    if "code" not in got:
        sys.exit(f"Sign-in didn't finish: {got.get('error', 'no answer within 5 minutes')}")
    finish_sign_in(client, redirect, verifier, got["code"])


# ---------- The folder ----------
def find(stem: str, exts) -> Path | None:
    return next((f for f in sorted(FOLDER.iterdir()) if f.stem == stem and f.suffix.lower() in exts), None)


def read_item(stem: str) -> tuple[dict, list]:
    """Everything needed to upload one video, and a list of what's wrong with it."""
    video, text, cover = find(stem, VIDEO_EXTS), find(stem, (".txt",)), find(stem, COVER_TYPES)
    problems, title, description = [], "", ""
    if not video:
        problems.append("no video file")
    elif not video.stat().st_size:
        problems.append("the video file is empty")
    if text:
        title, _, description = text.read_text(encoding="utf-8-sig").strip().partition("\n")
        title, description = title.strip(), description.strip()
        if not title or len(title) > 100:
            problems.append(f"the title must be 1 to 100 characters (it's {len(title)})")
        if len(description) > 5000:
            problems.append(f"the description is over 5,000 characters ({len(description)})")
        if set("<>") & set(title + description):
            problems.append("YouTube doesn't allow < or > in the title or description")
    else:
        problems.append("no .txt file with the title and description")
    if not cover:
        problems.append("no cover picture")
    if not any(f.stem == stem for f in (ROOT / "lessons").rglob("*.html")):
        problems.append("the name doesn't match a lesson file")
    return {"video": video, "title": title, "description": description, "cover": cover}, problems


def check() -> None:
    stems = sorted({f.stem for f in FOLDER.iterdir() if f.suffix.lower() in VIDEO_EXTS})
    if not stems:
        print(f"No videos in {FOLDER}")
    for stem in stems:
        done = FOLDER / f"{stem}.youtube.json"
        if done.exists():
            state = json.loads(done.read_text())
            print(f"UPLOADED  {stem}  https://youtu.be/{state['id']}" + ("" if state.get("cover") else "  (cover not set; run upload again)"))
            continue
        problems = read_item(stem)[1]
        print(f"{'NOT READY' if problems else 'READY    '} {stem}" + "".join(f"\n            - {p}" for p in problems))


# ---------- Uploading ----------
def start_session(item: dict, status_part: dict) -> str:
    size = item["video"].stat().st_size
    body = json.dumps({
        "snippet": {"title": item["title"], "description": item["description"], "categoryId": "27", "defaultLanguage": "en"},
        "status": status_part}).encode()
    status, headers, answer = call("POST", f"{API}/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status", body, {
        **auth(), "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "application/octet-stream"})
    if status != 200 or not headers.get("Location"):
        fail("Starting the upload", status, answer)
    return headers["Location"]


def send(session: str, video: Path) -> str | None:
    """Send the file, asking YouTube how much it already has first. Returns the video id,
    or None if YouTube no longer knows this session."""
    size, offset, tries = video.stat().st_size, None, 0
    with video.open("rb") as f:
        while True:
            if offset is None:
                body, span = b"", f"bytes */{size}"
            else:
                f.seek(offset)
                body = f.read(CHUNK)
                span = f"bytes {offset}-{offset + len(body) - 1}/{size}"
            try:
                status, headers, answer = call("PUT", session, body, {**auth(), "Content-Range": span, "Content-Type": "application/octet-stream"})
            except OSError as err:
                status, headers, answer = 0, {}, str(err).encode()
            if status in (200, 201):
                print("\r  100%")
                return json.loads(answer)["id"]
            if status == 308:
                have = headers.get("Range")  # "bytes=0-1234"; missing when nothing has arrived
                new = int(have.rsplit("-", 1)[1]) + 1 if have else 0
                if offset is None or new > offset:
                    tries = 0 if offset is not None else tries
                else:
                    tries += 1
                offset = new
                print(f"\r  {offset * 100 // size}%", end="", flush=True)
            elif status in (404, 410):
                return None
            elif status == 0 or status == 429 or status >= 500:
                tries += 1
                offset = None  # ask again what arrived
            else:
                print()
                fail("Uploading", status, answer)
            if tries > 6:
                sys.exit("\nThe connection keeps failing. Run the same command again to carry on from here.")
            if tries:
                time.sleep(RETRY_WAIT * 2 ** (tries - 1))


def when(text: str) -> str:
    t = datetime.fromisoformat(text)
    t = (t if t.tzinfo else t.astimezone()).astimezone(timezone.utc)  # no zone given = this Mac's time
    if t < datetime.now(timezone.utc) + timedelta(minutes=15):
        sys.exit("The release time must be at least 15 minutes from now. (YouTube publishes past times immediately.)")
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def upload(name: str, at: str | None = None, private: bool = False) -> None:
    stem = Path(name).stem if Path(name).suffix.lower() in VIDEO_EXTS else name
    done, partial = FOLDER / f"{stem}.youtube.json", CONFIG / "partial.json"
    item, problems = read_item(stem)
    state = json.loads(done.read_text()) if done.exists() else {}
    if state.get("id") and state.get("cover"):
        sys.exit(f"Already uploaded: https://youtu.be/{state['id']}")
    if problems:
        sys.exit(f"{stem} isn't ready:\n  - " + "\n  - ".join(problems))
    channel = channel_name()
    if not state.get("id"):
        # Always say who can see it, and never leave it to YouTube's default.
        status_part = {"privacyStatus": "private" if private or at else "public", "embeddable": True, "publicStatsViewable": True,
                       "selfDeclaredMadeForKids": False}
        if at:
            status_part["publishAt"] = when(at)
        info = item["video"].stat()
        print(f"Uploading to {channel}: {item['title']}\n  {info.st_size / 1e6:.0f} MB, "
              + (f"private until {at}" if at else status_part["privacyStatus"]))
        same = {"file": str(item["video"]), "size": info.st_size, "mtime": info.st_mtime, "title": item["title"],
                "description": item["description"], "status": status_part}
        saved = json.loads(partial.read_text()) if partial.exists() else {}
        session = saved.get("session") if all(saved.get(k) == v for k, v in same.items()) else None
        vid = send(session, item["video"]) if session else None
        if not vid:
            session = start_session(item, status_part)
            save_private(partial, {**same, "session": session})
            vid = send(session, item["video"])
        if not vid:
            sys.exit("YouTube dropped the upload. Look in YouTube Studio before trying again.")
        state = {"id": vid, "status": status_part, "cover": False}
        done.write_text(json.dumps(state, indent=2) + "\n")
        partial.unlink(missing_ok=True)
    print(f"Uploaded: https://youtu.be/{state['id']}")
    status, _, body = call("POST", f"{API}/upload/youtube/v3/thumbnails/set?videoId={state['id']}&uploadType=media",
                           item["cover"].read_bytes(), {**auth(), "Content-Type": COVER_TYPES[item["cover"].suffix.lower()]})
    if status != 200:
        fail("The video is up, but setting its cover", status, body)
    state["cover"] = True
    done.write_text(json.dumps(state, indent=2) + "\n")
    print("Cover set.")
    status, _, body = call("GET", f"{API}/youtube/v3/videos?part=status&id={state['id']}", headers=auth())
    if status != 200 or not json.loads(body).get("items"):
        sys.exit("Couldn't read the video back. Check it in YouTube Studio.")
    live = json.loads(body)["items"][0]["status"]
    print(f"YouTube says: {live['privacyStatus']}" + (f", public at {live['publishAt']} (UTC)" if live.get("publishAt") else ""))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login").add_argument("secret_file")
    sub.add_parser("login-link").add_argument("secret_file")
    sub.add_parser("login-finish").add_argument("address")
    sub.add_parser("check")
    up = sub.add_parser("upload")
    up.add_argument("name")
    group = up.add_mutually_exclusive_group()
    group.add_argument("--at")
    group.add_argument("--private", action="store_true")
    a = p.parse_args()
    FOLDER.mkdir(parents=True, exist_ok=True)
    if a.cmd == "login":
        login(a.secret_file)
    elif a.cmd == "login-link":
        login_link(a.secret_file)
    elif a.cmd == "login-finish":
        login_finish(a.address)
    elif a.cmd == "check":
        check()
    else:
        upload(a.name, a.at, a.private)


if __name__ == "__main__":
    main()
