// Entry point: wire the production Flagsmith provider and start the shop.
// Tests never run this file — they inject the stub provider instead.
import express from "express";
import {
  setProvider,
  makeFlagsmithProvider,
  makeStubProvider,
  FlagProvider,
} from "./flags";
import { buildShopApp } from "./routes";

export function createApp() {
  const app = express();
  app.use(express.json());
  app.use(buildShopApp());
  return app;
}

async function main() {
  const host = process.env.FLAGSMITH_HOST || "http://localhost:8080";
  // Environment key selected by NODE_ENV (reads .env values the orchestrator
  // provides; we only print key lengths, never the keys themselves).
  const envKey = process.env.NODE_ENV === "dev" ? process.env.DEV_API_KEY : process.env.PROD_API_KEY;
  const api = `${host}/api/v1/`;
  let provider: FlagProvider;
  if (envKey) {
    console.log(`[flagsmith] node-env=${process.env.NODE_ENV} key-len=${envKey.length} host=${api}`);
    provider = makeFlagsmithProvider(api, envKey);
    setProvider(provider);
  } else {
    console.log("[flagsmith] no env key provided; running with the stub provider (all flags off)");
    provider = makeStubProvider({});
    setProvider(provider);
  }
  // The Flagsmith provider fetches its flags asynchronously in init();
  // hasFeature() returns the fallback (false) until that settles. Await it
  // before the first request so responses reflect the LIVE values, not the
  // fallback. Guard with a timeout: a failed/slow fetch must not hang startup
  // or crash — serve with the (currently off) provider and let background
  // refresh catch up.
  const ready = (provider as { ready?: Promise<void> }).ready;
  if (ready) {
    try {
      await Promise.race([
        ready,
        new Promise((resolve) => setTimeout(resolve, 8000)),
      ]);
    } catch {
      /* init failed; serve with the live (refreshing) provider */
    }
  }
  const app = createApp();
  const port = Number(process.env.PORT) || 3000;
  app.listen(port, () => console.log(`demo shop listening on :${port}`));
}

main();
