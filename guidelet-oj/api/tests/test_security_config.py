from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import Request

from oj.config import judge_key
from oj.limits import client_ip


def test_judge_key_uses_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OJ_JUDGE_KEY", "fixture-key")
    with patch.object(Path, "read_text", side_effect=AssertionError("read configuration from disk")):
        assert judge_key() == "fixture-key"


def test_missing_judge_key_fails_without_reading_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OJ_JUDGE_KEY", raising=False)
    with (
        patch.object(Path, "home", side_effect=AssertionError("looked up the home directory")),
        patch("builtins.open", side_effect=AssertionError("opened a configuration file")),
        patch.object(Path, "open", side_effect=AssertionError("opened a configuration path")),
        pytest.raises(RuntimeError, match="OJ_JUDGE_KEY"),
    ):
        judge_key()


@pytest.mark.parametrize(
    ("configured", "header", "expected"),
    [
        (None, b"forwarded-peer", "transport-peer"),
        ("0", b"forwarded-peer", "transport-peer"),
        ("1", b"forwarded-peer", "forwarded-peer"),
        ("1", b"", "transport-peer"),
    ],
)
def test_client_ip(
    configured: str | None, header: bytes, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    if configured is None:
        monkeypatch.delenv("OJ_TRUST_CF_HEADER", raising=False)
    else:
        monkeypatch.setenv("OJ_TRUST_CF_HEADER", configured)
    request = Request(
        {"type": "http", "headers": [(b"cf-connecting-ip", header)], "client": ("transport-peer", 443)}
    )
    assert client_ip(request) == expected
