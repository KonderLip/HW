import json
from datetime import datetime

import pytest


@pytest.mark.parametrize("endpoint", ["/simple_predict", "/predict"])
@pytest.mark.integration
async def test_audit(db_client, item_id, logs_dir, endpoint):
    body = {"item_id": item_id}
    if endpoint == "/predict":
        body.update(
            seller_id=1,
            is_verified_seller=False,
            name="Стол",
            description="",
            category=2,
            images_qty=0,
        )
    ids = []
    for _ in range(2):
        response = await db_client.post(endpoint, json=body)
        ids.append(response.headers["X-Request-ID"])
        assert response.status_code == 200
        assert response.json() is False

    lines = (logs_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    for line, request_id in zip(lines, ids, strict=True):
        record = json.loads(line)
        assert record.pop("trace_id") == request_id
        assert datetime.fromisoformat(record.pop("timestamp")).tzinfo is not None
        assert record == {"item_id": item_id, "result": False, "endpoint": endpoint}


@pytest.mark.integration
async def test_audit_write_error(db_client, item_id, logs_dir):
    (logs_dir / "predictions.jsonl").mkdir()
    response = await db_client.post("/simple_predict", json={"item_id": item_id})
    assert response.status_code == 200
    assert response.json() is False
