/* ESKOR bootstrap — resolves where the SPA's code and API live.
 *
 * Default: same-origin. The FastAPI backend serves public/ itself, so /assets
 * and /api are on the page's own origin and nothing needs rewriting. This is
 * what `./run.sh` and the container image use.
 *
 * Set BACKEND to an absolute URL when this folder is hosted separately from
 * the API (e.g. public/ deployed to Vercel/Netlify/CloudFront while the
 * backend runs on Railway/Render/Fly). Use the deployed https host — never
 * localhost. public/vercel.json already proxies /api and /assets, so this is
 * the fallback for hosts without a rewrite proxy.
 *
 * Kept as an external file (not an inline <script>) because the backend's CSP
 * is `script-src 'self'`, which would block inline bootstrapping.
 */
(function () {
  "use strict";

  var BACKEND = "";   // "" = same origin; otherwise e.g. "https://eskor-backend.fly.dev"
  var B = (window.ESKOR_BACKEND || BACKEND || "").replace(/\/+$/, "");

  /* Route every relative API call at the backend origin when hosted apart. */
  if (B && typeof window.fetch === "function") {
    var origFetch = window.fetch;
    window.fetch = function (input, init) {
      try {
        if (typeof input === "string" && input.charAt(0) === "/") input = B + input;
        else if (input && typeof input === "object" && typeof input.url === "string" && input.url.charAt(0) === "/") {
          input = new Request(B + input.url, input);
        }
      } catch (e) { /* fall through to the original behaviour */ }
      return origFetch.call(this, input, init);
    };
  }

  /* The stylesheet is already parsed (it sits in <head>) — repoint it. */
  if (B) {
    var links = document.querySelectorAll('link[rel="stylesheet"][href^="/assets/"]');
    for (var i = 0; i < links.length; i++) links[i].href = B + links[i].getAttribute("href");
  }

  /* Load the app in dependency order, from the right origin. */
  function load(src, next) {
    var s = document.createElement("script");
    s.src = B && src.charAt(0) === "/" ? B + src : src;
    s.onload = function () { if (next) next(); };
    s.onerror = function () {
      var root = document.getElementById("app") || document.body;
      if (root) root.innerHTML = '<div style="padding:2rem;font:14px system-ui;color:#b91c1c">' +
        'ESKOR could not load <code>' + s.src + '</code>. Check that the backend is running and ' +
        'that <code>assets/config.js</code> points at it.</div>';
    };
    document.head.appendChild(s);
  }
  load("/assets/i18n.js", function () { load("/assets/app.js"); });
})();
