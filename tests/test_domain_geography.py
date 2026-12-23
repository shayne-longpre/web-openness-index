"""Namespace associations are not claims about ownership, audience or location."""

from importlib.metadata import version

import pytest

from web_openness.domain_geography import domain_geography


@pytest.mark.parametrize(
    ("host", "suffix", "code"),
    [
        (" News.BBC.CO.UK. ", "co.uk", "GB"),
        ("example.uk", "uk", "GB"),
        ("www.example.com.au", "com.au", "AU"),
        ("news.city.kawasaki.jp", "kawasaki.jp", "JP"),
        ("www.bücher.de", "de", "DE"),
        ("пример.рф", "xn--p1ai", "RU"),
        ("示例.中国", "xn--fiqs8s", "CN"),
        ("example.ai", "ai", "AI"),
        ("example.co", "co", "CO"),
    ],
)
def test_country_code_namespaces(host: str, suffix: str, code: str) -> None:
    row = domain_geography(host)
    assert row["tld_type"] == "country-code"
    assert row["tld"] == suffix.rsplit(".", 1)[-1]
    assert row["public_suffix"] == suffix and row["private_suffix"] is None
    assert row["namespace_code"] == row["country_code"] == code
    assert row["country_name"] and row["country_name"] == row["namespace_name"]
    assert str(row["source"]).endswith("tldextract:" + version("tldextract"))


@pytest.mark.parametrize("suffix", ["com", "org", "edu", "news", "dev", "london"])
def test_generic_names_are_not_country_evidence(suffix: str) -> None:
    row = domain_geography("uk.example." + suffix)
    assert row["tld_type"] == "generic"
    assert row["namespace_code"] is row["country_code"] is row["country_name"] is None


@pytest.mark.parametrize(
    ("suffix", "code"), [("ac", "AC"), ("eu", "EU"), ("ευ", "EU"), ("su", "SU")]
)
def test_special_namespace_not_a_current_country(suffix: str, code: str) -> None:
    row = domain_geography("example." + suffix)
    assert row["tld_type"] == "country-code"
    assert row["namespace_code"] == code and row["namespace_name"]
    assert row["country_code"] is row["country_name"] is None


def test_private_suffix_is_separate_from_the_registry() -> None:
    row = domain_geography("tenant.github.io")
    assert row["private_suffix"] == "github.io"
    assert row["public_suffix"] == "io" and row["country_code"] == "IO"
    assert domain_geography("uk.blogspot.com")["country_code"] is None
    assert domain_geography("example.arpa")["tld_type"] == "special-use"
    assert domain_geography("example.onion")["tld_type"] == "unknown"


@pytest.mark.parametrize("host", ["", "com", "localhost", "127.0.0.1", "bad_name.test"])
def test_invalid_hosts_are_not_classified(host: str) -> None:
    with pytest.raises(ValueError):
        domain_geography(host)
