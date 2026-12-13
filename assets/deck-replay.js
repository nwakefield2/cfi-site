/* Replays a slide's animated drawings every time that slide is shown.
 *
 * Claude's exported decks draw diagrams as SVG images with built-in animation.
 * The browser starts every image's animation when the file loads, so by the
 * time you reach slide 9 its animation finished long ago. This restarts the
 * animated images on a slide whenever it becomes the current slide (or scrolls
 * into view), and replays one if you double-click it.
 *
 * build.py inlines this file into each lesson when the site is published;
 * your original deck files are never changed.
 */
(function () {
  if (window.__deckReplay) return;
  window.__deckReplay = true;
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  var SVG = /^data:image\/svg\+xml(;base64)?,/;

  function toBlobUrl(src) {
    var m = SVG.exec(src);
    if (!m) return null;
    var body = src.slice(m[0].length);
    try {
      var data;
      if (m[1]) {
        var bin = atob(body), bytes = new Uint8Array(bin.length);
        for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        data = bytes;
      } else {
        data = decodeURIComponent(body);
      }
      return URL.createObjectURL(new Blob([data], { type: "image/svg+xml" }));
    } catch (e) {
      return null;
    }
  }

  // Remember each animated image's moving version before anything swaps it.
  var images = [];
  document.querySelectorAll("img[data-still]").forEach(function (img) {
    var src = img.getAttribute("src");
    if (!src || src === img.getAttribute("data-still") || !SVG.test(src)) return;
    img.__animSrc = src;
    images.push(img);
  });
  if (!images.length) return;

  function replay(img) {
    // The player shows the still version for reduced motion or printing: leave it.
    var cur = img.getAttribute("src");
    if (cur === img.getAttribute("data-still")) return;
    var url = toBlobUrl(img.__animSrc);
    if (!url) return;
    var old = img.__blobUrl;
    img.__blobUrl = url;
    img.src = url; // a new URL makes the browser start the animation from zero
    if (old) setTimeout(function () { URL.revokeObjectURL(old); }, 2000);
  }

  var lastRun = new WeakMap();
  function replaySlide(slide) {
    var now = Date.now();
    if (now - (lastRun.get(slide) || 0) < 400) return; // avoid double triggers
    lastRun.set(slide, now);
    slide.querySelectorAll("img[data-still]").forEach(function (img) {
      if (img.__animSrc) replay(img);
    });
  }

  var slides = Array.prototype.slice.call(document.querySelectorAll(".deck-slide"));
  var withAnim = slides.filter(function (s) {
    return images.some(function (img) { return s.contains(img); });
  });

  // Presentation mode: the player removes data-off from the slide it shows.
  var mo = new MutationObserver(function (records) {
    records.forEach(function (r) {
      var s = r.target;
      if (r.oldValue !== null && !s.hasAttribute("data-off")) replaySlide(s);
    });
  });
  withAnim.forEach(function (s) {
    mo.observe(s, { attributes: true, attributeFilter: ["data-off"], attributeOldValue: true });
  });

  // Scrolling mode (phones, narrow windows): replay when a slide scrolls into view.
  if ("IntersectionObserver" in window) {
    var visible = new WeakMap();
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        var was = visible.get(e.target);
        visible.set(e.target, e.isIntersecting);
        if (e.isIntersecting && was === false && !e.target.hasAttribute("data-off")) replaySlide(e.target);
      });
    }, { threshold: 0.5 });
    withAnim.forEach(function (s) { io.observe(s); });
  }

  // Double-click a drawing to watch it again.
  images.forEach(function (img) {
    img.addEventListener("dblclick", function (e) { e.preventDefault(); replay(img); });
  });
})();
