/* Beacon tracker: no cookies, no storage, no dependencies.
   <script defer src="https://beacon.example/beacon.js" data-key="bcn_w_..."></script>
   Custom events: window.beacon("signup") */
(function () {
  "use strict";
  var script = document.currentScript;
  var key = script && script.getAttribute("data-key");
  if (!key) return;
  var endpoint = (script.getAttribute("data-api") || new URL(script.src).origin) + "/v1/events";
  var lastUrl = null;

  function uuid() {
    if (crypto.randomUUID) return crypto.randomUUID();
    var b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 15) | 64;
    b[8] = (b[8] & 63) | 128;
    var h = Array.prototype.map.call(b, function (x) { return (x + 256).toString(16).slice(1); }).join("");
    return h.slice(0, 8) + "-" + h.slice(8, 12) + "-" + h.slice(12, 16) + "-" + h.slice(16, 20) + "-" + h.slice(20);
  }

  function send(name, referrer) {
    // text/plain is a CORS "simple" content type: no preflight request.
    // event_id makes a retry (fetch, then sendBeacon) safe: the server deduplicates.
    var body = JSON.stringify({
      key: key,
      events: [{ event_id: uuid(), ts: new Date().toISOString(), name: name, url: location.href, referrer: referrer || null }]
    });
    function fallback() { if (navigator.sendBeacon) navigator.sendBeacon(endpoint, body); }
    try {
      fetch(endpoint, { method: "POST", body: body, keepalive: true }).catch(fallback);
    } catch (e) {
      fallback();
    }
  }

  function pageview() {
    if (location.href === lastUrl) return;
    // Single-page-app navigations are referred by the previous page, not the original referrer.
    var referrer = lastUrl || document.referrer;
    lastUrl = location.href;
    send("pageview", referrer);
  }

  var pushState = history.pushState;
  history.pushState = function () {
    pushState.apply(this, arguments);
    pageview();
  };
  window.addEventListener("popstate", pageview);
  window.beacon = function (name) { send(name, document.referrer); };
  pageview();
})();
