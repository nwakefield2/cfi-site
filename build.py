#!/usr/bin/env python3
"""
Regenerates the site's data files from the folders:

  lessons/<folder>/<lesson>.html           ->  data/lessons.json
  lessons/courses.json + each syllabus     ->  courses/<course>.html
  images/gallery/<photo>.jpg               ->  data/gallery.json

You normally never need to run this yourself: GitHub runs it on every push.
Run it locally (python3 build.py) only if you want to preview new lessons.

Naming tips
  * lessons/courses.json says which folders belong to which course. A folder that
    isn't listed there gets its own heading:  "06-tailwheel" -> "Tailwheel"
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


def lesson_entry(f: Path, text: str, descriptions: dict) -> dict:
    desc = descriptions.get(f.name) or meta(text, "description") or ""
    return {
        "title": title_of(text, pretty(f.name)),
        "description": re.sub(r"^Lesson [\d.]+\s+", "", desc),  # the number is shown separately
        "href": f.relative_to(ROOT).as_posix(),
        "file": f.name,
        "sizeKB": round(f.stat().st_size / 1024),
    }


def read_syllabus(f: Path) -> dict:
    """Pull the structure out of a course syllabus: its stages, its lessons in order, and its tables.
    The course pages are built from this, so editing a syllabus updates its course page."""
    text = f.read_text(encoding="utf-8")
    text = text[text.index("<main"):]
    strip = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()
    stages, tables = [], {}
    for m in re.finditer(r"<h2[^>]*>(.*?)</h2>(.*?)(?=<h2|</main>)", text, re.S):
        name, body = strip(m[1]), m[2]
        lessons = []
        for a in re.findall(r"<article[^>]*>(.*?)</article>", body, re.S):
            head = re.search(r'<h3[^>]*>(.*?)<a href="([^"]+)"[^>]*>', a, re.S)
            info = re.search(r'<p class="meta">(.*?)</p>', a, re.S)
            if not head:
                print(f"WARNING: a lesson in {f.name} has no link: {strip(a)[:60]}")
                continue
            fields = {strip(k).rstrip(":"): strip(v) for k, v in re.findall(r"<p><b>(.*?)</b>(.*?)</p>", a, re.S)}
            lessons.append({
                "path": (f.parent / html.unescape(head[2])).resolve(),
                "num": strip(head[1]),
                "time": re.sub(r"(\d) (?=flight|ground|dual|solo|night|oral)", r"\1 hr ", strip(info[1]).split(" · ")[0]) if info else "",
                "refs": " · ".join(strip(info[1]).split(" · ")[1:]) if info else "",
                "goal": re.sub(r"^The learner will ", "", fields.get("Objective", "")),
                "topics": fields.get("Content", "").rstrip("."),
                "done": fields.get("Completion", ""),
            })
        if lessons:
            stages.append({"name": name, "lessons": lessons})
        else:
            rows = [[strip(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)]
                    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S)]
            if rows:
                tables[name] = rows
    return {"stages": stages, "tables": tables}


def build_lessons() -> dict:
    """Group lessons by course (lessons/courses.json). Inside a course, lessons follow the syllabus;
    any others in its folders are listed under "More lessons". A folder that isn't in
    courses.json still shows up, under its own name."""
    desc_file = LESSONS / "descriptions.json"
    descriptions = json.loads(desc_file.read_text(encoding="utf-8")) if desc_file.exists() else {}
    courses = json.loads((LESSONS / "courses.json").read_text(encoding="utf-8"))
    folders: dict[str, list] = {}
    for f in sorted(LESSONS.rglob("*.html")):
        parts = f.relative_to(LESSONS).parts
        if any(p.lower() == "handouts" for p in parts[:-1]):
            continue
        folders.setdefault(parts[0] if len(parts) > 1 else "00-general", []).append(f)

    known = {x for c in courses for x in c["folders"]}
    courses = courses + [{"name": pretty(x), "folders": [x]} for x in sorted(folders) if x not in known]
    out = []
    for c in courses:
        files = [f for x in c["folders"] for f in folders.get(x, [])]
        syllabus = LESSONS / c["syllabus"] if c.get("syllabus") else None
        plan = read_syllabus(syllabus) if syllabus else {"stages": [], "tables": {}}
        entries = {f.resolve(): lesson_entry(f, f.read_text(encoding="utf-8", errors="ignore"), descriptions)
                   for f in files if f != syllabus}
        lessons = []
        for s in plan["stages"]:
            for item in s["lessons"]:
                e = entries.pop(item["path"], None)
                if e is None:
                    print(f"WARNING: {c['name']} syllabus lists a lesson that isn't in its folders: {item['path'].name}")
                    continue
                e.update({k: v for k, v in item.items() if k != "path"}, section=s["name"])
                lessons.append(e)
        for e in entries.values():
            e["section"] = "More lessons" if plan["stages"] else "Lessons"
            lessons.append(e)
        if not lessons:
            continue
        cat = {k: c[k] for k in ("name", "slug", "audience", "icon", "tagline", "notice", "cta") if k in c}
        if syllabus:
            cat["syllabus"] = syllabus.relative_to(ROOT).as_posix()
        if "slug" in c:
            cat["page"] = f"courses/{c['slug']}.html"
        out.append({**cat, "tables": plan["tables"], "lessons": lessons})
    attach_handouts(out)
    attach_videos(out)
    return {"count": sum(len(c["lessons"]) for c in out), "categories": out}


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


def attach_videos(categories: list) -> None:
    """Add the videos in lessons/videos.json (made by tools/add-video.py) to their lessons."""
    f = LESSONS / "videos.json"
    videos = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    for c in categories:
        for l in c["lessons"]:
            v = videos.pop(l["file"], None)
            if v:
                l["video"] = {**v, "minutes": max(1, round(v["seconds"] / 60))}
    for name in videos:
        print(f"WARNING: lessons/videos.json has a video for a lesson that isn't there: {name}")


def build_gallery() -> list:
    if not GALLERY.exists():
        return []
    return [
        {"src": p.relative_to(ROOT).as_posix(), "caption": pretty(p.name)}
        for p in sorted(GALLERY.iterdir())
        if p.suffix.lower() in IMAGE_EXTS
    ]


NAV = """<nav class="nav">
  <div class="wrap">
    <a class="brand" href="../index.html">
      <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z"/></svg>
      N. Wakefield, CFI
    </a>
    <ul>
      <li><a href="../index.html#services">Training</a></li>
      <li class="hide-sm"><a href="../index.html#about">About</a></li>
      <li><a href="../lessons.html" class="active">Courses</a></li>
      <li><a href="../index.html#contact">Contact</a></li>
    </ul>
  </div>
</nav>"""


def course_page(c: dict) -> str:
    """One course page, built from the syllabus. Extra text for a course (such as the companion
    course's insurance note) lives in _courses/<slug>.html."""
    e = lambda s: html.escape(str(s), quote=True)
    link = lambda href: e("../" + quote(href))
    sections: dict[str, list] = {}
    for l in c["lessons"]:
        sections.setdefault(l["section"], []).append(l)
    purposes = {r[0].split(":")[0]: r[1] for n in ("Stages", "Two parts") for r in c["tables"].get(n, [])[1:]}

    def video(l: dict) -> str:
        v = l.get("video")
        if not v:
            return ""
        watch = f"https://youtu.be/{v['id']}"
        ld = json.dumps({"@context": "https://schema.org", "@type": "VideoObject", "name": l["title"],
                         "description": v["description"], "thumbnailUrl": SITE_URL + v["cover"], "uploadDate": v["date"],
                         "duration": f"PT{v['seconds'] // 60}M{v['seconds'] % 60}S", "url": watch,
                         "embedUrl": f"https://www.youtube.com/embed/{v['id']}"}, ensure_ascii=False).replace("</", "<\\/")
        return f"""<figure class="video">
              <a href="{watch}" data-video="{e(v["id"])}" data-title="{e(l["title"])}" target="_blank" rel="noopener" aria-label="Play video: {e(l["title"])} ({v["minutes"]} min)">
                <img src="{link(v["cover"])}" width="1280" height="720" loading="lazy" alt="">
                <span class="play" aria-hidden="true"></span>
              </a>
              <figcaption>Watch the lesson ({v["minutes"]} min)</figcaption>
              <script type="application/ld+json">{ld}</script>
            </figure>"""

    def row(l: dict) -> str:
        goal = l.get("goal", "")
        more = "".join(f"<p><strong>{k}:</strong> {e(v)}</p>" for k, v in (
            ("Goal", goal[:1].upper() + goal[1:]), ("Topics", l.get("topics", "").replace("; ", ", ")),
            ("You're done when", l.get("done", "")), ("Study", l.get("refs", ""))) if v)
        extras = "".join(f'<a href="{link(x["href"])}" target="_blank" rel="noopener">{e(x["label"])}</a>' for x in l.get("extras", []))
        num, when = e(l.get("num", "")), e(l.get("time", ""))
        return f"""<li class="lrow" data-href="{e(l["href"])}">
          <span class="num">{num}</span>
          <div>
            <h3><a href="{link(l["href"])}" target="_blank" rel="noopener">{e(l["title"])}</a></h3>
            <p>{e(l["description"])}</p>{video(l)}
            {f"<details><summary>Lesson details</summary>{more}</details>" if more else ""}
            <div class="links">{extras}</div>
          </div>
          <span class="time">{when}</span>
        </li>"""

    stages = ""
    for name, lessons in sections.items():
        purpose = purposes.get(name.split(":")[0], "")
        stages += f"""
  <section class="stage">
    <h2>{e(name)} <small>{len(lessons)} lesson{"" if len(lessons) == 1 else "s"}</small></h2>
    {f"<p>{e(purpose)}</p>" if purpose else ""}
    <ol class="rows">{"".join(row(l) for l in lessons)}</ol>
  </section>"""

    def table(name: str, title: str) -> str:
        rows = c["tables"].get(name)
        if not rows:
            return ""
        head = "".join(f"<th>{e(x)}</th>" for x in rows[0])
        body = "".join("<tr>" + "".join(f"<td>{e(x)}</td>" for x in r) + "</tr>" for r in rows[1:])
        return f'<details class="extra"><summary>{title}</summary><div class="scroll"><table><tr>{head}</tr>{body}</table></div></details>'

    tables = table("Which ground lesson goes with which flight", "Which ground lesson goes with which flight?") \
        + table("Aeronautical experience", "FAA experience requirements, and where you meet them") \
        + table("Checked against the pre-solo list", "How this compares with student pilot pre-solo training")
    intro_file = ROOT / "_courses" / f"{c['slug']}.html"
    intro = intro_file.read_text(encoding="utf-8") if intro_file.exists() else ""
    ground = sum(1 for l in c["lessons"] if "flight" not in l["section"].lower() and l["section"] == "Ground school")
    flight = sum(1 for l in c["lessons"] if l["section"].startswith("Stage") or l["section"] == "In the airplane")
    counts = [f"{ground} ground lessons", f"{flight} flight-course lessons"] if flight else [f"{len(c['lessons'])} lessons"]
    more = len(c["lessons"]) - ground - flight
    if flight and more:
        counts.append(f"{more} more lesson{'' if more == 1 else 's'}")
    buttons = ""
    if c.get("cta"):
        buttons += f'<a class="btn btn-primary" href="../index.html#contact">{e(c["cta"])}</a>'
    if c.get("syllabus"):
        buttons += f'<a class="btn btn-ghost" href="{link(c["syllabus"])}" target="_blank" rel="noopener">Full syllabus</a>'
    url = SITE_URL + c["page"]
    ld = json.dumps({"@context": "https://schema.org", "@type": "Course", "name": f"{c['name']} course", "url": url,
                     "description": c["tagline"], "isAccessibleForFree": True,
                     "provider": {"@type": "Person", "name": "Nathan Wakefield", "url": SITE_URL}}, ensure_ascii=False)
    return f"""<!doctype html>
<!-- Built by build.py from the course syllabus and lessons/courses.json. Edit those, not this file. -->
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{e(c["name"])} Course: Free Lessons and Syllabus · Nathan Wakefield, CFI</title>
  <meta name="description" content="{e(c["tagline"])}">
  <link rel="canonical" href="{url}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{e(c["name"])} Course · Nathan Wakefield, CFI">
  <meta property="og:description" content="{e(c["tagline"])}">
  <meta property="og:url" content="{url}">
  <meta property="og:image" content="{SITE_URL}images/social-card.jpg">
  <meta name="twitter:card" content="summary_large_image">
  <script type="application/ld+json">{ld}</script>
  <link rel="icon" href="../images/favicon.svg" type="image/svg+xml">
  <link rel="stylesheet" href="../assets/style.css">
</head>
<body data-root="../">

{NAV}

<header class="page-head">
  <div class="wrap">
    <p class="eyebrow">{e(c["audience"])}</p>
    <h1>{e(c["name"])}</h1>
    <p>{e(c["tagline"])}</p>
    <ul class="counts">{"".join(f"<li>{x}</li>" for x in counts)}</ul>
    {f'<div class="btn-row">{buttons}</div>' if buttons else ""}
  </div>
</header>

<main class="wrap course">
{f'<p class="note">{e(c["notice"])}</p>' if c.get("notice") else ""}
{intro}
{stages}
{f'<section class="stage"><h2>Good to know</h2>{tables}</section>' if tables else ""}
  <p class="note">These materials supplement, and don't replace, instruction from a certificated flight instructor, your airplane's
    handbook, and current FAA publications. Lessons are <a href="../lessons.html#license">free to use and adapt</a>.</p>
  <p><a href="../lessons.html">← All courses and lessons</a></p>
</main>

<footer>
  <div class="wrap"><span>© <span id="year"></span> Nathan Wakefield</span><span>cfi.2timothy2.org</span><span>This site uses Google Analytics cookies to count visits. <a href="https://policies.google.com/technologies/partner-sites" style="color:inherit">How Google uses this data</a> · <a href="../privacy.html" style="color:inherit">Privacy policy</a></span></div>
</footer>
<script src="../assets/site.js"></script>
</body>
</html>
"""


def build_courses(data: dict) -> None:
    out = ROOT / "courses"
    out.mkdir(exist_ok=True)
    for c in data["categories"]:
        if c.get("page"):
            (ROOT / c["page"]).write_text(course_page(c), encoding="utf-8")
        c.pop("tables", None)  # only the course pages need these


SITE_URL = "https://cfi.2timothy2.org/"
REPLAY_MARK = "<!-- deck-replay -->"
SEO_MARK = "<!-- seo -->"
BACK_STYLE = """
<style>.site-back{display:block;padding:8px 14px;background:#0f2340;color:#eef1ea!important;font:600 14px/1.4 Arial,sans-serif;text-decoration:none}
.site-back:hover,.site-back:focus-visible{text-decoration:underline}
@media(min-width:900px){.site-back.deck{position:fixed;left:14px;top:12px;z-index:60;border-radius:8px;opacity:.55}.site-back.deck:hover,.site-back.deck:focus-visible{opacity:1}}
@media print{.site-back{display:none!important}}</style>"""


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
    for f in [site_dir / "index.html", site_dir / "lessons.html", site_dir / "privacy.html", *sorted((site_dir / "courses").glob("*.html"))]:
        text = f.read_text(encoding="utf-8")
        for asset in ("assets/style.css", "assets/site.js"):
            code = hashlib.sha256((site_dir / asset).read_bytes()).hexdigest()[:10]
            text = text.replace(f'{asset}"', f'{asset}?v={code}"')
        f.write_text(text, encoding="utf-8")


def add_analytics(site_dir: Path) -> None:
    """Put assets/analytics.js (visitor counting) in the head of every published page."""
    script = f"<script>{(ROOT / 'assets' / 'analytics.js').read_text(encoding='utf-8')}</script>\n"
    n = 0
    for f in sorted(site_dir.rglob("*.html")):
        text = f.read_text(encoding="utf-8", errors="ignore")
        i = text.lower().find("</head>")
        if i == -1 or script in text:
            continue
        f.write_text(text[:i] + script + text[i:], encoding="utf-8")
        n += 1
    print(f"analytics added to {n} pages")


def url_of(rel: str) -> str:
    return SITE_URL + quote(rel)


def add_seo(site_dir: Path) -> None:
    """Search-engine extras, added to the copy GitHub publishes (_site):
    a sitemap, robots.txt, search/link-preview tags in each lesson deck, and plain
    links to every lesson inside lessons.html for crawlers that don't run JavaScript."""
    data = json.loads((site_dir / "data" / "lessons.json").read_text(encoding="utf-8"))
    lessons = [(c, l) for c in data["categories"] for l in c["lessons"]]
    lessons += [(c, {"href": c["syllabus"], "title": f"{c['name']} Syllabus", "description": c["tagline"]})
                for c in data["categories"] if c.get("syllabus")]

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
        if i == -1:
            continue
        text = text[:i] + "\n".join(tags) + BACK_STYLE + "\n" + text[i:]
        back = quote("../" * (len(Path(l["href"]).parts) - 1) + c.get("page", "lessons.html"))
        fixed = "" if l["href"] == c.get("syllabus") else " deck"  # a link home, for people who arrive from a search
        text = re.sub(r"(<body[^>]*>)", lambda m: f'{m[1]}<a class="site-back{fixed}" href="{back}">← {e(c["name"])} course</a>', text, count=1)
        f.write_text(text, encoding="utf-8")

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
    urls = [SITE_URL, SITE_URL + "lessons.html", SITE_URL + "privacy.html"] + [SITE_URL + c["page"] for c in data["categories"] if c.get("page")] + [url_of(l["href"]) for _, l in lessons]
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
        add_analytics(Path(sys.argv[2]))
        return
    DATA.mkdir(exist_ok=True)
    lessons = build_lessons()
    build_courses(lessons)
    gallery = build_gallery()
    (DATA / "lessons.json").write_text(json.dumps(lessons, indent=2) + "\n", encoding="utf-8")
    (DATA / "gallery.json").write_text(json.dumps(gallery, indent=2) + "\n", encoding="utf-8")
    print(f"lessons: {lessons['count']} in {len(lessons['categories'])} courses")
    print(f"gallery: {len(gallery)} photos")


if __name__ == "__main__":
    main()
