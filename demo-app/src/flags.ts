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

export function makeFlagsmithProvider(api: string, environmentId?: string): FlagProvider {
  const client = createFlagsmithInstance();
  client.init({ api, environmentID: environmentId, realtime: false, preventFetch: true });
  return {
    enabled(name) {
      return client.hasFeature(name, { skipAnalytics: true, fallback: false });
    },
  };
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
