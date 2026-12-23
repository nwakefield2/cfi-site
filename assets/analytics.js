/* Visitor counting with Google Analytics. build.py adds this to every published page.
   It only runs on the live site, so previews and the PDF builder are never counted. */
(function () {
  if (location.hostname !== "cfi.2timothy2.org") return;
  var id = "G-HW3BRSEQGH";
  window.dataLayer = window.dataLayer || [];
  window.gtag = function () { window.dataLayer.push(arguments); };
  gtag("js", new Date());
  gtag("config", id);
  var s = document.createElement("script");
  s.async = true;
  s.src = "https://www.googletagmanager.com/gtag/js?id=" + id;
  document.head.appendChild(s);

  // Taps on the phone number, Text and Email links: event "contact_click", contact_method = call, text or email
  var methods = { "tel:": "call", "sms:": "text", "mailto:": "email" };
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href]");
    if (a && methods[a.protocol]) gtag("event", "contact_click", { contact_method: methods[a.protocol] });
  });
})();
