// TS demo-app: hermetic tests (node --test, no network, no live Flagsmith).
// Runs against compiled output: `npx tsc -p tsconfig.json` then `node --test tests/`.
// Toggles BOTH branches of every ref-flag across all 3 CONTRACT.md patterns.
// The unused flag has zero refs and zero tests, per CONTRACT.md.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const express = require("express");

const { makeStubProvider, setProvider, getProvider, flags } = require("../dist/flags");
const { buildShopApp } = require("../dist/routes");

// All five ref-flags in a fixed known state; tests override the one under test.
// (dev defaults; active flags differ per env — tests state their env by override.)
const BASE = {
  newCheckoutFlow: true, // rolled_out
  darkMode: true, // rolled_out
  legacyDiscountBanner: false, // dead
  fastShipping: true, // active (dev on / prod off)
  loyaltyPoints: false, // active (dev off / prod on)
};

// Point the global provider at a full flag map, build a fresh Express app.
function appWith(overrides) {
  setProvider(makeStubProvider({ ...BASE, ...overrides }));
  const app = express();
  app.use(buildShopApp());
  return app;
}

function fetchJson(app, path) {
  return new Promise((resolve, reject) => {
    const server = app.listen(0, "127.0.0.1", () => {
      const port = server.address().port;
      fetch(`http://127.0.0.1:${port}${path}`)
        .then((res) => res.json())
        .then((body) => {
          server.close();
          resolve(body);
        })
        .catch((err) => {
          server.close();
          reject(err);
        });
    });
  });
}

// --- generic accessor: index signature, missing flags -> false ---
test("flags[name] delegates to the injected provider", () => {
  setProvider(makeStubProvider({ darkMode: true, legacyDiscountBanner: true }));
  assert.equal(flags["darkMode"], true);
  assert.equal(flags["legacyDiscountBanner"], true);
  assert.equal(flags["someUnknownFlag"], false); // unknown -> false, never throws
  setProvider(makeStubProvider({}));
});

test("getProvider/setProvider seam is pluggable", () => {
  const p = makeStubProvider({ fastShipping: true });
  setProvider(p);
  assert.equal(getProvider(), p);
  assert.equal(flags["fastShipping"], true);
  setProvider(makeStubProvider({ fastShipping: false }));
  assert.equal(flags["fastShipping"], false);
});

// ============================ newCheckoutFlow ============================
test("/checkout if/else: ON new, OFF legacy", async () => {
  assert.deepEqual(await fetchJson(appWith({ newCheckoutFlow: true }), "/checkout"), { flow: "new" });
  assert.deepEqual(await fetchJson(appWith({ newCheckoutFlow: false }), "/checkout"), { flow: "legacy" });
});

test("/price ternary: ON applies promo, OFF applies legacy 10% (loyalty off)", async () => {
  // loyalty off so only newCheckoutFlow drives the value
  assert.equal((await fetchJson(appWith({ newCheckoutFlow: true, loyaltyPoints: false }), "/price/100")).price, 75); // 100-25
  assert.equal((await fetchJson(appWith({ newCheckoutFlow: false, loyaltyPoints: false }), "/price/100")).price, 90); // 100*0.9
});

test("/checkout/express early-return: ON true, OFF null", async () => {
  assert.deepEqual(await fetchJson(appWith({ newCheckoutFlow: true }), "/checkout/express"), { express: true });
  assert.deepEqual(await fetchJson(appWith({ newCheckoutFlow: false }), "/checkout/express"), { express: null });
});

// ================================ darkMode ===============================
test("/theme if/else: ON dark, OFF light", async () => {
  assert.deepEqual(await fetchJson(appWith({ darkMode: true }), "/theme"), { theme: "dark" });
  assert.deepEqual(await fetchJson(appWith({ darkMode: false }), "/theme"), { theme: "light" });
});

test("/theme/name ternary: ON dark-theme, OFF light-theme", async () => {
  assert.deepEqual(await fetchJson(appWith({ darkMode: true }), "/theme/name"), { name: "dark-theme" });
  assert.deepEqual(await fetchJson(appWith({ darkMode: false }), "/theme/name"), { name: "light-theme" });
});

test("/theme/dark early-return: ON palette, OFF null", async () => {
  assert.deepEqual(await fetchJson(appWith({ darkMode: true }), "/theme/dark"), { palette: "#0d1117" });
  assert.deepEqual(await fetchJson(appWith({ darkMode: false }), "/theme/dark"), { palette: null });
});

// =========================== legacyDiscountBanner ========================
test("/discount-banner if/else: ON banner text, OFF null", async () => {
  assert.deepEqual(await fetchJson(appWith({ legacyDiscountBanner: true }), "/discount-banner"), { banner: "Spring Sale — 20% off" });
  assert.deepEqual(await fetchJson(appWith({ legacyDiscountBanner: false }), "/discount-banner"), { banner: null });
});

test("/discount-banner/size ternary: ON large, OFF none", async () => {
  assert.deepEqual(await fetchJson(appWith({ legacyDiscountBanner: true }), "/discount-banner/size"), { size: "large" });
  assert.deepEqual(await fetchJson(appWith({ legacyDiscountBanner: false }), "/discount-banner/size"), { size: "none" });
});

test("/discount-banner/copy early-return: ON copy, OFF null", async () => {
  assert.deepEqual(await fetchJson(appWith({ legacyDiscountBanner: true }), "/discount-banner/copy"), { copy: "Free shipping on orders over $50" });
  assert.deepEqual(await fetchJson(appWith({ legacyDiscountBanner: false }), "/discount-banner/copy"), { copy: null });
});

// ================================ fastShipping ===========================
test("/shipping if/else: ON 2-day free, OFF 5-day fee5", async () => {
  assert.deepEqual(await fetchJson(appWith({ fastShipping: true }), "/shipping"), { time: "2-day", fee: 0 });
  assert.deepEqual(await fetchJson(appWith({ fastShipping: false }), "/shipping"), { time: "5-day", fee: 5 });
});

test("/shipping/fee ternary: ON 0, OFF 5", async () => {
  assert.deepEqual(await fetchJson(appWith({ fastShipping: true }), "/shipping/fee"), { fee: 0 });
  assert.deepEqual(await fetchJson(appWith({ fastShipping: false }), "/shipping/fee"), { fee: 5 });
});

test("/shipping/sla early-return: ON guaranteed, OFF null", async () => {
  assert.deepEqual(await fetchJson(appWith({ fastShipping: true }), "/shipping/sla"), { sla: "guaranteed" });
  assert.deepEqual(await fetchJson(appWith({ fastShipping: false }), "/shipping/sla"), { sla: null });
});

// ================================ loyaltyPoints ==========================
test("/loyalty if/else+guard: ON points+bonus, OFF nulls", async () => {
  let b = await fetchJson(appWith({ loyaltyPoints: true }), "/loyalty?amount=100");
  assert.deepEqual(b, { points: 100, bonus: 10 });
  b = await fetchJson(appWith({ loyaltyPoints: true }), "/loyalty?amount=40");
  assert.deepEqual(b, { points: 40, bonus: 0 });
  b = await fetchJson(appWith({ loyaltyPoints: false }), "/loyalty?amount=100");
  assert.deepEqual(b, { points: null, bonus: null });
});

test("/price ternary: loyalty ON subtracts 10%, OFF does not (new-flow base)", async () => {
  // newCheckoutFlow pinned at its rolled-out value so this test is owned by
  // loyaltyPoints only (the shared /price route is decoupled per flag).
  assert.equal((await fetchJson(appWith({ newCheckoutFlow: true, loyaltyPoints: true }), "/price/100")).price, 65); // 75 - 10
  assert.equal((await fetchJson(appWith({ newCheckoutFlow: true, loyaltyPoints: false }), "/price/100")).price, 75); // 75
});

test("/loyalty/bonus early-return: ON bonus, OFF null", async () => {
  assert.deepEqual(await fetchJson(appWith({ loyaltyPoints: true }), "/loyalty/bonus?amount=100"), { bonus: 10 });
  assert.deepEqual(await fetchJson(appWith({ loyaltyPoints: false }), "/loyalty/bonus?amount=100"), { bonus: null });
});
