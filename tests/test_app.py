"""Unit tests for app.py (volunteer-service). No AWS, database or network access."""
from unittest import mock

import pytest
from boto3.dynamodb.conditions import Attr

FIXED_UUID = "11111111-2222-3333-4444-555555555555"
FIXED_TIME = 1700000000.987

VALID_PAYLOAD = {"name": "Ana Silva", "email": "ana@example.com", "ngo_id": "7"}


# --------------------------------------------------------------------------- startup

def test_startup_creates_dynamodb_resource_and_table(boto3_resource, app_module):
    boto3_resource.assert_called_once_with("dynamodb", region_name="us-east-1")
    boto3_resource.return_value.Table.assert_called_once_with("volunteers-test")


def test_startup_uses_aws_region_from_environment(aws_env, boto3_resource, import_app):
    aws_env.setenv("AWS_REGION", "sa-east-1")
    import_app()
    boto3_resource.assert_called_once_with("dynamodb", region_name="sa-east-1")


def test_startup_defaults_region_to_us_east_1_when_unset(aws_env, boto3_resource, import_app):
    aws_env.delenv("AWS_REGION")
    import_app()
    boto3_resource.assert_called_once_with("dynamodb", region_name="us-east-1")


def test_startup_exits_with_code_1_when_table_env_var_is_missing(aws_env, boto3_resource, import_app):
    aws_env.delenv("AWS_DYNAMODB_TABLE")
    with pytest.raises(SystemExit) as exc_info:
        import_app()
    assert exc_info.value.code == 1
    boto3_resource.assert_not_called()


def test_startup_exits_with_code_1_when_table_env_var_is_empty(aws_env, import_app):
    aws_env.setenv("AWS_DYNAMODB_TABLE", "")
    with pytest.raises(SystemExit) as exc_info:
        import_app()
    assert exc_info.value.code == 1


def test_startup_exits_with_code_1_when_boto3_resource_raises(boto3_resource, import_app):
    boto3_resource.side_effect = Exception("no credentials")
    with pytest.raises(SystemExit) as exc_info:
        import_app()
    assert exc_info.value.code == 1


# --------------------------------------------------------------------------- /health

def test_health_returns_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "service": "volunteer-service"}


# --------------------------------------------------------------------------- POST /volunteers

def test_register_volunteer_returns_201_and_saves_item(client, table, app_module):
    with mock.patch.object(app_module.uuid, "uuid4", return_value=FIXED_UUID), \
            mock.patch.object(app_module.time, "time", return_value=FIXED_TIME):
        response = client.post("/volunteers", json=VALID_PAYLOAD)

    expected_item = {
        "volunteer_id": FIXED_UUID,
        "name": "Ana Silva",
        "email": "ana@example.com",
        "ngo_id": 7,
        "registered_at": "1700000000",
    }
    assert response.status_code == 201
    assert response.get_json() == expected_item
    table.put_item.assert_called_once_with(Item=expected_item)


def test_register_volunteer_converts_ngo_id_to_int(client, table):
    client.post("/volunteers", json=VALID_PAYLOAD)
    item = table.put_item.call_args.kwargs["Item"]
    assert item["ngo_id"] == 7
    assert isinstance(item["ngo_id"], int)


def test_register_volunteer_registered_at_is_integer_timestamp_string(client, table, app_module):
    with mock.patch.object(app_module.time, "time", return_value=FIXED_TIME):
        client.post("/volunteers", json=VALID_PAYLOAD)
    registered_at = table.put_item.call_args.kwargs["Item"]["registered_at"]
    assert registered_at == "1700000000"
    assert isinstance(registered_at, str)


def test_register_volunteer_generates_a_new_id_per_request(client, table):
    client.post("/volunteers", json=VALID_PAYLOAD)
    client.post("/volunteers", json=VALID_PAYLOAD)
    ids = [c.kwargs["Item"]["volunteer_id"] for c in table.put_item.call_args_list]
    assert len(set(ids)) == 2


@pytest.mark.parametrize("missing_field", ["name", "email", "ngo_id"])
def test_register_volunteer_returns_400_when_required_field_is_missing(client, table, missing_field):
    payload = {k: v for k, v in VALID_PAYLOAD.items() if k != missing_field}
    response = client.post("/volunteers", json=payload)
    assert response.status_code == 400
    assert response.get_json() == {"error": "Campos obrigatórios ausentes"}
    table.put_item.assert_not_called()


def test_register_volunteer_returns_400_when_body_is_empty_object(client, table):
    response = client.post("/volunteers", json={})
    assert response.status_code == 400
    assert response.get_json() == {"error": "Campos obrigatórios ausentes"}
    table.put_item.assert_not_called()


def test_register_volunteer_returns_400_when_body_is_json_null(client, table):
    response = client.post("/volunteers", data="null", content_type="application/json")
    assert response.status_code == 400
    assert response.get_json() == {"error": "Campos obrigatórios ausentes"}
    table.put_item.assert_not_called()


def test_register_volunteer_returns_400_without_json_content_type(client, table):
    # Observed with Flask 2.2.2: get_json() aborts with Werkzeug's HTML 400 page
    # (not the route's JSON error) when Content-Type is not application/json.
    response = client.post("/volunteers", data="name=Ana", content_type="application/x-www-form-urlencoded")
    assert response.status_code == 400
    assert response.get_json(silent=True) is None
    table.put_item.assert_not_called()


def test_register_volunteer_returns_400_when_json_is_malformed(client, table):
    response = client.post("/volunteers", data="{not json", content_type="application/json")
    assert response.status_code == 400
    assert response.get_json(silent=True) is None
    table.put_item.assert_not_called()


def test_register_volunteer_returns_500_when_put_item_fails(client, table):
    table.put_item.side_effect = Exception("DynamoDB unavailable")
    response = client.post("/volunteers", json=VALID_PAYLOAD)
    assert response.status_code == 500
    assert response.get_json() == {"error": "Erro interno ao processar dados"}


def test_register_volunteer_with_non_numeric_ngo_id_raises_value_error(client, table):
    # KNOWN BUG (documented, not fixed): int(data['ngo_id']) runs outside the try block,
    # so ngo_id="abc" raises ValueError. With TESTING=True the exception propagates to
    # the test; in production Flask turns it into an HTML 500. The expected behaviour
    # would be a 400 with a JSON validation error.
    with pytest.raises(ValueError):
        client.post("/volunteers", json={**VALID_PAYLOAD, "ngo_id": "abc"})
    table.put_item.assert_not_called()


def test_get_on_volunteers_collection_returns_405(client):
    assert client.get("/volunteers").status_code == 405


# --------------------------------------------------------------------------- GET /volunteers/<ngo_id>

def test_get_volunteers_by_ngo_returns_items(client, table):
    items = [{"volunteer_id": FIXED_UUID, "name": "Ana Silva", "ngo_id": 7}]
    table.scan.return_value = {"Items": items, "Count": 1}

    response = client.get("/volunteers/7")

    assert response.status_code == 200
    assert response.get_json() == items
    table.scan.assert_called_once_with(FilterExpression=Attr("ngo_id").eq(7))


def test_get_volunteers_by_ngo_returns_empty_list_when_response_has_no_items(client, table):
    table.scan.return_value = {}
    response = client.get("/volunteers/7")
    assert response.status_code == 200
    assert response.get_json() == []


def test_get_volunteers_by_ngo_returns_500_when_scan_fails(client, table):
    table.scan.side_effect = Exception("DynamoDB unavailable")
    response = client.get("/volunteers/7")
    assert response.status_code == 500
    assert response.get_json() == {"error": "Erro interno"}


def test_get_volunteers_by_ngo_returns_404_for_non_integer_id(client, table):
    response = client.get("/volunteers/abc")
    assert response.status_code == 404
    table.scan.assert_not_called()


def test_get_volunteers_by_ngo_returns_404_for_negative_id(client, table):
    # Werkzeug's <int:> converter does not accept a sign by default.
    response = client.get("/volunteers/-1")
    assert response.status_code == 404
    table.scan.assert_not_called()
