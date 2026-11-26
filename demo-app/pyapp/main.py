"""FastAPI demo shop. Each of the 5 ref-flags exercises all 3 CONTRACT.md
patterns (if/else, ternary, early-return); every flag-guarded region
references ONLY its own flag so the reaper's branch-collapser can reap
flags independently (no churn). The unused flag is intentionally
absent from all files here.
"""
from typing import Annotated

from fastapi import FastAPI, Query

from pyapp.flags import flags


def create_app() -> FastAPI:
    app = FastAPI(title="demo-shop (py)")

    # ===== newCheckoutFlow =====
    # 1) if/else
    @app.get("/checkout")
    def checkout() -> dict:
        if flags.get("newCheckoutFlow"):
            return {"flow": "new"}
        else:
            return {"flow": "legacy"}

    # 2) ternary (shared with loyaltyPoints)
    @app.get("/price/{amount}")
    def price(amount: int) -> dict:
        new_flow = flags.get("newCheckoutFlow")
        base = amount - 25 if new_flow else amount * 0.9
        loyalty = amount * 0.1 if flags.get("loyaltyPoints") else 0
        return {"amount": amount, "price": base - loyalty}

    # 3) early-return
    @app.get("/checkout/express")
    def checkout_express() -> dict:
        if not flags.get("newCheckoutFlow"):
            return {"express": None}  # skip the rest when off
        return {"express": True}

    # ===== darkMode =====
    # 1) if/else
    @app.get("/theme")
    def theme() -> dict:
        if flags.get("darkMode"):
            return {"theme": "dark"}
        else:
            return {"theme": "light"}

    # 2) ternary
    @app.get("/theme/name")
    def theme_name() -> dict:
        name = "dark-theme" if flags.get("darkMode") else "light-theme"
        return {"name": name}

    # 3) early-return
    @app.get("/theme/dark")
    def theme_dark() -> dict:
        if not flags.get("darkMode"):
            return {"palette": None}  # skip the rest when off
        return {"palette": "#0d1117"}

    # ===== legacyDiscountBanner =====
    # 1) if/else
    @app.get("/discount-banner")
    def discount_banner() -> dict:
        if flags.get("legacyDiscountBanner"):
            return {"banner": "SALE: 20% off everything"}
        else:
            return {"banner": None}

    # 2) ternary
    @app.get("/discount-banner/size")
    def discount_banner_size() -> dict:
        size = "large" if flags.get("legacyDiscountBanner") else "none"
        return {"size": size}

    # 3) early-return
    @app.get("/discount-banner/copy")
    def discount_banner_copy() -> dict:
        if not flags.get("legacyDiscountBanner"):
            return {"copy": None}  # skip the rest when off
        return {"copy": "Everything must go!"}

    # ===== fastShipping =====
    # 1) if/else
    @app.get("/shipping")
    def shipping() -> dict:
        if flags.get("fastShipping"):
            return {"time": "2-day", "fee": 0}
        else:
            return {"time": "5-day", "fee": 5}

    # 2) ternary
    @app.get("/shipping/fee")
    def shipping_fee() -> dict:
        fee = 0 if flags.get("fastShipping") else 5
        return {"fee": fee}

    # 3) early-return
    @app.get("/shipping/sla")
    def shipping_sla() -> dict:
        if not flags.get("fastShipping"):
            return {"sla": None}  # skip the rest when off
        return {"sla": "guaranteed"}

    # ===== loyaltyPoints =====
    # 1) if/else + 3) early-return (one route)
    @app.get("/loyalty")
    def loyalty(amount: Annotated[int, Query(ge=0)] = 0) -> dict:
        if not flags.get("loyaltyPoints"):
            return {"points": None, "bonus": None}  # skip the rest when off
        if amount >= 100:
            return {"points": amount, "bonus": round(amount * 0.1)}
        else:
            return {"points": amount, "bonus": 0}

    # 2) ternary — covered by /price/{amount} above
    # 3) early-return
    @app.get("/loyalty/bonus")
    def loyalty_bonus(amount: Annotated[int, Query(ge=0)] = 0) -> dict:
        if not flags.get("loyaltyPoints"):
            return {"bonus": None}  # skip the rest when off
        return {"bonus": round(amount * 0.1) if amount >= 100 else 0}

    return app
