// TS demo-app: hermetic tests for the provider's code-name -> seeded-name
// bridge (node --test, no network, no live Flagsmith).
//
// The demo source references flags by the camelCase CODE name
// (flags["newCheckoutFlow"]) but Flagsmith stores each feature under its
// snake_case SEEDED name (new_checkout_flow) and the JS SDK matches EXACTLY on
// the seeded name. makeFlagsmithProvider must translate code name -> seeded
// name so the live shop reflects Flagsmith. The stub provider (used by the
// shop tests) is keyed by the raw code name and must NOT be bridged.
// Runs against compiled output: `npx tsc` then `node --test tests/`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");

const { makeStubProvider, toFeatureName } = require("../dist/flags");

// toFeatureName is a pure, generic camelCase -> snake_case transform. Every
// name below is SYNTHETIC (none is a seeded flag), so this test adds ZERO
// code refs to any of the 6 seeded flags — the unused flag must stay UNUSED.
test("toFeatureName: camelCase code name -> snake_case seeded name", () => {
  assert.equal(toFeatureName("someCamelFlag"), "some_camel_flag");
  assert.equal(toFeatureName("anotherFlag"), "another_flag");
  assert.equal(toFeatureName("myFeature"), "my_feature");
  assert.equal(toFeatureName("httpFlag"), "http_flag"); // acronym run
});

test("toFeatureName: already-snake / plain input is a stable no-op", () => {
  assert.equal(toFeatureName("already_snake"), "already_snake");
  assert.equal(toFeatureName("plainword"), "plainword");
});

// The stub provider must key on the RAW code name (the hermetic shop tests
// inject code-name keys). The bridge applies ONLY inside makeFlagsmithProvider,
// so the stub is untouched by toFeatureName. Synthetic keys throughout.
test("stub provider resolves on the raw code name, not the seeded name", () => {
  const p = makeStubProvider({ someFlag: true, anotherFlag: false });
  assert.equal(p.enabled("someFlag"), true);
  assert.equal(p.enabled("anotherFlag"), false);
  assert.equal(p.enabled("plainword"), false);
  // ...and the snake_case form is NOT what the stub is keyed by:
  assert.equal(p.enabled("some_flag"), false);
});
