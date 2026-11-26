"""Shared fixtures for reaper unit tests.

These keep the client+classify and coderefs test files from each defining their own
mocks. Import these fixtures by name (pytest auto-loads conftest.py in the same tree).
"""
import pytest

# The 6-flag table straight from CONTRACT.md. Rows: (code_name, seeded_name, dev, prod, has_refs, expected_class)
SIX = [
    ("newCheckoutFlow",     "new_checkout_flow",    True,  True,  True,  "ROLLED_OUT"),
    ("darkMode",           "dark_mode",            True,  True,  True,  "ROLLED_OUT"),
    ("legacyDiscountBanner","legacy_discount_banner", False, False, True, "DEAD"),
    ("betaWaitlist",       "beta_waitlist",        True,  False, False, "UNUSED"),
    ("fastShipping",       "fast_shipping",        True,  False, True,  "ACTIVE"),
    ("loyaltyPoints",      "loyalty_points",       False, True,  True,  "ACTIVE"),
]

class FakeClient:
    """Minimal stand-in for reaper.flagsmith_client.FlagsmithClient used by classify tests."""
    def __init__(self, features, states_by_feature):
        self._features = features
        self._states = states_by_feature
    def features(self):
        return self._features
    def feature_states(self, feature_id):
        return self._states.get(feature_id, {})

def make_feature(code_name, seeded_name, fid, has_refs):
    import types
    return types.SimpleNamespace(
        id=fid, code_name=code_name, name=seeded_name, seeded_name=seeded_name,
        default_enabled=False, ref_count=3 if has_refs else 0,
    )

@pytest.fixture
def six_flag_world():
    """Return (features, states_by_feature, expected) for all six flags.

    tests/author monkeypatches whatever client factory THEY import — this fixture
    only supplies the structural data so the two reaper/tests writers stay independent.
    """
    features = [make_feature(c, s, i + 1, refs) for i, (c, s, _, _, refs, _) in enumerate(SIX)]
    states = {i + 1: {"env_dev_i": dev, "env_prod_i": prod}
              for i, (_, _, dev, prod, _, _) in enumerate(SIX)}
    expected = {s: exp for (c, s, dev, prod, refs, exp) in SIX}
    return features, states, expected
