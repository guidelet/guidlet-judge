"""F2 — problems: duyệt công khai, bảo vệ input ẩn, ZIP import."""

from __future__ import annotations

import io
import zipfile

from tests.conftest import csrf_headers


def _make_zip(pairs: dict[int, tuple[str, str]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for ordinal, (inp, out) in pairs.items():
            zf.writestr(f"{ordinal:02d}.in", inp)
            zf.writestr(f"{ordinal:02d}.out", out)
    return buffer.getvalue()


async def _create_problem(admin) -> str:
    response = await admin.post(
        "/api/v1/problems",
        json={"title": "Tổng hai số 2", "statement": "In ra a + b", "timeLimitMs": 2000},
        headers=csrf_headers(admin),
    )
    assert response.status_code == 201, response.text
    return response.json()["problem"]["id"]


async def test_anonymous_can_browse_problems(client):
    response = await client.get("/api/v1/problems")
    assert response.status_code == 200
    problems = response.json()["problems"]
    assert any(p["slug"] == "tong-hai-so" for p in problems)


async def test_hidden_testcases_not_exposed(client):
    # bài mẫu seed có 3 test ẩn → detail chỉ hiện samples rỗng + testCount
    problems = (await client.get("/api/v1/problems")).json()["problems"]
    pid = next(p["id"] for p in problems if p["slug"] == "tong-hai-so")
    detail = (await client.get(f"/api/v1/problems/{pid}")).json()["problem"]
    assert detail["testCount"] == 3
    assert detail["samples"] == []
    assert "input" not in detail  # không lộ input ẩn ở cấp problem


async def test_admin_crud_problem(admin_client):
    pid = await _create_problem(admin_client)
    response = await admin_client.patch(
        f"/api/v1/problems/{pid}",
        json={"title": "Đổi tiêu đề"},
        headers=csrf_headers(admin_client),
    )
    assert response.status_code == 200
    assert response.json()["problem"]["title"] == "Đổi tiêu đề"
    response = await admin_client.delete(f"/api/v1/problems/{pid}", headers=csrf_headers(admin_client))
    assert response.status_code == 200
    problems = (await admin_client.get("/api/v1/problems")).json()["problems"]
    assert all(p["id"] != pid for p in problems)


async def test_testcase_visibility_and_ordinal_conflict(admin_client):
    pid = await _create_problem(admin_client)
    response = await admin_client.post(
        f"/api/v1/problems/{pid}/testcases",
        json={"ordinal": 1, "input": "1 2\n", "expectedOutput": "3\n", "visibility": "sample", "points": 2},
        headers=csrf_headers(admin_client),
    )
    assert response.status_code == 201
    # trùng ordinal → 409
    response = await admin_client.post(
        f"/api/v1/problems/{pid}/testcases",
        json={"ordinal": 1, "input": "x", "expectedOutput": "y"},
        headers=csrf_headers(admin_client),
    )
    assert response.status_code == 409
    # sample hiện trong detail public
    detail = (await admin_client.get(f"/api/v1/problems/{pid}")).json()["problem"]
    assert detail["samples"][0]["input"] == "1 2\n"


async def test_bulk_zip_import(admin_client):
    pid = await _create_problem(admin_client)
    data = _make_zip({1: ("1 2\n", "3\n"), 2: ("5 5\n", "10\n")})
    response = await admin_client.post(
        f"/api/v1/problems/{pid}/testcases/bulk",
        content=data,
        headers={**csrf_headers(admin_client), "content-type": "application/zip"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body == {"imported": 2, "created": 2, "updated": 0}

    # nhập lại: update 2 cặp cũ + thêm 1 cặp mới
    data = _make_zip({1: ("9 9\n", "18\n"), 3: ("2 2\n", "4\n")})
    response = await admin_client.post(
        f"/api/v1/problems/{pid}/testcases/bulk",
        content=data,
        headers={**csrf_headers(admin_client), "content-type": "application/zip"},
    )
    assert response.json() == {"imported": 2, "created": 1, "updated": 1}

    testcases = (await admin_client.get(f"/api/v1/problems/{pid}/testcases")).json()["testcases"]
    by_ordinal = {t["ordinal"]: t for t in testcases}
    assert by_ordinal[1]["input"] == "9 9\n"
    assert len(testcases) == 3


async def test_bulk_zip_rejects_bad_names(admin_client):
    pid = await _create_problem(admin_client)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("readme.txt", "hello")
    response = await admin_client.post(
        f"/api/v1/problems/{pid}/testcases/bulk",
        content=buffer.getvalue(),
        headers={**csrf_headers(admin_client), "content-type": "application/zip"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_ZIP_FILE"


async def test_bulk_zip_requires_full_pairs(admin_client):
    pid = await _create_problem(admin_client)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("01.in", "1 2\n")
    response = await admin_client.post(
        f"/api/v1/problems/{pid}/testcases/bulk",
        content=buffer.getvalue(),
        headers={**csrf_headers(admin_client), "content-type": "application/zip"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INCOMPLETE_TEST_PAIR"


async def test_patch_allowed_languages(admin_client):
    """Tái hiện lỗi: PATCH allowedLanguages đọc nhầm thuộc tính allowed_languages → 500."""
    pid = await _create_problem(admin_client)
    response = await admin_client.patch(
        f"/api/v1/problems/{pid}",
        json={"allowedLanguages": ["python3", "cpp17"]},
        headers=csrf_headers(admin_client),
    )
    assert response.status_code == 200, response.text
    assert response.json()["problem"]["allowedLanguages"] == ["python3", "cpp17"]
