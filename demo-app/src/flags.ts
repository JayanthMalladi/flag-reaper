// Generic flag accessor for the demo-app.
//
// `flags` exposes ONLY a string index signature — it must NOT name individual
// flags, so the unused flag appears nowhere in this file.
// Code refs use the canonical form: flags["<codeName>"].

export interface FlagProvider {
  enabled(name: string): boolean;
}

export function makeStubProvider(values: Record<string, boolean>): FlagProvider {
  // Deterministic stub: tests inject fixed values, no network.
  return { enabled: (name) => values[name] === true };
}

// Production provider wraps the flagsmith npm SDK. Importing the module is
// side-effect-free; the SDK only fetches when init() is called (see app.ts).
import { createFlagsmithInstance } from "flagsmith";

// The demo source names flags by the camelCase CODE name (flags["newCheckoutFlow"])
// but Flagsmith stores each feature under its snake_case SEEDED name
// (new_checkout_flow) and the JS SDK matches EXACTLY on that seeded name. This
// pure, generic transform bridges the two. It names no flag, so the unused
// flag (zero code refs) is unaffected by its presence here.
export function toFeatureName(codeName: string): string {
  return codeName
    .replace(/([a-z0-9])([A-Z])/g, "$1_$2")
    .replace(/([A-Z]+)([A-Z][a-z])/g, "$1_$2")
    .toLowerCase();
}

export function makeFlagsmithProvider(api: string, environmentId?: string): FlagProvider {
  const client = createFlagsmithInstance();
  // preventFetch must be false: we don't supply defaultFlags, so the SDK has to
  // fetch the live flags at init() or it throws "preventFetch is true and no
  // defaulFlags provided". enableAnalytics off (demo); realtime off (the
  // self-hosted build runs with LIVE_UPDATE_DISABLED=true).
  const init = client.init({
    api,
    environmentID: environmentId,
    realtime: false,
    preventFetch: false,
    enableAnalytics: false,
    // Node 18+ ships a global fetch. The SDK's default fetch transport is
    // XMLHttpRequest, which is undefined in Node -> "XMLHttpRequest is not
    // defined". Pass the real fetch so the SDK fetches live flags in-process.
    fetch: (globalThis as { fetch?: typeof fetch }).fetch,
  });
  const provider: FlagProvider & { ready?: Promise<void> } = {
    enabled(name) {
      // Bridge the code name to the seeded (feature) name the SDK keys on.
      return client.hasFeature(toFeatureName(name), { skipAnalytics: true, fallback: false });
    },
  };
  // Expose the init promise so the entrypoint can await it before serving the
  // first request (hasFeature returns the fallback until flags are loaded).
  provider.ready = init as Promise<void>;
  return provider;
}

let provider: FlagProvider = makeStubProvider({});

export function setProvider(p: FlagProvider): void {
  provider = p;
}

export function getProvider(): FlagProvider {
  return provider;
}

export const flags: { [name: string]: boolean } = new Proxy(
  {},
  {
    get(_target, name) {
      if (typeof name !== "string") return undefined;
      return provider.enabled(name);
    },
  }
) as { [name: string]: boolean };
