"""Extract Compliance Units, with the Claude call replaced by a fixed answer."""

import copy
import io
import time

import pytest
import yaml
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from metamodel import builder, claude_client, extract
from metamodel.app import app
from metamodel.schema import EXTRACTION_SCHEMA

client = TestClient(app)

# A small answer in the shape the schema forces Claude to use.
ANSWER = {
    "law": {
        "code": "TDA", "title": "Test Data Act", "reference": "SR 000.1", "version": "In force since 2026-01-01",
        "language": "en", "scope_articles": ["1-4"], "addressees": ["CONTROLLER"],
        "not_covered": [{"provision": "TDA 5", "reason": "Addressed to authorities"}],
        "overlap_excluded_articles": ["TDA-1"],
    },
    "levels": [
        {"level": "GENERAL", "number": "1", "parent": None},
        {"level": "SCOPE", "number": "1.1", "parent": "GENERAL"},
        {"level": "DUTIES", "number": "2", "parent": None},
    ],
    "units": [
        {"id": "TDA-1-1", "provision": "TDA 1(1)", "summary": "Act applies to private controllers.", "concept": "REQUIREMENT", "test": "BOOLEAN", "level": "SCOPE", "layer": "CORE"},
        {"id": "FACT-2-1", "provision": "TDA 2(1)", "summary": "Data is processed at large scale.", "concept": "FACT", "test": "PARTLY", "level": "DUTIES", "layer": "CONDITION"},
        {"id": "TDA-2-1", "provision": "TDA 2(1)", "summary": "Controller keeps a record of processing.", "concept": "REQUIREMENT", "test": "BOOLEAN", "level": "DUTIES", "layer": "CORE"},
        {"id": "TDA-3-1", "provision": "TDA 3(1)", "summary": "Controller informs the authority within 72 hours.", "concept": "REQUIREMENT", "test": "BOOLEAN", "level": "DUTIES", "layer": "CORE"},
        {"id": "TDA-3-2", "provision": "TDA 3(2)", "summary": "No duty if the record shows no risk.", "concept": "REQUIREMENT", "test": "ASSESSMENT", "level": "DUTIES", "layer": "EXCEPTION"},
        {"id": "TDA-4-1", "provision": "TDA 4(1)", "summary": "Fine up to CHF 250,000.", "concept": "RISK", "test": "NONE", "level": "DUTIES", "layer": "CONSEQUENCE"},
    ],
    "attributes": [
        {"unit": "TDA-2-1", "attribute": "ADDRESSEE", "value": "CONTROLLER"},
        {"unit": "TDA-3-1", "attribute": "DEADLINE", "value": "72 HOURS"},
        {"unit": "TDA-3-1", "attribute": "FORM", "value": "WRITTEN"},
        {"unit": "TDA-3-1", "attribute": "FORM", "value": "ELECTRONIC"},
        {"unit": "TDA-4-1", "attribute": "MAX_AMOUNT", "value": "CHF 250,000"},
    ],
    "relations": [
        {"from": "TDA-2-1", "relation": "APPLIES_IF_ALL", "to": "FACT-2-1"},
        {"from": "TDA-3-1", "relation": "APPLIES_IF_ALL", "to": "FACT-2-1"},
        {"from": "TDA-3-2", "relation": "EXCEPTION_TO", "to": "TDA-3-1"},
        {"from": "TDA-3-1", "relation": "SANCTIONED_BY", "to": "TDA-4-1"},
        {"from": "TDA-1-1", "relation": "CITES", "to": "FACT-2-1"},
    ],
    "labels": [
        {"term": "REQUIREMENT", "kind": "concept", "definition": "Rule the company must follow.", "source": "Prompt v2"},
        {"term": "GENERAL", "kind": "level", "definition": "General provisions.", "source": "TDA headings"},
        {"term": "APPLIES_IF_ALL", "kind": "relation", "definition": "Applies only if all To units are true.", "source": "Prompt v2"},
    ],
    "review": [{"units": "TDA-3-2", "provision": "TDA 3(2)", "finding": "Whether 'no risk' is a fact is doubtful.", "type": "OPEN",
                "verdict": "Kept as ASSESSMENT.", "proposed_fix": "", "status": "OPEN", "source": "TDA 3(2)"}],
    "limits": [{"area": "Language", "limit": "English text only", "effect": "Terms may differ", "what_would_reduce_it": "Read the German text", "source": "-"}],
    "reply": "- 6 units extracted from arts 1-4.\n- TDA 3(2) needs a decision.",
}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Write models and drafts to a temporary folder, never to data/custom."""
    monkeypatch.setattr(extract, "CUSTOM_DIR", tmp_path / "custom")
    extract._jobs.clear()
    yield
    extract._jobs.clear()


def fake_claude(answer=ANSWER, error=None):
    def run(source, on_progress=None):
        if error:
            raise claude_client.ExtractionError(error)
        on_progress and on_progress(1234)
        return copy.deepcopy(answer), {"model": "claude-opus-5-5", "stop_reason": "end_turn",
                                       "input_tokens": 100, "output_tokens": 200, "cache_read_input_tokens": 0}
    return run


def run_extraction(monkeypatch, answer=ANSWER, error=None, name="Test Data Act"):
    monkeypatch.setattr(claude_client, "extract", fake_claude(answer, error))
    response = client.post("/api/extract", data={"name": name, "text": "Art. 1 ..."})
    assert response.status_code == 200, response.text
    job_id = response.json()["id"]
    extract._jobs[job_id]["_thread"].join(5)
    return client.get(f"/api/extract/{job_id}").json()


def test_schema_is_valid_for_structured_outputs():
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(EXTRACTION_SCHEMA)


def test_extract_page_served():
    assert client.get("/extract").status_code == 200
    assert client.get("/static/extract.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200


def test_needs_name_and_text():
    assert client.post("/api/extract", data={"name": " ", "text": "x"}).status_code == 400
    assert client.post("/api/extract", data={"name": "A", "text": "  "}).status_code == 400


def test_draft_table_matches_answer(monkeypatch):
    job = run_extraction(monkeypatch)
    assert job["status"] == "done"
    assert job["problems"] == []
    assert list(job["sheets"]) == ["Units", "Relations", "Attributes", "Levels and Layers", "Level structure", "Overlaps", "Labels"]
    assert [row[0] for row in job["sheets"]["Units"]["rows"]] == [u["id"] for u in ANSWER["units"]]
    # FACT-2-1 is used by arts 2 and 3; art. 1 (scope) is not counted.
    assert job["sheets"]["Overlaps"] == {"columns": ["Unit", "TDA-2", "TDA-3"], "rows": [["FACT-2-1", "ALL", "ALL"]]}
    assert job["counts"]["units"] == 6 and job["reply"].startswith("- 6 units")


def test_excel_and_yaml_have_the_same_content(monkeypatch):
    """Prompt review step 6: the YAML parses and matches the workbook."""
    job = run_extraction(monkeypatch)
    xlsx = client.get(f"/api/extract/{job['id']}/files/xlsx")
    assert xlsx.status_code == 200 and 'filename="TDA_units_v1.xlsx"' in xlsx.headers["content-disposition"]
    book = load_workbook(io.BytesIO(xlsx.content))
    assert book.sheetnames == list(job["sheets"])
    units_sheet = book["Units"]
    assert units_sheet.freeze_panes == "A2" and units_sheet["A1"].font.name == "Arial" and units_sheet["A1"].font.bold
    assert units_sheet["A1"].fill.fgColor.rgb.endswith("1F3A5F")
    doc = yaml.safe_load(client.get(f"/api/extract/{job['id']}/files/yaml").text)
    assert [u["id"] for u in doc["units"]] == [row[0].value for row in units_sheet.iter_rows(min_row=2)]
    assert len(doc["relations"]) == book["Relations"].max_row - 1
    assert sum(len(v) for u in doc["units"] for v in u.get("attributes", {}).values()) == book["Attributes"].max_row - 1
    assert len(doc["levels"]) == book["Level structure"].max_row - 1
    assert len(doc["overlaps"]) == book["Overlaps"].max_row - 1
    assert doc["levels"][0]["parent"] is None and doc["law"]["scope"]["articles"] == ["1-4"]
    assert doc["units"][3]["attributes"] == {"DEADLINE": ["72 HOURS"], "FORM": ["WRITTEN", "ELECTRONIC"]}
    review = load_workbook(io.BytesIO(client.get(f"/api/extract/{job['id']}/files/review").content))
    assert review.sheetnames == ["Review", "Limits"]


def test_approve_shows_model_in_explorer_then_delete(monkeypatch):
    job = run_extraction(monkeypatch)
    approved = client.post(f"/api/extract/{job['id']}/approve")
    assert approved.json() == {"id": "TEST_DATA_ACT"}
    # Approving twice does not create a second model.
    assert client.post(f"/api/extract/{job['id']}/approve").json() == {"id": "TEST_DATA_ACT"}
    laws = client.get("/api/laws").json()
    assert [law["id"] for law in laws][:2] == ["FADP", "GDPR"]
    assert {"id": "TEST_DATA_ACT", "name": "Test Data Act", "custom": True} in laws

    model = client.get("/api/model", params={"law": "test_data_act"}).json()
    assert model["law"] == "TEST_DATA_ACT" and model["custom"] is True
    units = {u["id"]: u for u in model["units"]}
    assert units["TDA-3-1"]["form"] == ["WRITTEN", "ELECTRONIC"] and units["TDA-2-1"]["addressee"] == "CONTROLLER"
    assert {"source": "TDA-3-2", "target": "TDA-3-1", "relation": "exception_to"} in model["edges"]
    assert {"source": "TDA-3-1", "target": "TDA-4-1", "relation": "sanctioned_by"} in model["edges"]
    assert len(model["edges"]) == len(ANSWER["relations"])
    # Every code a unit uses has a label, and levels follow the level structure.
    assert list(model["labels"]["levels"]) == [lvl["level"] for lvl in model["levels"]]
    assert {"FACT", "RISK", "REQUIREMENT"} <= set(model["labels"]["concepts"])
    assert model["labels"]["concepts"]["FACT"]["meaning"]
    assert {"CORE", "CONDITION", "EXCEPTION", "CONSEQUENCE"} <= set(model["labels"]["layers"])
    assert "Provisions covered" in model["labels"]["scope"]

    folder = extract.CUSTOM_DIR / "TEST_DATA_ACT"
    assert {p.name for p in folder.iterdir()} >= {"units.yaml", "labels.yaml", "meta.json", "TDA_units_v1.xlsx", "TDA_units_v1.yaml", "TDA_review_v1.xlsx"}

    # A second model with the same name gets its own ID.
    second = run_extraction(monkeypatch)
    assert client.post(f"/api/extract/{second['id']}/approve").json() == {"id": "TEST_DATA_ACT_2"}

    assert client.delete("/api/models/FADP").status_code == 400
    assert client.delete("/api/models/TEST_DATA_ACT").json() == {"ok": True}
    assert client.get("/api/model", params={"law": "TEST_DATA_ACT"}).status_code == 404


def test_checks_flag_and_approval_repairs(monkeypatch):
    answer = copy.deepcopy(ANSWER)
    answer["units"].append(dict(answer["units"][0]))          # duplicate ID
    answer["relations"].append({"from": "TDA-2-1", "relation": "LIMITS", "to": "TDA-9-9"})  # dangling
    job = run_extraction(monkeypatch, answer)
    messages = " ".join(p["message"] for p in job["problems"])
    assert "TDA-1-1 appears more than once" in messages and "TDA-9-9 is not a unit" in messages
    assert any(row[4] == "ERROR" for row in job["review_sheets"]["Review"]["rows"])
    model_id = client.post(f"/api/extract/{job['id']}/approve").json()["id"]
    model = client.get("/api/model", params={"law": model_id}).json()
    assert len(model["units"]) == 6
    assert all(e["target"] != "TDA-9-9" for e in model["edges"])


def test_claude_error_is_shown(monkeypatch):
    job = run_extraction(monkeypatch, error="No Claude API key found.")
    assert job["status"] == "error" and job["error"] == "No Claude API key found."
    assert client.post(f"/api/extract/{job['id']}/approve").status_code == 409


def test_draft_survives_restart_and_discard(monkeypatch):
    job = run_extraction(monkeypatch)
    extract._jobs.clear()  # as after a server restart
    reloaded = client.get(f"/api/extract/{job['id']}").json()
    assert reloaded["status"] == "done" and reloaded["counts"] == job["counts"]
    assert client.delete(f"/api/extract/{job['id']}").json() == {"ok": True}
    assert client.get(f"/api/extract/{job['id']}").status_code == 404
    assert client.get("/api/extract/../../etc").status_code == 404


def test_request_content_and_settings(tmp_path, monkeypatch):
    pdf = claude_client.user_content(claude_client.Source("My law", "Scope: arts 1-3", "law.pdf", b"%PDF-1.4", "application/pdf"))
    assert pdf[0]["type"] == "document" and pdf[0]["source"]["media_type"] == "application/pdf"
    assert "My law" in pdf[-1]["text"] and "Scope: arts 1-3" in pdf[-1]["text"]
    text = claude_client.user_content(claude_client.Source("My law", "", "law.txt", "Art. 1 ü".encode(), "text/plain"))
    assert text[0]["source"] == {"type": "text", "media_type": "text/plain", "data": "Art. 1 ü"}
    with pytest.raises(claude_client.ExtractionError):
        claude_client.user_content(claude_client.Source("x", "", "law.bin", b"\xff\xfe\x00", "application/octet-stream"))
    assert "How this application uses the prompt" in claude_client.system_prompt()
    assert "## Concept" in claude_client.system_prompt() or "### Concept" in claude_client.system_prompt()

    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=\n")
    monkeypatch.setattr(claude_client, "ENV_FILE", env)
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path / "no-ant-profile"))
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    for var in ("ANTHROPIC_API_KEY", "EXTRACT_MODEL", "EXTRACT_EFFORT", "EXTRACT_MAX_TOKENS"):
        monkeypatch.delenv(var, raising=False)
    assert client.get("/api/extract/config").json()["has_key"] is False
    env.write_text("ANTHROPIC_API_KEY=sk-ant-test\nEXTRACT_MODEL=claude-sonnet-5-5\n")
    config = client.get("/api/extract/config").json()
    assert config == {"model": "claude-sonnet-5-5", "has_key": True, "credentials": "API key in .env", "effort": "high"}
    env.write_text("ANTHROPIC_API_KEY=\n")
    (tmp_path / "no-ant-profile" / "credentials").mkdir(parents=True)
    (tmp_path / "no-ant-profile" / "credentials" / "default.json").write_text("{}")
    assert client.get("/api/extract/config").json()["credentials"] == "ant auth login"


def test_incomplete_rows_are_left_out():
    answer = copy.deepcopy(ANSWER)
    answer["units"].append({**ANSWER["units"][0], "id": " "})
    answer["relations"].append({"from": "TDA-2-1", "relation": "LIMITS", "to": ""})
    draft = extract.build_draft(answer)
    assert draft["counts"]["units"] == 6 and draft["counts"]["relations"] == 5 and draft["problems"] == []


def test_article_of():
    assert builder.article_of("LAW-13-2-a", "LAW") == "LAW-13"
    assert builder.article_of("FACT-33-1", "LAW") == "LAW-33"
