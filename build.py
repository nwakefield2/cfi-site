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
import hashlib
import html
import json
import re
from urllib.parse import quote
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


SITE_URL = "https://cfi.2timothy2.org/"
REPLAY_MARK = "<!-- deck-replay -->"
SEO_MARK = "<!-- seo -->"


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


def version_assets(site_dir: Path) -> None:
    """Tag the stylesheet and script links with a short code that changes when the file does,
    so returning visitors never see a new page with an old, saved stylesheet."""
    for page in ("index.html", "lessons.html"):
        f = site_dir / page
        text = f.read_text(encoding="utf-8")
        for asset in ("assets/style.css", "assets/site.js"):
            code = hashlib.sha256((site_dir / asset).read_bytes()).hexdigest()[:10]
            text = text.replace(f'"{asset}"', f'"{asset}?v={code}"')
        f.write_text(text, encoding="utf-8")


def url_of(rel: str) -> str:
    return SITE_URL + quote(rel)


def add_seo(site_dir: Path) -> None:
    """Search-engine extras, added to the copy GitHub publishes (_site):
    a sitemap, robots.txt, search/link-preview tags in each lesson deck, and plain
    links to every lesson inside lessons.html for crawlers that don't run JavaScript."""
    data = json.loads((site_dir / "data" / "lessons.json").read_text(encoding="utf-8"))
    lessons = [(c, l) for c in data["categories"] for l in c["lessons"]]

    # Lesson decks: canonical URL, description, and link-preview tags
    for c, l in lessons:
        f = site_dir / l["href"]
        text = f.read_text(encoding="utf-8", errors="ignore")
        if SEO_MARK in text:
            continue
        e = lambda s: html.escape(s, quote=True)
        desc = l["description"] or f"{l['title']}: a {c['name']} lesson from Nathan Wakefield, CFI."
        tags = [SEO_MARK, f'<link rel="canonical" href="{e(url_of(l["href"]))}">']
        if not meta(text, "description"):
            tags.append(f'<meta name="description" content="{e(desc)}">')
        tags += [
            '<meta name="author" content="Nathan Wakefield, CFI">',
            '<link rel="license" href="https://creativecommons.org/licenses/by/4.0/">',
            '<meta property="og:type" content="article">',
            f'<meta property="og:title" content="{e(l["title"])}">',
            f'<meta property="og:description" content="{e(desc)}">',
            f'<meta property="og:url" content="{e(url_of(l["href"]))}">',
            f'<meta property="og:image" content="{SITE_URL}images/social-card.jpg">',
            '<meta name="twitter:card" content="summary_large_image">',
        ]
        i = text.lower().find("</head>")
        if i != -1:
            f.write_text(text[:i] + "\n".join(tags) + "\n" + text[i:], encoding="utf-8")

    # Plain lesson links inside the library (site.js replaces them with the full cards)
    lib = site_dir / "lessons.html"
    page = lib.read_text(encoding="utf-8")
    links = "".join(
        f'<h2>{html.escape(c["name"])}</h2><ul>' + "".join(
            f'<li><a href="{html.escape(l["href"])}">{html.escape(l["title"])}</a>: {html.escape(l["description"])}</li>'
            for l in c["lessons"]) + "</ul>"
        for c in data["categories"])
    page = page.replace('<div id="library"></div>', f'<div id="library">{links}</div>', 1)
    lib.write_text(page, encoding="utf-8")

    # Sitemap and robots.txt
    urls = [SITE_URL, SITE_URL + "lessons.html"] + [url_of(l["href"]) for _, l in lessons]
    (site_dir / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{html.escape(u)}</loc></url>\n" for u in urls) + "</urlset>\n", encoding="utf-8")
    (site_dir / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}sitemap.xml\n", encoding="utf-8")
    (site_dir / "data" / "urls.txt").write_text("\n".join(urls) + "\n", encoding="utf-8")
    print(f"seo: sitemap with {len(urls)} pages")


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--inject":
        inject_replay(Path(sys.argv[2]))
        add_seo(Path(sys.argv[2]))
        version_assets(Path(sys.argv[2]))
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
