// Shop routes for the demo-app. Each of the 5 ref-flags exercises all 3
// CONTRACT.md patterns (if/else, ternary, early-return); every
// flag-guarded region references ONLY its own flag so the reaper's
// branch-collapser can reap flags independently (no churn).
// The unused flag is intentionally absent from all files here.
import { Router, Request, Response } from "express";
import { flags } from "./flags";

export function buildShopApp(): Router {
  const r = Router();

  // ===== newCheckoutFlow =====
  // 1) if/else
  r.get("/checkout", (_req: Request, res: Response) => {
    if (flags["newCheckoutFlow"]) {
      res.json({ flow: "new" });
    } else {
      res.json({ flow: "legacy" });
    }
  });
  // 2) ternary (shared with loyaltyPoints)
  r.get("/price/:amount", (req: Request, res: Response) => {
    const amount = Number(req.params.amount) || 0;
    const newFlow = flags["newCheckoutFlow"];
    const base = newFlow ? amount - 25 : amount * 0.9;
    const loyalty = flags["loyaltyPoints"] ? amount * 0.1 : 0;
    res.json({ amount, price: base - loyalty });
  });
  // 3) early-return
  r.get("/checkout/express", (_req: Request, res: Response) => {
    if (!flags["newCheckoutFlow"]) {
      res.json({ express: null }); // skip the rest when off
      return;
    }
    res.json({ express: true });
  });

  // ===== darkMode =====
  // 1) if/else
  r.get("/theme", (_req: Request, res: Response) => {
    if (flags["darkMode"]) {
      res.json({ theme: "dark" });
    } else {
      res.json({ theme: "light" });
    }
  });
  // 2) ternary
  r.get("/theme/name", (_req: Request, res: Response) => {
    const name = flags["darkMode"] ? "dark-theme" : "light-theme";
    res.json({ name });
  });
  // 3) early-return
  r.get("/theme/dark", (_req: Request, res: Response) => {
    if (!flags["darkMode"]) {
      res.json({ palette: null }); // skip the rest when off
      return;
    }
    res.json({ palette: "#0d1117" });
  });

  // ===== legacyDiscountBanner =====
  // 1) if/else
  r.get("/discount-banner", (_req: Request, res: Response) => {
    if (flags["legacyDiscountBanner"]) {
      res.json({ banner: "SALE: 20% off everything" });
    } else {
      res.json({ banner: null });
    }
  });
  // 2) ternary
  r.get("/discount-banner/size", (_req: Request, res: Response) => {
    const size = flags["legacyDiscountBanner"] ? "large" : "none";
    res.json({ size });
  });
  // 3) early-return
  r.get("/discount-banner/copy", (_req: Request, res: Response) => {
    if (!flags["legacyDiscountBanner"]) {
      res.json({ copy: null }); // skip the rest when off
      return;
    }
    res.json({ copy: "Everything must go!" });
  });

  // ===== fastShipping =====
  // 1) if/else
  r.get("/shipping", (_req: Request, res: Response) => {
    if (flags["fastShipping"]) {
      res.json({ time: "2-day", fee: 0 });
    } else {
      res.json({ time: "5-day", fee: 5 });
    }
  });
  // 2) ternary
  r.get("/shipping/fee", (_req: Request, res: Response) => {
    const fee = flags["fastShipping"] ? 0 : 5;
    res.json({ fee });
  });
  // 3) early-return
  r.get("/shipping/sla", (_req: Request, res: Response) => {
    if (!flags["fastShipping"]) {
      res.json({ sla: null }); // skip the rest when off
      return;
    }
    res.json({ sla: "guaranteed" });
  });

  // ===== loyaltyPoints =====
  // 1) if/else + 3) early-return (one route)
  r.get("/loyalty", (req: Request, res: Response) => {
    const amount = Number(req.query.amount) || 0;
    if (!flags["loyaltyPoints"]) {
      res.json({ points: null, bonus: null }); // skip the rest when off
      return;
    }
    if (amount >= 100) {
      res.json({ points: amount, bonus: Math.round(amount * 0.1) });
    } else {
      res.json({ points: amount, bonus: 0 });
    }
  });
  // 2) ternary — covered by /price/:amount above
  // 3) early-return
  r.get("/loyalty/bonus", (req: Request, res: Response) => {
    const amount = Number(req.query.amount) || 0;
    if (!flags["loyaltyPoints"]) {
      res.json({ bonus: null }); // skip the rest when off
      return;
    }
    res.json({ bonus: amount >= 100 ? Math.round(amount * 0.1) : 0 });
  });

  return r;
}
