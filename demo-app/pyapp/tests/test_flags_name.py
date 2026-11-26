"""Py demo-app: hermetic tests for the provider's code-name -> seeded-name
bridge and its API-root normalization (no network, no live Flagsmith).

The demo source names flags by the camelCase CODE name
(flags.get("newCheckoutFlow")) but Flagsmith stores each feature under its
snake_case SEEDED name (new_checkout_flow) and the py SDK matches EXACTLY on
the seeded name, so make_flagsmith_provider must bridge the two. The stub
provider (used by the shop tests) is keyed on the raw code name and is NOT
bridged. The py SDK's api_url must point at the /api/v1/ root (its default is
https://edge.api.flagsmith.com/api/v1/), not the bare host root.
Run from the repo root:
    .venv/Scripts/python.exe -m pytest demo-app/pyapp/tests
"""
from pyapp.flags import (
    make_stub_provider,
    to_feature_name,
    api_root,
)


def test_to_feature_name_camel_to_snake():
    # Synthetic names: none of these is a seeded flag, so this test adds ZERO
    # code refs to any of the 6 seeded flags — the unused flag stays UNUSED.
    assert to_feature_name("someCamelFlag") == "some_camel_flag"
    assert to_feature_name("anotherFlag") == "another_flag"
    assert to_feature_name("myFeature") == "my_feature"
    assert to_feature_name("httpFlag") == "http_flag"  # acronym run


def test_to_feature_name_is_stable_on_snake_or_plain():
    assert to_feature_name("already_snake") == "already_snake"
    assert to_feature_name("plainword") == "plainword"


def test_api_root_appends_v1_when_missing():
    # run.py hands the bare host root; the py SDK needs the /api/v1/ root.
    assert api_root("http://flagsmith:8000") == "http://flagsmith:8000/api/v1/"
    assert api_root("http://flagsmith:8000/") == "http://flagsmith:8000/api/v1/"
    assert api_root("http://localhost:8080") == "http://localhost:8080/api/v1/"


def test_api_root_does_not_double_append():
    assert (
        api_root("http://flagsmith:8000/api/v1/")
        == "http://flagsmith:8000/api/v1/"
    )
    assert api_root("http://flagsmith:8000/api/v1") == "http://flagsmith:8000/api/v1/"


def test_stub_provider_resolves_raw_code_name_not_seeded_name():
    p = make_stub_provider({"darkMode": True, "loyaltyPoints": False})
    # Stub is used by the hermetic shop tests with code-name keys, so it must
    # resolve on the code name exactly, not the translated seeded name.
    assert p.enabled("darkMode") is True
    assert p.enabled("loyaltyPoints") is False
    assert p.enabled("someUnknownFlag") is False
    # ...and the seeded-name form is NOT what the stub is keyed by.
    assert p.enabled("dark_mode") is False
