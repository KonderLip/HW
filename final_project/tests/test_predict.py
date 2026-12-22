import json
from unittest.mock import Mock

import pytest
from httpx import ASGITransport, AsyncClient

from dependencies import get_moderation_service
from main import app
from services.moderation import ModerationService


@pytest.fixture
def payload():
    return {
        "seller_id": 1,
        "is_verified_seller": False,
        "item_id": 10,
        "name": "Test item",
        "description": "Description",
        "category": 2,
        "images_qty": 1,
    }


@pytest.mark.parametrize(
    ("is_verified_seller", "images_qty", "expected"),
    [
        (True, 0, True),
        (True, 3, True),
        (False, 1, True),
        (False, 5, True),
        (False, 0, False),
    ],
)
async def test_predict(client, payload, is_verified_seller, images_qty, expected):
    payload.update(
        is_verified_seller=is_verified_seller,
        images_qty=images_qty,
    )
    response = await client.post("/predict", json=payload)

    assert response.status_code == 200
    assert response.json() is expected


@pytest.mark.parametrize(
    "field",
    [
        "seller_id",
        "is_verified_seller",
        "item_id",
        "name",
        "description",
        "category",
        "images_qty",
    ],
)
async def test_predict_missing_field(client, payload, field):
    del payload[field]
    response = await client.post("/predict", json=payload)

    assert response.status_code == 400
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("seller_id", "1"),
        ("seller_id", 0),
        ("item_id", -1),
        ("name", "   "),
        ("unknown", 1),
        ("is_verified_seller", "true"),
        ("is_verified_seller", 1),
        ("item_id", "10"),
        ("name", 123),
        ("description", 123),
        ("category", "2"),
        ("images_qty", "1"),
        ("images_qty", True),
        ("images_qty", 1.0),
        ("images_qty", -1),
        ("name", ""),
    ],
)
async def test_predict_validation(client, payload, field, value):
    payload[field] = value
    response = await client.post("/predict", json=payload)

    assert response.status_code == 400
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize("headers", [{}, {"Content-Type": "text/plain"}])
async def test_predict_invalid_content_type(client, payload, headers):
    response = await client.post(
        "/predict", content=json.dumps(payload), headers=headers
    )

    assert response.status_code == 400
    assert "detail" in response.json()


async def test_predict_invalid_json(client):
    response = await client.post(
        "/predict",
        content=b'{"item_id":',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 400
    assert "detail" in response.json()


async def test_predict_empty_body(client):
    response = await client.post("/predict", json={})

    assert response.status_code == 400
    assert len(response.json()["detail"]) == 7


async def test_predict_internal_error(client, payload, monkeypatch):
    service = Mock(spec=ModerationService)
    service.predict.side_effect = RuntimeError("Something went wrong")

    monkeypatch.setitem(
        app.dependency_overrides,
        get_moderation_service,
        lambda: service,
    )
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as http:
        response = await http.post("/predict", json=payload)

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    service.predict.assert_called_once()
