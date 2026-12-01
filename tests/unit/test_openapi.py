from beacon.app import create_app
from tests.helpers import make_settings


def test_the_ingest_body_is_documented_for_both_content_types() -> None:
    schema = create_app(make_settings()).openapi()
    body = schema["paths"]["/v1/events"]["post"]["requestBody"]["content"]
    for content_type in ("text/plain", "application/json"):
        assert body[content_type]["schema"] == {"$ref": "#/components/schemas/IngestRequest"}
    components = schema["components"]["schemas"]
    assert components["IngestRequest"]["properties"]["events"]["items"] == {
        "$ref": "#/components/schemas/RawEvent"
    }
    assert "event_id" in components["RawEvent"]["properties"]
