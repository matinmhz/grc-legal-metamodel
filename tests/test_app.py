from fastapi.testclient import TestClient

from metamodel.app import app

client = TestClient(app)


def test_viewer_and_assets():
    assert client.get("/").status_code == 200
    assert client.get("/static/app.js").status_code == 200


def test_laws_listed():
    assert [law["id"] for law in client.get("/api/laws").json()] == ["FADP", "GDPR"]


def test_fadp_relations_hierarchy_and_labels():
    response = client.get("/api/model", params={"law": "FADP"})
    assert response.status_code == 200
    model = response.json()
    units = {unit["id"]: unit for unit in model["units"]}
    assert len(units) == len(model["units"])
    assert {"source": "FADP-2-1-a", "target": "FADP-3-1", "relation": "applies_if_all"} in model["edges"]
    assert units["FADP-2-2-a"]["layer"] == "EXCEPTION"
    assert any(level.get("parent") == "SCOPE_OF_APPLICATION" for level in model["levels"])
    assert list(model["labels"]["levels"]) == [level["level"] for level in model["levels"]]
    assert "gate" not in model["relation_types"]


def test_gdpr_model_uses_gdpr_files():
    model = client.get("/api/model", params={"law": "GDPR"}).json()
    ids = {unit["id"] for unit in model["units"]}
    assert "GDPR-2-1" in ids and not any(i.startswith("FADP-") for i in ids)
    assert {"source": "GDPR-2-1", "target": "GDPR-4-1", "relation": "applies_if_all"} in model["edges"]
    assert "MATERIAL_SCOPE" in model["labels"]["levels"]
    assert all(edge["source"] in ids for edge in model["edges"])


def test_unknown_law_rejected():
    assert client.get("/api/model", params={"law": "XYZ"}).status_code == 404


def test_law_name_is_case_insensitive():
    model = client.get("/api/model", params={"law": "gdpr"}).json()
    assert model["law"] == "GDPR"
