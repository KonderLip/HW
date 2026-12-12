import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from dependencies import get_moderation_service
from main import app
from services.moderation import ModerationService

client = TestClient(app)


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
def test_predict(payload, is_verified_seller, images_qty, expected):
    payload.update(
        is_verified_seller=is_verified_seller,
        images_qty=images_qty,
    )
    response = client.post("/predict", json=payload)

    assert response.status_code == 200
    assert response.json() is expected


@pytest.mark.parametrize(
    "field",
    [
        "seller_id", "is_verified_seller", "item_id",
        "name", "description", "category", "images_qty",
    ],
)
def test_predict_missing_field(payload, field):
    del payload[field]
    response = client.post("/predict", json=payload)

    assert response.status_code == 400
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("seller_id", "1"),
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
def test_predict_validation(payload, field, value):
    payload[field] = value
    response = client.post("/predict", json=payload)

    assert response.status_code == 400
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize("headers", [{}, {"Content-Type": "text/plain"}])
def test_predict_invalid_content_type(payload, headers):
    response = client.post(
        "/predict", content=json.dumps(payload), headers=headers
    )

    assert response.status_code == 400
    assert "detail" in response.json()


def test_predict_invalid_json():
    response = client.post(
        "/predict", content=b'{"item_id":',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 400
    assert "detail" in response.json()


def test_predict_empty_body():
    response = client.post("/predict", json={})

    assert response.status_code == 400
    assert len(response.json()["detail"]) == 7


def test_predict_internal_error(payload, monkeypatch):
    service = Mock(spec=ModerationService)
    service.predict.side_effect = RuntimeError("Something went wrong")

    monkeypatch.setitem(
        app.dependency_overrides,
        get_moderation_service,
        lambda: service,
    )
    response = client.post("/predict", json=payload)

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    service.predict.assert_called_once()
