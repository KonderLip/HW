import pytest


@pytest.mark.parametrize(
    ("verified", "images", "expected"),
    [(True, 0, True), (False, 1, True), (False, 0, False)],
)
@pytest.mark.integration
async def test_simple_predict(db_client, make_item, verified, images, expected):
    item_id = await make_item(verified, images)
    response = await db_client.post("/simple_predict", json={"item_id": item_id})

    assert response.status_code == 200
    assert response.json() is expected


@pytest.mark.integration
async def test_item_not_found(db_client):
    response = await db_client.post("/simple_predict", json={"item_id": 1})
    assert response.status_code == 404


@pytest.mark.integration
async def test_invalid_item_id(db_client, invalid_body):
    response = await db_client.post("/simple_predict", json=invalid_body)
    assert response.status_code == 400


@pytest.mark.parametrize("body", [b"", b'{"item_id":', b"null"])
@pytest.mark.integration
async def test_bad_json(db_client, body):
    response = await db_client.post(
        "/simple_predict", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 400


@pytest.mark.integration
async def test_missing_content_type(db_client):
    response = await db_client.post("/simple_predict", content=b'{"item_id":1}')
    assert response.status_code == 400
