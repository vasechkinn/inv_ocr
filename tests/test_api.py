import json

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import decode_token
from app.infrastructure.export.csv_export import sanitize_spreadsheet_cell

AUTH = "/api/v1/auth"
DOCS = "/api/v1/documents"
type Headers = tuple[dict[str, str], dict[str, str]]


def test_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET_KEY")
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(TESTING=False, JWT_SECRET_KEY=" ")
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(TESTING=False)
    assert Settings(TESTING=True).JWT_SECRET_KEY
    db = Settings(
        DB_TYPE="postgresql", DB_NAME="docs", DB_USER="user", DB_PASSWORD="x#@/"
    )
    assert (
        db.get_database_url()
        == "postgresql+psycopg://user:x%23%40%2F@localhost:5432/docs"
    )


def test_headers_and_auth(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").json()["db"] == "ok"
    response = client.get("/")
    assert response.status_code == 200 and "/static/scripts/upload.js" in response.text
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert (
        "unsafe-inline"
        not in response.headers["Content-Security-Policy"]
        .split("script-src")[1]
        .split(";")[0]
    )
    assert "/upload/" not in client.get("/openapi.json").json()["paths"]
    assert client.get(f"{AUTH}/me").status_code == 401
    assert client.get(DOCS).status_code == 401
    assert client.get("/save/my-invoices").status_code == 401
    assert client.post("/save/invoice", json={}).status_code == 401
    assert (
        client.post("/upload/", files={"file": ("bad.png", b"bad")}).status_code == 401
    )
    login = {"email": "User@Mail.ru", "password": "top-secret"}
    assert client.post(f"{AUTH}/register", json=login).status_code == 201
    assert client.post(f"{AUTH}/register", json=login).status_code == 409
    assert (
        client.post(f"{AUTH}/token", json={**login, "password": "wrong"}).status_code
        == 401
    )
    tokens = client.post(f"{AUTH}/token", json=login).json()
    access, refresh = tokens["access_token"], tokens["refresh_token"]
    assert decode_token(access)["sub"] == "1"
    assert decode_token(refresh)["type"] == "refresh"
    me = client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {access}"})
    assert me.json()["email"] == "user@mail.ru" and "password" not in me.text
    assert (
        client.get(
            f"{AUTH}/me", headers={"Authorization": f"Bearer {refresh}"}
        ).status_code
        == 401
    )
    assert (
        client.post(f"{AUTH}/refresh", json={"refresh_token": access}).status_code
        == 401
    )
    assert (
        client.post(f"{AUTH}/refresh", json={"refresh_token": refresh}).json()[
            "access_token"
        ]
        != access
    )
    assert (
        client.post(
            f"{AUTH}/token", data={"username": "user@mail.ru", "password": "top-secret"}
        ).status_code
        == 200
    )


def test_policy_and_legacy_auth(client: TestClient) -> None:
    login = {"email": "one@gmail.com", "password": "no-leaks-please"}
    response = client.post("/api/auth/register", json=login)
    assert response.status_code == 422 and login["password"] not in response.text
    get_settings().ALLOWED_EMAIL_POLICY = "allowlist_ru"
    assert (
        client.post(
            "/api/auth/register", json={**login, "email": "one@example.org"}
        ).status_code
        == 422
    )
    get_settings().ALLOWED_EMAIL_POLICY = "all"
    assert client.post("/api/auth/register", json=login).status_code == 200
    assert client.post("/api/auth/token", json=login).json()["access_token"]


def test_rate_limit(client: TestClient) -> None:
    settings = get_settings()
    settings.RATE_LIMIT_AUTH_PER_MIN = 1
    for _ in range(3):
        assert client.post(f"{AUTH}/token", json={}).status_code == 422
    settings.RATE_LIMIT_ENABLED = True
    assert client.post("/api/auth/token", json={}).status_code == 422
    over_limit = client.post(f"{AUTH}/token", json={})
    assert over_limit.status_code == 429 and "Retry-After" in over_limit.headers
    settings.RATE_LIMIT_ENABLED = False
    assert client.post(f"{AUTH}/token", json={}).status_code == 422


def test_document_crud_filters_and_ownership(
    client: TestClient, users: Headers
) -> None:
    owner, other = users
    source = {
        "document_type": "upd",
        "date": "2026-03-17",
        "document_number": "XY/55",
        "provider_name": 'ООО "Свет" & <Мир>',
        "provider_inn": "7707083893",
        "provider_bik": "044525225",
        "provider_account": "40702810200000000001",
        "buyer_name": "АО «Лилия»",
        "buyer_inn": "500100732259",
        "summa": "987 654 321 012,19",
        "nds_sum": "200.00",
        "file_hash": "e" * 64,
        "raw_text": "<xml> & 'text'",
    }
    res = client.post(DOCS, json=source, headers=owner)
    assert res.status_code == 201, res.text
    initial = res.json()
    assert initial["summa"] == "987654321012.19" and initial["nds_sum"] == "200.00"
    assert (
        initial["provider_name"] == source["provider_name"]
        and initial["raw_text"] == source["raw_text"]
    )
    assert not initial["duplicate_warning"]
    url = f"{DOCS}/{initial['id']}"
    assert client.get(url, headers=owner).json() == initial
    assert client.get(url, headers=other).status_code == 404
    assert client.get(url + "/export/1c", headers=other).status_code == 404
    assert (
        client.patch(url, json={"buyer_name": "changed"}, headers=other).status_code
        == 404
    )
    assert client.delete(url, headers=other).status_code == 404
    assert client.get(DOCS, headers=other).json()["total"] == 0
    assert (
        source["document_number"]
        not in client.get(DOCS + "/export/csv", headers=other).text
    )
    second = client.post(
        DOCS,
        json={**source, "file_hash": None, "provider_name": "ООО Свет"},
        headers=owner,
    ).json()
    assert (
        second["duplicate_warning"] and second["supplier_id"] == initial["supplier_id"]
    )
    assert client.post(
        DOCS, json={"file_hash": source["file_hash"]}, headers=owner
    ).json()["duplicate_warning"]
    separate = client.post(DOCS, json=source, headers=other).json()
    assert (
        not separate["duplicate_warning"]
        and separate["supplier_id"] != initial["supplier_id"]
    )
    assert separate["buyer_id"] != initial["buyer_id"]
    for q in ["свет", "ЛИЛИЯ", "XY/55"]:
        results = client.get(
            DOCS,
            headers=owner,
            params={
                "q": q,
                "inn": "500100732259",
                "date_from": "2026-03-17",
                "date_to": "2026-03-17",
                "limit": 1,
                "document_type": "upd",
            },
        ).json()
        assert (
            results["total"] == 2 and results["has_more"] and len(results["items"]) == 1
        )
    for key, value in (
        ("q", "%"),
        ("date_from", "2026-04-01"),
        ("document_type", "invoice"),
    ):
        results = client.get(DOCS, headers=owner, params={key: value}).json()
        assert initial["id"] not in [item["id"] for item in results["items"]]
    patched = client.patch(
        url, json={"buyer_name": "ООО Май", "nds_sum": None}, headers=owner
    ).json()
    assert patched["buyer_name"] == "ООО Май" and patched["nds_sum"] is None
    assert patched["summa"] == initial["summa"]
    assert (
        client.get(f"{DOCS}/{second['id']}", headers=owner).json()["buyer_name"]
        == source["buyer_name"]
    )
    assert client.delete(url, headers=owner).status_code == 204
    assert client.get(url, headers=owner).status_code == 404


def test_exports_and_legacy_response(client: TestClient, users: Headers) -> None:
    headers = users[0]
    data = {
        "provider_name": 'ООО "Мир"',
        "buyer_name": "АО Сон",
        "date": "2026-03-01",
        "summa": "1 200,50",
        "nds_sum": "200.00",
        "nds_percent": 20,
        "buyer_inn": "",
        "document_number": "=4+3\nКонецДокумента",
    }
    saved = client.post("/save/invoice", headers=headers, json=data).json()
    assert saved["success"] and json.loads(saved["copy_text"]) == saved["invoice"]
    history = client.get("/save/my-invoices", headers=headers).json()
    assert history["invoices"] == [saved["invoice"]]
    invoice = history["invoices"][0]
    assert (
        invoice["summ"] == "1200.50"
        and invoice["supplier"]["name_sup"] == data["provider_name"]
    )
    assert invoice["buyer"]["buyer_company"] == data["buyer_name"]
    replay = client.post(
        DOCS, json={**data, "provider_name": "ооо «Мир»"}, headers=headers
    ).json()
    assert replay["supplier_id"] == invoice["supplier_id"]
    csv = client.get(DOCS + "/export/csv", headers=headers)
    assert "'=4+3" in csv.text
    export = client.get(f"{DOCS}/{invoice['id']}/export/1c", headers=headers)
    assert export.text.startswith("1CClientBankExchange")
    assert "Сумма=1200.50" in export.text and "Плательщик=АО Сон" in export.text
    assert export.text.splitlines().count("КонецДокумента") == 1
    for char in "=+-@\t\r":
        assert sanitize_spreadsheet_cell(char + "formula") == "'" + char + "formula"
    for field in (
        {"user_id": 2},
        {"summa": "-1"},
        {"summa": "1.232"},
        {"provider_inn": "abc"},
        {"nds_percent": 19},
    ):
        assert client.post(DOCS, json=field, headers=headers).status_code == 422


def test_same_inn_different_payment_accounts(
    client: TestClient, users: Headers
) -> None:
    owner = users[0]
    supplier = {"provider_inn": "7707083893", "provider_name": "ООО Заря"}
    first, second = "40702810200000000001", "40702810500000000002"
    records = []
    for account in (first, second, first):
        doc = client.post(
            DOCS, headers=owner, json={**supplier, "provider_account": account}
        ).json()
        assert doc["provider_account"] == account
        records.append(doc)
    assert records[0]["supplier_id"] == records[2]["supplier_id"]
    for doc, account in zip(records, (first, second, first), strict=True):
        response = client.get(f"{DOCS}/{doc['id']}/export/1c", headers=owner)
        assert f"ПолучательСчет={account}" in response.text
