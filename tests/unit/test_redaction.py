"""Secret redaction tests."""

from fabric_inspector.security.redaction import REDACTED, redact, redact_text


def test_redacts_sensitive_keys_recursively() -> None:
    value = {
        "password": "top-secret",
        "nested": {"client_secret": "also-secret", "safe": "visible"},
        "items": [{"access_token": "token-value"}],
    }

    result = redact(value)

    assert result == {
        "password": REDACTED,
        "nested": {"client_secret": REDACTED, "safe": "visible"},
        "items": [{"access_token": REDACTED}],
    }


def test_redacts_secret_patterns_in_text() -> None:
    value = (
        "Authorization: Bearer abc.def "
        "Password=hunter2; user=person@example.com "
        "https://example.test/?sv=1&sig=secret"
    )

    result = redact_text(value)

    assert "hunter2" not in result
    assert "person@example.com" not in result
    assert "sig=secret" not in result
    assert "Bearer abc.def" not in result


def test_non_sensitive_values_remain_visible() -> None:
    assert redact({"row_limit": 1000, "environment": "test"}) == {
        "row_limit": 1000,
        "environment": "test",
    }
