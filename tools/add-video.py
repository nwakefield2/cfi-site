#!/usr/bin/env python3
"""
Attach a YouTube video to a lesson:

  python3 tools/add-video.py https://youtu.be/_kYZNpoZwBY "01-How an Airplane Flies.html"

Looks up the length, date and description, saves the cover picture (from ~/Movies/CFI Uploads if it's
there, otherwise from YouTube) as images/video-<lesson>.webp,
and records it all in lessons/videos.json. Then run build.py. Running it again for the same lesson
replaces that lesson's video. Needs cwebp (brew install webp).
"""
import json
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VIDEOS = ROOT / "lessons" / "videos.json"
UPLOADS = Path.home() / "Movies" / "CFI Uploads"


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    link, lesson = sys.argv[1], Path(sys.argv[2]).name
    m = re.search(r"(?:youtu\.be/|[?&]v=|/shorts/|/embed/|/live/)([\w-]{11})", link)
    if not m:
        sys.exit(f"Not a YouTube video link: {link}")
    vid = m[1]
    found = [f for f in (ROOT / "lessons").rglob("*.html") if f.name == lesson]
    if len(found) != 1:
        sys.exit(f"Expected one lesson named {lesson!r}, found {len(found)}")

    page = get(f"https://www.youtube.com/watch?v={vid}").decode("utf-8", "ignore")

    def field(name: str) -> str:
        hit = re.search(rf'"{name}":("(?:[^"\\]|\\.)*")', page)
        if not hit:
            sys.exit(f"YouTube didn't give the video's {name}. Is it public or unlisted?")
        return json.loads(hit[1])

    entry = {
        "id": vid,
        "seconds": int(field("lengthSeconds")),
        "date": field("uploadDate"),
        "description": field("shortDescription").split("\n\n")[0].replace("\n", " ").strip(),
    }
    if not entry["seconds"]:
        sys.exit("YouTube is still processing this video. Try again in a few minutes.")
    own = [f for x in (".jpg", ".jpeg", ".png") if (f := UPLOADS / (Path(lesson).stem + x)).exists()]
    if own:  # the original cover, so the site doesn't depend on YouTube having it yet
        cover = own[0].read_bytes()
    else:
        try:
            cover = get(f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg")
        except urllib.error.HTTPError:
            sys.exit("No full-size cover picture yet. Add a custom thumbnail on YouTube, or try again in a few minutes.")
    slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"^\d+[\s._-]*", "", Path(lesson).stem).lower()).strip("-")
    entry["cover"] = f"images/video-{slug}.webp"
    with tempfile.TemporaryDirectory() as tmp:
        jpg = Path(tmp) / "cover.jpg"
        jpg.write_bytes(cover)
        subprocess.run(["cwebp", "-quiet", "-q", "82", "-resize", "1280", "720", str(jpg), "-o", str(ROOT / entry["cover"])], check=True)

    videos = json.loads(VIDEOS.read_text(encoding="utf-8")) if VIDEOS.exists() else {}
    videos[lesson] = entry
    VIDEOS.write_text(json.dumps(videos, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{lesson}: {entry['seconds'] // 60} min {entry['seconds'] % 60} s, cover {entry['cover']}")


if __name__ == "__main__":
    main()
