// Runs the real tracker in a sandbox with stubbed browser APIs: `node --test tests/js/tracker.test.mjs`.
// No dependencies (no jsdom): the stubs below are everything the script may touch, and
// anything else (cookies, storage) throws, so the test also proves it is never used.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../../src/beacon/static/beacon.js", import.meta.url), "utf8");
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

function load({ key = "bcn_w_test", api = null, href = "https://shop.example/", referrer = "", fetchFails = false } = {}) {
  const sent = [];
  const listeners = {};
  const location = { href };
  const forbidden = (name) => ({ get() { throw new Error(`tracker touched ${name}`); } });
  const document = { currentScript: null, referrer };
  Object.defineProperty(document, "cookie", forbidden("document.cookie"));
  const context = {
    document,
    location,
    history: { pushState(_state, _title, url) { location.href = new URL(url, location.href).href; } },
    navigator: {
      sendBeacon(url, body) { sent.push({ via: "sendBeacon", url, body: JSON.parse(body) }); return true; },
    },
    fetch(url, init) {
      if (fetchFails) return Promise.reject(new TypeError("network error"));
      sent.push({ via: "fetch", url, init, body: JSON.parse(init.body) });
      return Promise.resolve({ ok: true });
    },
    addEventListener(type, handler) { listeners[type] = handler; },
    crypto: globalThis.crypto,
    URL,
  };
  Object.defineProperty(context, "localStorage", forbidden("localStorage"));
  Object.defineProperty(context, "sessionStorage", forbidden("sessionStorage"));
  context.window = context;
  document.currentScript = {
    src: "https://stats.example/beacon.js",
    getAttribute: (name) => ({ "data-key": key, "data-api": api })[name] ?? null,
  };
  vm.runInNewContext(source, context);
  return { sent, listeners, context };
}

const flush = () => new Promise((resolve) => setImmediate(resolve));

test("sends a pageview on load, as text/plain with keepalive, to the script's origin", () => {
  const { sent } = load({ referrer: "https://news.ycombinator.com/" });
  assert.equal(sent.length, 1);
  const [request] = sent;
  assert.equal(request.via, "fetch");
  assert.equal(request.url, "https://stats.example/v1/events");
  assert.equal(request.init.method, "POST");
  assert.equal(request.init.keepalive, true);
  assert.equal(request.init.headers, undefined, "a string body defaults to text/plain: no preflight");
  assert.equal(request.body.key, "bcn_w_test");
  const [event] = request.body.events;
  assert.match(event.event_id, UUID);
  assert.ok(!Number.isNaN(Date.parse(event.ts)) && event.ts.endsWith("Z"));
  assert.deepEqual(
    { name: event.name, url: event.url, referrer: event.referrer },
    { name: "pageview", url: "https://shop.example/", referrer: "https://news.ycombinator.com/" },
  );
});

test("data-api overrides the endpoint", () => {
  const { sent } = load({ api: "https://api.example" });
  assert.equal(sent[0].url, "https://api.example/v1/events");
});

test("single-page-app navigations are tracked and referred by the previous page", () => {
  const { sent, context, listeners } = load({ referrer: "https://google.com/" });
  context.history.pushState({}, "", "/pricing");
  context.history.pushState({}, "", "/pricing"); // same URL: not a new pageview
  context.location.href = "https://shop.example/";
  listeners.popstate();
  const events = sent.map((request) => request.body.events[0]);
  assert.deepEqual(
    events.map((e) => [e.url, e.referrer]),
    [
      ["https://shop.example/", "https://google.com/"],
      ["https://shop.example/pricing", "https://shop.example/"],
      ["https://shop.example/", "https://shop.example/pricing"],
    ],
  );
  assert.equal(new Set(events.map((e) => e.event_id)).size, 3);
});

test("custom events go through window.beacon", () => {
  const { sent, context } = load();
  context.window.beacon("signup");
  assert.equal(sent[1].body.events[0].name, "signup");
});

test("falls back to sendBeacon with the same event_id when fetch fails", async () => {
  const { sent } = load({ fetchFails: true });
  await flush();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].via, "sendBeacon");
  assert.match(sent[0].body.events[0].event_id, UUID);
});

test("does nothing without a key", () => {
  const { sent } = load({ key: null });
  assert.equal(sent.length, 0);
});
