// Entry point: wire the production Flagsmith provider and start the shop.
// Tests never run this file — they inject the stub provider instead.
import express from "express";
import { setProvider, makeFlagsmithProvider } from "./flags";
import { buildShopApp } from "./routes";

export function createApp() {
  const app = express();
  app.use(express.json());
  app.use(buildShopApp());
  return app;
}

function main() {
  const host = process.env.FLAGSMITH_HOST || "http://localhost:8080";
  // Environment key selected by NODE_ENV (reads .env values the orchestrator
  // provides; we only print key lengths, never the keys themselves).
  const envKey = process.env.NODE_ENV === "dev" ? process.env.DEV_API_KEY : process.env.PROD_API_KEY;
  const api = `${host}/api/v1/`;
  if (envKey) {
    console.log(`[flagsmith] node-env=${process.env.NODE_ENV} key-len=${envKey.length} host=${api}`);
    setProvider(makeFlagsmithProvider(api, envKey));
  } else {
    console.log("[flagsmith] no env key provided; running with the stub provider (all flags off)");
  }
  const app = createApp();
  const port = Number(process.env.PORT) || 3000;
  app.listen(port, () => console.log(`demo shop listening on :${port}`));
}

main();
