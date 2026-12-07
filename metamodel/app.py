"""Serve the repository YAML as data; its text is never executed."""

from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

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


def load(path: Path):
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/laws")
def laws():
    return [{"id": key, "name": law["name"]} for key, law in LAWS.items()]


@app.get("/api/model")
def model(law: str = "FADP"):
    law = law.upper()
    if law not in LAWS:
        raise HTTPException(status_code=404, detail=f"Unknown law: {law}")
    # Read on request so edits to the YAML are visible on browser refresh.
    data = load(LAWS[law]["units"])
    labels = load(LAWS[law]["labels"])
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
        "name": LAWS[law]["name"],
        "labels": labels,
        "edges": edges,
        "relation_types": relations,
    }
