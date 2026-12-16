from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from oj import main
from oj.static_files import resolve_static


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    root.mkdir()
    (root / "index.html").write_text("test SPA", encoding="utf-8")
    (root / "valid.txt").write_text("public fixture", encoding="utf-8")
    return root


@pytest.mark.parametrize("requested", ["", "missing.txt", ".", "bad\x00name", "folder/../valid.txt"])
def test_resolver_rejects_invalid_path(dist: Path, requested: str) -> None:
    assert resolve_static(dist, requested) is None


def test_resolver_accepts_relative_regular_file(dist: Path) -> None:
    assert resolve_static(dist, "valid.txt") == (dist / "valid.txt").resolve()


def test_resolver_rejects_absolute_and_external_paths(dist: Path) -> None:
    private = dist.parent / "private.txt"
    private.write_text("private fixture", encoding="utf-8")
    assert resolve_static(dist, str(private.resolve())) is None
    assert resolve_static(dist, "../private.txt") is None


@pytest.fixture
def external_link(dist: Path) -> Iterator[Path]:
    outside = dist.parent / "private.txt"
    outside.write_text("private fixture", encoding="utf-8")
    link = dist / "external.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Cannot create symlinks: {exc}")
    yield link


def test_resolver_rejects_external_symlink(dist: Path, external_link: Path) -> None:
    assert resolve_static(dist, external_link.name) is None


def test_spa_serves_file_and_fallback(dist: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "STATIC_DIR", dist)
    with TestClient(main.app) as client:
        assert client.get("/valid.txt").text == "public fixture"
        assert client.get("/bai/example").text == "test SPA"
        assert client.get("/api/unknown").status_code == 404


def test_spa_falls_back_for_rejected_file(
    dist: Path, external_link: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "STATIC_DIR", dist)
    with TestClient(main.app) as client:
        response = client.get(f"/{external_link.name}")
    assert response.status_code == 200
    assert response.text == "test SPA"


@pytest.fixture(autouse=True)
def mock_startup(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    monkeypatch.setenv("OJ_JUDGE_KEY", "fixture-key")
    calls = MagicMock()
    monkeypatch.setattr(main.db, "init_db", calls.init_db)
    monkeypatch.setattr(main.feedback, "start", calls.feedback)
    monkeypatch.setattr(main.judge, "start_workers", calls.judge)
    monkeypatch.setattr(main.hint, "start_log_sync", calls.sync)
    monkeypatch.setattr(main.db, "SessionLocal", calls.session)
    return calls


def test_startup_order(mock_startup: MagicMock) -> None:
    with TestClient(main.app):
        pass
    assert [call[0] for call in mock_startup.mock_calls[:5]] == [
        "init_db",
        "feedback",
        "judge",
        "sync",
        "session",
    ]


def test_startup_requires_key(monkeypatch: pytest.MonkeyPatch, mock_startup: MagicMock) -> None:
    monkeypatch.delenv("OJ_JUDGE_KEY")
    with pytest.raises(RuntimeError, match="OJ_JUDGE_KEY"), TestClient(main.app):
        pytest.fail("Startup accepted missing judge key")
    mock_startup.init_db.assert_not_called()


def test_missing_index_returns_not_found(dist: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (dist / "index.html").unlink()
    monkeypatch.setattr(main, "STATIC_DIR", dist)
    with TestClient(main.app) as client:
        assert client.get("/missing").status_code == 404


def test_progress_rejects_external_log(dist: Path, external_link: Path) -> None:
    from oj import progress

    external_link.rename(dist / "build.log")
    with patch.object(progress, "BUILDS", dist.parent):
        assert progress.progress(dist.name, "building")["log"] == []


def test_media_serves_public_file_and_rejects_external_symlink(
    dist: Path, external_link: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from oj import profile

    monkeypatch.setattr(profile, "MEDIA", dist)
    public_name = "a" * 24 + ".webp"
    external_name = "b" * 24 + ".webp"
    (dist / public_name).write_bytes(b"public media fixture")
    external_link.rename(dist / external_name)
    with TestClient(main.app) as client:
        assert client.get(f"/api/media/{public_name}").content == b"public media fixture"
        assert client.get(f"/api/media/{external_name}").status_code == 404


def test_backup_stays_in_aside_directory(dist: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import HTTPException

    from oj import admin

    monkeypatch.setattr(admin, "ASIDE", dist)
    assert admin._aside_file("problem-example.json") == dist.resolve() / "problem-example.json"
    with pytest.raises(HTTPException, match="422"):
        admin._aside_file("nested/problem-example.json")


def test_build_rejects_invalid_directory(dist: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from oj import build

    session = MagicMock()
    problem = session.return_value.__enter__.return_value.get.return_value
    problem.slug = str(dist.resolve())
    problem.statement = {}
    problem.samples = []
    monkeypatch.setattr(build, "BUILDS", dist)
    monkeypatch.setattr(build.db, "SessionLocal", session)
    with patch.object(build.subprocess, "run") as pipeline:
        build.build("fixture-id")
    pipeline.assert_not_called()
    assert problem.status == "draft"
