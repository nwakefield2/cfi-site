# cfi.2timothy2.org

Personal flight instructor site: bio, services, photos, and a lesson-plan library.
Plain HTML/CSS/JS with no framework. Hosted free on GitHub Pages.

## Adding a lesson (the everyday task)

1. Save the HTML slide deck from Claude.
2. Drop it into a category folder under `lessons/`, for example
   `lessons/02-private-pilot/03-slow-flight-and-stalls.html`
3. Commit and push (GitHub Desktop: *Commit to main* → *Push origin*).

That's it. GitHub rebuilds the lesson list automatically, and the site updates in about a minute.

- **Title** shown on the card comes from the deck's `<title>` tag.
- **Card description** (optional): add a line to `lessons/descriptions.json`, keyed by the file name:
  `"03-Slow Flight and Stalls.html": "Slow flight, power-off and power-on stalls per the PPL ACS"`
  (Stored separately so re-exporting a deck from Claude doesn't wipe it.)
- **Animations:** when the site is published, each deck gets a small script (`assets/deck-replay.js`)
  that replays a slide's animated drawings every time you go to that slide. Double-click a drawing
  to replay it. Your deck files themselves are not changed.
- **Notes PDF:** when the site is published, each lesson also gets a PDF handout: a small picture of
  every slide with its speaker notes beside it (like PowerPoint's notes pages). The lesson card shows
  a **Notes PDF** button. Nothing to do on your part; it comes from the speaker notes in the deck.
- **Extra handouts (quizzes, worksheets, answer keys):** put the PDF in `lessons/Handouts/` and name it
  `<lesson title> - <button label>.pdf`, e.g. `C172N Electrical System - Quiz.pdf`. It shows up as a
  **Quiz** button on that lesson's card. The lesson title is the one shown on its card.
- **Which course a lesson belongs to** depends on its folder. `lessons/courses.json` lists the folders for each course.
  A new folder that isn't listed there still shows up in the library, under its own name.

## Uploading a video to YouTube

Videos wait in `~/Movies/CFI Uploads`, outside iCloud and outside this project. Each one is three files named after its
lesson: the video, a `.txt` (title on the first line, then the description), and a cover picture.
`INSTRUCTIONS.md` in that folder has the details.

```sh
python3 tools/upload-video.py check                     # what's ready
python3 tools/upload-video.py upload "02-Lesson Name"   # uploads as public
```

Add `--at "2026-12-28 07:00"` to release it later, or `--private` to keep it hidden. The one-time `login` step is
described at the top of the script. The sign-in is stored in `~/.config/cfi-youtube`; never put it in this project.

## Adding a video to a lesson

```sh
python3 tools/add-video.py https://youtu.be/VIDEO_ID "01-How an Airplane Flies.html"
python3 build.py
```

The first line gets the length, date and cover picture from YouTube and records them in `lessons/videos.json`.
The video then shows under that lesson on its course page, with a link in the lesson library. Commit and push to publish.
If you rename a lesson file, rename it in `lessons/videos.json` too.
(The Flying Companion introduction video is separate; it's in `_courses/flying-companion.html`.)

## Courses

Each course has a page (`courses/<name>.html`) that is **built for you**. Don't edit those files; edit these instead:

- **Lessons, order, goals, and tables** come from the course syllabus, the `00-… Syllabus.html` file in its folder.
  Add a lesson to the syllabus and it appears in that spot on the course page. A lesson that's in the folder but not in
  the syllabus is listed under "More lessons".
- **Course name, tagline, order, and button** are in `lessons/courses.json`.
- **The Flying Companion introduction and insurance note** are in `_courses/flying-companion.html`. Another course can
  have an introduction too: name the file after the course's `slug`.
- Don't rename lesson files or folders without updating the links in the syllabus. The build prints a warning if a
  syllabus lists a lesson it can't find.

## License

Lesson slides and handouts are shared under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), except material from others (FAA charts and
illustrations, credited photos). The notice is on `lessons.html`. If a new lesson uses someone else's
image, credit it on the slide with its license. Pictures shared by several lessons are in `lessons/images/`; `faa-` files come from FAA handbooks (public domain) and `commons-` files from Wikimedia Commons, credited on each slide. Don't include scanned POH pages; point students to the figure instead.

## Adding photos

- Headshot: `images/headshot.jpg` (portrait, about 4:5)
- Gallery: drop photos into `images/gallery/`. The file name becomes the caption, so
  `02-first-solo-day.jpg` shows as "First Solo Day". Resize to roughly 1600px wide first.
- Use JPEG, not iPhone HEIC (most browsers can't show HEIC). In Photos, use File → Export → JPEG.
  This also lets you drop location data, which you don't want on a public site.
- `photo-originals/` holds the full-size originals and is never uploaded.

## Editing text

Bio, services, rates, and contact info are all in `index.html`. Search for `EDIT`.

## Preview on your Mac

```sh
python3 build.py              # refresh the lesson/photo lists
python3 -m http.server 8000   # then open http://localhost:8000
```

(Opening `index.html` by double-clicking won't load the lessons or photos; use the server above.)

## One-time hosting setup

1. Create a GitHub repo (e.g. `cfi-site`) and push this folder to its `main` branch.
2. Repo → **Settings → Pages** → Source: **GitHub Actions**.
3. Same page → **Custom domain**: `cfi.2timothy2.org` → Save, then tick **Enforce HTTPS** once it's available.
4. At your DNS provider for 2timothy2.org, add:

   | Type  | Name | Value                     |
   |-------|------|---------------------------|
   | CNAME | cfi  | `<your-github-username>.github.io` |

DNS can take a few minutes to a few hours to take effect.

## Search engines
Nothing to do when you add lessons. Each publish builds `sitemap.xml` and `robots.txt`, adds search and
link-preview tags to every lesson deck, and notifies Bing and other IndexNow engines of the pages.
The 32-character `.txt` file in the main folder is the IndexNow key; leave it in place.
`images/social-card.jpg` is the picture shown when the site is shared in a text or post.
