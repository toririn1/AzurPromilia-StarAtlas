/* Local dashboard fetch: prevent cross-origin simple-form mutation requests. */
(() => {
  "use strict";
  window.StarAtlasLocalFetch = function(url, options = {}) {
    const target = new URL(url, window.location.href);
    if (target.origin !== window.location.origin) {
      throw new TypeError("StarAtlas API must remain same-origin");
    }
    const method = (options.method || "GET").toUpperCase();
    const headers = new Headers(options.headers || {});
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      headers.set("X-StarAtlas-Local", "1");
    }
    return window.fetch(url, {...options, headers});
  };
})();
