"""Serve the repository YAML as data; its text is never executed."""

from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import extract

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
DATA_DIR = ROOT / "data"
# Each law pairs its units file with the labels file that explains its codes.
LAWS = {
    "FADP": {
        "name": "FADP / DSG and OPDo",
        "units": DATA_DIR / "FADP_units_v26.yaml",
        "labels": DATA_DIR / "FADP_labels_v3.yaml",
    },
    "GDPR": {
        "name": "GDPR, Regulation (EU) 2016/679",
        "units": DATA_DIR / "GDPR_units_v6.yaml",
        "labels": DATA_DIR / "GDPR_labels_v3.yaml",
    },
}

app = FastAPI(title="GRC Legal Metamodel")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.include_router(extract.router)


def all_laws() -> dict:
    """Built-in laws first, then the models approved in Extract Compliance Units."""
    return {**LAWS, **{model["id"]: model for model in extract.custom_models()}}


def load(path: Path):
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/extract")
def extract_page():
    return FileResponse(STATIC / "extract.html")


@app.get("/api/laws")
def laws():
    return [{"id": key, "name": law["name"], "custom": law.get("custom", False)} for key, law in all_laws().items()]


@app.get("/api/model")
def model(law: str = "FADP"):
    law = law.upper()
    sources = all_laws()
    if law not in sources:
        raise HTTPException(status_code=404, detail=f"Unknown law: {law}")
    # Read on request so edits to the YAML are visible on browser refresh.
    data = load(sources[law]["units"])
    labels = load(sources[law]["labels"])
    # Relation fields are the labels' relation codes; "Gate" is not a unit field.
    relations = [key.lower() for key in labels.get("relations", {}) if key != "Gate"]
    edges = [
        {"source": unit["id"], "target": target, "relation": relation}
        for unit in data["units"]
        for relation in relations
        for target in unit.get(relation, [])
    ]
    return {
        **data,
        "law": law,
        "name": sources[law]["name"],
        "custom": sources[law].get("custom", False),
        "labels": labels,
        "edges": edges,
        "relation_types": relations,
    }
