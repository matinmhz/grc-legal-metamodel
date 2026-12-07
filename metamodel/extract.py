"""Extract Compliance Units: run Claude in the background, show a draft, approve it.

A run can take many minutes, so POST /api/extract starts a job and the page polls
GET /api/extract/{job}. Drafts are written to data/custom/.drafts/<job>/ so a page
reload or a server restart does not lose a finished result. Approving copies the
files to data/custom/<ID>/, where the explorer lists them as a model.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from . import builder, claude_client

ROOT = Path(__file__).resolve().parent.parent
CUSTOM_DIR = ROOT / "data" / "custom"
RESERVED_IDS = {"FADP", "GDPR"}
MAX_UPLOAD = 32 * 1024 * 1024
JOB_ID = re.compile(r"^[0-9a-f]{32}$")
MODEL_ID = re.compile(r"^[A-Z0-9_]{1,60}$")

router = APIRouter()
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def drafts_dir() -> Path:
    return CUSTOM_DIR / ".drafts"


def model_id_for(name: str) -> str:
    """A URL-safe, unique model ID from the name: 'Swiss AI Act' -> SWISS_AI_ACT."""
    base = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")[:50] or "MODEL"
    candidate, n = base, 2
    while candidate in RESERVED_IDS or (CUSTOM_DIR / candidate).exists():
        candidate, n = f"{base}_{n}", n + 1
    return candidate


# ---- Saved models (read by app.py) ---------------------------------------

def custom_models() -> list[dict]:
    """Approved models, newest first: {"id", "name", "units", "labels", ...}."""
    models = []
    if not CUSTOM_DIR.is_dir():
        return models
    for meta_file in CUSTOM_DIR.glob("*/meta.json"):
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        folder = meta_file.parent
        if not MODEL_ID.match(folder.name) or folder.name in RESERVED_IDS:
            continue
        models.append({**meta, "id": folder.name, "units": folder / "units.yaml",
                       "labels": folder / "labels.yaml", "custom": True})
    return sorted(models, key=lambda m: m.get("created", ""), reverse=True)


# ---- Jobs ----------------------------------------------------------------

def _save(job: dict) -> None:
    folder = drafts_dir() / job["id"]
    folder.mkdir(parents=True, exist_ok=True)
    public = {k: v for k, v in job.items() if not k.startswith("_")}
    (folder / "job.json").write_text(json.dumps(public, ensure_ascii=False, indent=1), encoding="utf-8")


def _load(job_id: str) -> dict:
    if not JOB_ID.match(job_id):
        raise HTTPException(404, "Unknown extraction")
    with _lock:
        if job_id in _jobs:
            return _jobs[job_id]
    path = drafts_dir() / job_id / "job.json"
    if not path.is_file():
        raise HTTPException(404, "Unknown extraction")
    job = json.loads(path.read_text(encoding="utf-8"))
    if job["status"] == "running":
        # The server restarted during the run; the background work is gone.
        job.update(status="error", error="The server restarted while Claude was working. Start the extraction again.")
    with _lock:
        _jobs[job_id] = job
    return job


def build_draft(data: dict) -> dict:
    """Everything the page shows and the approval writes, from one data set."""
    data = builder.normalize(data)
    problems = builder.validate(data)
    return {
        "data": data,
        "problems": problems,
        "sheets": builder.sheets(data),
        "review_sheets": builder.review_sheets(data, problems),
        "counts": {"units": len(data["units"]), "relations": len(data["relations"]),
                   "attributes": len(data["attributes"]), "levels": len(data["levels"]),
                   "labels": len(data["labels"]), "overlaps": len(builder.overlaps(data))},
    }


def run_job(job: dict, source: claude_client.Source) -> None:
    def progress(chars):
        job["received_chars"] = chars
    try:
        data, info = claude_client.extract(source, on_progress=progress)
        job.update(build_draft(data))
        job.update(run=info, status="done", finished=time.time())
    except claude_client.ExtractionError as error:
        job.update(status="error", error=str(error), finished=time.time())
    except Exception as error:  # noqa: BLE001 - shown to the user, details in the log
        import logging
        logging.exception("Extraction failed")
        job.update(status="error", error=f"Unexpected error: {error}", finished=time.time())
    _save(job)


def start_job(name: str, text: str, file_name=None, file_bytes=None, file_type=None) -> dict:
    job = {"id": uuid.uuid4().hex, "name": name, "status": "running", "started": time.time(),
           "received_chars": 0, "model": claude_client.settings()["model"],
           "input": {"text_chars": len(text), "file": file_name}}
    source = claude_client.Source(name=name, text=text, file_name=file_name, file_bytes=file_bytes, file_type=file_type)
    with _lock:
        _jobs[job["id"]] = job
    _save(job)
    thread = threading.Thread(target=run_job, args=(job, source), daemon=True, name=f"extract-{job['id'][:8]}")
    job["_thread"] = thread
    thread.start()
    return job


def public(job: dict) -> dict:
    out = {k: v for k, v in job.items() if not k.startswith("_") and k != "data"}
    out["elapsed"] = round((job.get("finished") or time.time()) - job["started"])
    if job.get("data"):
        out["law"] = job["data"]["law"]
        out["reply"] = job["data"]["reply"]
    return out


# ---- Routes --------------------------------------------------------------

@router.get("/api/extract/config")
def extract_config():
    config = claude_client.settings()
    source = claude_client.credential_source(config)
    return {"model": config["model"], "has_key": source is not None, "credentials": source, "effort": config["effort"]}


@router.post("/api/extract")
async def extract_start(name: str = Form(...), text: str = Form(""), file: UploadFile | None = File(None)):
    name = name.strip()
    if not name:
        raise HTTPException(400, "Give the model a name.")
    file_bytes = await file.read(MAX_UPLOAD + 1) if file and file.filename else None
    if file_bytes is not None and len(file_bytes) > MAX_UPLOAD:
        raise HTTPException(413, "The file is larger than 32 MB.")
    if not text.strip() and not file_bytes:
        raise HTTPException(400, "Paste the legal text (or upload it) before extracting.")
    job = start_job(name, text, file.filename if file_bytes else None, file_bytes, file.content_type if file_bytes else None)
    return public(job)


@router.get("/api/extract/{job_id}")
def extract_status(job_id: str):
    return public(_load(job_id))


FILES = {
    "xlsx": ("units_v1.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "yaml": ("units_v1.yaml", "application/yaml"),
    "review": ("review_v1.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}


def file_content(job: dict, kind: str) -> bytes:
    if kind == "xlsx":
        return builder.workbook_bytes(job["sheets"])
    if kind == "review":
        return builder.workbook_bytes(job["review_sheets"])
    return builder.prompt_yaml(job["data"]).encode("utf-8")


@router.get("/api/extract/{job_id}/files/{kind}")
def extract_file(job_id: str, kind: str):
    job = _load(job_id)
    if kind not in FILES:
        raise HTTPException(404, "Unknown file")
    if job["status"] != "done":
        raise HTTPException(409, "The extraction is not finished.")
    suffix, media = FILES[kind]
    filename = f"{job['data']['law']['code']}_{suffix}"
    return Response(file_content(job, kind), media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/api/extract/{job_id}/approve")
def extract_approve(job_id: str):
    job = _load(job_id)
    if job["status"] != "done":
        raise HTTPException(409, "Only a finished extraction can be approved.")
    if job.get("approved_as"):
        return {"id": job["approved_as"]}
    if not job["data"]["units"]:
        raise HTTPException(400, "There are no units to save.")
    model_id = model_id_for(job["name"])
    folder = CUSTOM_DIR / model_id
    folder.mkdir(parents=True)
    data = job["data"]
    units_yaml, labels_yaml = builder.viewer_yaml(data)
    (folder / "units.yaml").write_text(units_yaml, encoding="utf-8")
    (folder / "labels.yaml").write_text(labels_yaml, encoding="utf-8")
    code = data["law"]["code"]
    for kind, (suffix, _) in FILES.items():
        (folder / f"{code}_{suffix}").write_bytes(file_content(job, kind))
    meta = {"name": job["name"], "code": code, "title": data["law"].get("title", ""),
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "model": job.get("run", {}).get("model", ""), "job": job_id}
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    job["approved_as"] = model_id
    _save(job)
    return {"id": model_id}


@router.delete("/api/extract/{job_id}")
def extract_discard(job_id: str):
    job = _load(job_id)
    if job["status"] == "running":
        raise HTTPException(409, "Claude is still working on this extraction.")
    with _lock:
        _jobs.pop(job_id, None)
    shutil.rmtree(drafts_dir() / job_id, ignore_errors=True)
    return {"ok": True}


@router.delete("/api/models/{model_id}")
def delete_model(model_id: str):
    model_id = model_id.upper()
    if model_id in RESERVED_IDS or not MODEL_ID.match(model_id):
        raise HTTPException(400, "Only models you created can be deleted.")
    folder = CUSTOM_DIR / model_id
    if not (folder / "meta.json").is_file():
        raise HTTPException(404, f"Unknown model: {model_id}")
    shutil.rmtree(folder)
    return {"ok": True}
