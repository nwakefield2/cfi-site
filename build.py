#!/usr/bin/env python3
"""
Regenerates the site's data files from the folders:

  lessons/<category-folder>/<lesson>.html  ->  data/lessons.json
  images/gallery/<photo>.jpg               ->  data/gallery.json

You normally never need to run this yourself: GitHub runs it on every push.
Run it locally (python3 build.py) only if you want to preview new lessons.

Naming tips
  * Folder names become category names:  "02-private-pilot" -> "Private Pilot"
  * Leading numbers ("01-", "02_") only control order and are hidden.
  * A lesson's title comes from its <title> tag (or first <h1>).
  * Card summaries live in lessons/descriptions.json, keyed by file name, so they
    survive re-exporting a deck. (A <meta name="description"> in the deck also works.)
"""
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LESSONS = ROOT / "lessons"
GALLERY = ROOT / "images" / "gallery"
DATA = ROOT / "data"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
SMALL_WORDS = {"a", "an", "and", "of", "the", "to", "in", "on", "for", "or", "vs", "at", "with", "from", "by"}
KEEP_UPPER = {"acs", "faa", "ifr", "vfr", "cfi", "cfii", "atc", "adm", "crm", "vor", "gps", "ils", "rnav", "far", "aim", "ppl", "xc"}


def pretty(name: str) -> str:
    """'02-private-pilot' -> 'Private Pilot'"""
    name = re.sub(r"^\d+[\s._-]*", "", Path(name).stem if "." in name else name)
    words = re.split(r"[\s_-]+", name.strip())
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if lw in KEEP_UPPER or re.fullmatch(r"n\d{1,5}[a-z]{0,2}", lw):  # tail numbers

            out.append(lw.upper())
        elif i > 0 and lw in SMALL_WORDS:
            out.append(lw)
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out) or name


def meta(text: str, name: str) -> str | None:
    for pat in (
        rf'<meta[^>]+name=["\']{name}["\'][^>]+content=["\']([^"\']*)["\']',
        rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+name=["\']{name}["\']',
    ):
        m = re.search(pat, text, re.I)
        if m:
            return html.unescape(m.group(1)).strip() or None
    return None


def title_of(text: str, fallback: str) -> str:
    for pat in (r"<title[^>]*>(.*?)</title>", r"<h1[^>]*>(.*?)</h1>"):
        m = re.search(pat, text, re.I | re.S)
        if m:
            t = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
            t = re.sub(r"\s+", " ", t)
            if t:
                return t
    return fallback


def build_lessons() -> dict:
    desc_file = LESSONS / "descriptions.json"
    descriptions = json.loads(desc_file.read_text(encoding="utf-8")) if desc_file.exists() else {}
    categories: dict[str, dict] = {}
    for f in sorted(LESSONS.rglob("*.html")):
        if any(part.lower() == "handouts" for part in f.relative_to(LESSONS).parts[:-1]):
            continue
        rel = f.relative_to(ROOT).as_posix()
        parts = f.relative_to(LESSONS).parts
        folder = parts[0] if len(parts) > 1 else "00-general"
        text = f.read_text(encoding="utf-8", errors="ignore")
        cat_name = meta(text, "lesson-category") or pretty(folder)
        cat = categories.setdefault(folder, {"name": cat_name, "lessons": []})
        cat["lessons"].append({
            "title": title_of(text, pretty(f.name)),
            "description": descriptions.get(f.name) or meta(text, "description") or "",
            "href": rel,
            "file": f.name,
            "sizeKB": round(f.stat().st_size / 1024),
        })
    ordered = [categories[k] for k in sorted(categories)]
    attach_handouts(ordered)
    return {"count": sum(len(c["lessons"]) for c in ordered), "categories": ordered}


def attach_handouts(categories: list) -> None:
    """Link PDFs in lessons/Handouts to their lesson.
    Name them "<lesson title> - <button label>.pdf", e.g.
    "C172N Electrical System - Quiz.pdf" adds a "Quiz" button to that lesson's card."""
    folders = [d for d in LESSONS.iterdir() if d.is_dir() and d.name.lower() == "handouts"]
    by_title = {l["title"].lower(): l for c in categories for l in c["lessons"]}
    for folder in folders:
        for f in sorted(folder.glob("*.pdf")):
            title, sep, label = f.stem.rpartition(" - ")
            lesson = by_title.get(title.strip().lower()) if sep else None
            if lesson is None:
                print(f"WARNING: handout not linked to a lesson (name it '<lesson title> - <label>.pdf'): {f.name}")
                continue
            lesson.setdefault("extras", []).append(
                {"label": label.strip(), "href": f.relative_to(ROOT).as_posix(), "file": f.name})
    for c in categories:  # answer keys after the handouts they answer
        for l in c["lessons"]:
            l.get("extras", []).sort(key=lambda x: ("key" in x["label"].lower(), x["label"]))


def build_gallery() -> list:
    if not GALLERY.exists():
        return []
    return [
        {"src": p.relative_to(ROOT).as_posix(), "caption": pretty(p.name)}
        for p in sorted(GALLERY.iterdir())
        if p.suffix.lower() in IMAGE_EXTS
    ]


REPLAY_MARK = "<!-- deck-replay -->"


def inject_replay(site_dir: Path) -> None:
    """Add assets/deck-replay.js to every published lesson that has animated drawings.
    Runs on the copy GitHub publishes (_site), so the original decks stay untouched."""
    script = (ROOT / "assets" / "deck-replay.js").read_text(encoding="utf-8")
    tag = f"{REPLAY_MARK}<script>{script}</script>"
    n = 0
    for f in sorted((site_dir / "lessons").rglob("*.html")):
        text = f.read_text(encoding="utf-8", errors="ignore")
        if REPLAY_MARK in text or "data-still=" not in text:
            continue
        i = text.lower().rfind("</body>")
        text = text[:i] + tag + text[i:] if i != -1 else text + tag
        f.write_text(text, encoding="utf-8")
        n += 1
    print(f"replay script added to {n} lesson(s)")


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--inject":
        inject_replay(Path(sys.argv[2]))
        return
    DATA.mkdir(exist_ok=True)
    lessons = build_lessons()
    gallery = build_gallery()
    (DATA / "lessons.json").write_text(json.dumps(lessons, indent=2) + "\n", encoding="utf-8")
    (DATA / "gallery.json").write_text(json.dumps(gallery, indent=2) + "\n", encoding="utf-8")
    print(f"lessons: {lessons['count']} in {len(lessons['categories'])} categories")
    print(f"gallery: {len(gallery)} photos")


if __name__ == "__main__":
    main()
