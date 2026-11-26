"""Py demo-app: hermetic tests (pytest + httpx, no network, no live Flagsmith).

Toggles BOTH branches of every ref-flag across all 3 CONTRACT.md patterns
(if/else, ternary, early-return). The unused flag has zero refs and
zero tests, per CONTRACT.md.
Run from the repo root:
    .venv/Scripts/python.exe -m pytest demo-app/pyapp/tests
"""
import asyncio

import httpx
import pytest

from pyapp.flags import flags, make_stub_provider, set_provider, get_provider
from pyapp.main import create_app

CONTRACT_DEFAULTS = {
    # code_name -> enabled (dev defaults; each test states its env via overrides)
    "newCheckoutFlow": True,  # rolled_out
    "darkMode": True,  # rolled_out
    "legacyDiscountBanner": False,  # dead
    "fastShipping": True,  # active (dev on / prod off)
    "loyaltyPoints": False,  # active (dev off / prod on)
}


def stub_with(**overrides):
    return {**CONTRACT_DEFAULTS, **overrides}


@pytest.fixture(autouse=True)
def reset_provider():
    set_provider(make_stub_provider({}))
    yield


def get_json(path, **flag_overrides):
    """Point the stub provider at the given flags, GET a route, return the body."""
    set_provider(make_stub_provider(stub_with(**flag_overrides)))

    async def go():
        c = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
        )
        try:
            r = await c.get(path)
            assert r.status_code == 200, f"GET {path} -> {r.status_code}"
            return r.json()
        finally:
            await c.aclose()

    return asyncio.run(go())


# --- generic accessor ---
def test_flags_get_delegates_to_provider_and_defaults_false():
    set_provider(make_stub_provider({"darkMode": True, "legacyDiscountBanner": True}))
    assert flags.get("darkMode") is True
    assert flags.get("legacyDiscountBanner") is True
    assert flags.get("someUnknownFlag") is False
    assert get_provider() is not None


def test_provider_seam_is_pluggable():
    set_provider(make_stub_provider(stub_with()))
    assert flags.get("fastShipping") is True
    set_provider(make_stub_provider(stub_with(fastShipping=False)))
    assert flags.get("fastShipping") is False


# ============================ newCheckoutFlow ============================
def test_checkout_ifelse_both_branches():
    assert get_json("/checkout", newCheckoutFlow=True) == {"flow": "new"}
    assert get_json("/checkout", newCheckoutFlow=False) == {"flow": "legacy"}


@pytest.mark.parametrize(
    "newflow,loyalty,expected",
    [
        (True, True, 65),   # 100-25 promo - 10 loyalty
        (True, False, 75),  # 100-25 promo only
        (False, True, 80),  # 100*0.9 legacy - 10 loyalty
        (False, False, 90), # 100*0.9 legacy only
    ],
)
def test_price_ternary_newflow_loyalty(newflow, loyalty, expected):
    body = get_json("/price/100", newCheckoutFlow=newflow, loyaltyPoints=loyalty)
    assert body["price"] == expected


def test_checkout_express_early_return_both_branches():
    assert get_json("/checkout/express", newCheckoutFlow=True) == {"express": True}
    assert get_json("/checkout/express", newCheckoutFlow=False) == {"express": None}


# ================================ darkMode ===============================
def test_theme_ifelse_both_branches():
    assert get_json("/theme", darkMode=True) == {"theme": "dark"}
    assert get_json("/theme", darkMode=False) == {"theme": "light"}


def test_theme_name_ternary_both_branches():
    assert get_json("/theme/name", darkMode=True) == {"name": "dark-theme"}
    assert get_json("/theme/name", darkMode=False) == {"name": "light-theme"}


def test_theme_dark_early_return_both_branches():
    assert get_json("/theme/dark", darkMode=True) == {"palette": "#0d1117"}
    assert get_json("/theme/dark", darkMode=False) == {"palette": None}


# =========================== legacyDiscountBanner ========================
def test_discount_banner_ifelse_both_branches():
    assert get_json("/discount-banner", legacyDiscountBanner=True) == {
        "banner": "SALE: 20% off everything"
    }
    assert get_json("/discount-banner", legacyDiscountBanner=False) == {"banner": None}


def test_discount_banner_size_ternary_both_branches():
    assert get_json("/discount-banner/size", legacyDiscountBanner=True) == {"size": "large"}
    assert get_json("/discount-banner/size", legacyDiscountBanner=False) == {"size": "none"}


def test_discount_banner_copy_early_return_both_branches():
    assert get_json("/discount-banner/copy", legacyDiscountBanner=True) == {
        "copy": "Everything must go!"
    }
    assert get_json("/discount-banner/copy", legacyDiscountBanner=False) == {"copy": None}


# ================================ fastShipping ===========================
def test_shipping_ifelse_both_branches():
    assert get_json("/shipping", fastShipping=True) == {"time": "2-day", "fee": 0}
    assert get_json("/shipping", fastShipping=False) == {"time": "5-day", "fee": 5}


def test_shipping_fee_ternary_both_branches():
    assert get_json("/shipping/fee", fastShipping=True) == {"fee": 0}
    assert get_json("/shipping/fee", fastShipping=False) == {"fee": 5}


def test_shipping_sla_early_return_both_branches():
    assert get_json("/shipping/sla", fastShipping=True) == {"sla": "guaranteed"}
    assert get_json("/shipping/sla", fastShipping=False) == {"sla": None}


# ================================ loyaltyPoints ==========================
def test_loyalty_ifelse_and_guard():
    assert get_json("/loyalty?amount=100", loyaltyPoints=True) == {"points": 100, "bonus": 10}
    assert get_json("/loyalty?amount=40", loyaltyPoints=True) == {"points": 40, "bonus": 0}
    assert get_json("/loyalty?amount=100", loyaltyPoints=False) == {
        "points": None,
        "bonus": None,
    }


def test_loyalty_bonus_early_return_both_branches():
    assert get_json("/loyalty/bonus?amount=100", loyaltyPoints=True) == {"bonus": 10}
    assert get_json("/loyalty/bonus?amount=40", loyaltyPoints=True) == {"bonus": 0}
    assert get_json("/loyalty/bonus?amount=100", loyaltyPoints=False) == {"bonus": None}
