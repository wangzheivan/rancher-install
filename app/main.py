from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import BASE_DIR
from app.models import InstallationResponse, InstallPlan, RenderedPlan, UploadResponse
from app.services.installer import start_installation
from app.services.rendering import render_plan
from app.services.secrets import save_encrypted_upload
from app.services.storage import storage
from app.services.versioning import Cache, list_rancher_versions, list_rke2_versions


app = FastAPI(title="Rancher Install UI")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


def cache() -> Cache:
    return Cache(get=storage.get_cache, set=storage.set_cache)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse("index.html", {"request": request})


@app.get("/api/versions/rancher")
def api_rancher_versions(type: str = Query(default="prime", pattern="^(prime|prime-gc)$")) -> dict[str, list[str]]:
    return {"versions": list_rancher_versions(type, cache())}


@app.get("/api/versions/rke2")
def api_rke2_versions(rancher_version: str) -> dict:
    return list_rke2_versions(rancher_version, cache())


@app.post("/api/plans/preview", response_model=RenderedPlan)
async def api_preview(plan: InstallPlan) -> RenderedPlan:
    return render_plan(plan)


@app.post("/api/installations", response_model=InstallationResponse)
async def api_install(plan: InstallPlan) -> InstallationResponse:
    installation_id = start_installation(plan)
    return InstallationResponse(id=installation_id, status="queued")


@app.get("/api/installations/{installation_id}/events")
async def api_events(installation_id: int) -> StreamingResponse:
    if not storage.get_installation(installation_id):
        raise HTTPException(status_code=404, detail="installation not found")

    async def event_stream():
        last_id = 0
        while True:
            rows = storage.list_logs(installation_id, after_id=last_id)
            for row in rows:
                last_id = row["id"]
                payload = {
                    "id": row["id"],
                    "level": row["level"],
                    "message": row["message"],
                    "created_at": row["created_at"],
                }
                yield f"id: {last_id}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            install = storage.get_installation(installation_id)
            if install and install["status"] in {"succeeded", "failed"} and not rows:
                yield f"event: status\ndata: {install['status']}\n\n"
                break
            await asyncio.sleep(1)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/api/uploads/ssh-key", response_model=UploadResponse)
async def upload_ssh_key(file: UploadFile = File(...)) -> UploadResponse:
    content = await file.read()
    if not content.strip():
        raise HTTPException(status_code=400, detail="empty ssh key")
    upload_id = save_encrypted_upload(file.filename or "id_rsa", "ssh-key", content)
    return UploadResponse(id=upload_id, filename=file.filename or "id_rsa")


@app.post("/api/uploads/cert", response_model=UploadResponse)
async def upload_cert(file: UploadFile = File(...), kind: str = Query(pattern="^(cert|key)$")) -> UploadResponse:
    content = await file.read()
    if not content.strip():
        raise HTTPException(status_code=400, detail="empty certificate file")
    upload_id = save_encrypted_upload(file.filename or kind, kind, content)
    return UploadResponse(id=upload_id, filename=file.filename or kind)

