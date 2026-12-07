import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from . import models  # noqa: F401  (register tables)
from .config import AUTO_SEED, CORS_ORIGINS, STATIC_DIR
from .actor import ActorMiddleware
from .db import ensure_schema, engine
from .routers import crud, rosters
from .seed import seed


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_schema()
    if AUTO_SEED:
        with Session(engine) as s:
            seed(s)
    yield


app = FastAPI(title="Smart Roster Management API", version="1.0.0", lifespan=lifespan)
app.add_middleware(ActorMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])
app.include_router(crud.router)
app.include_router(rosters.router)

if STATIC_DIR and os.path.isdir(STATIC_DIR):
    app.mount("/assets", StaticFiles(directory=os.path.join(STATIC_DIR, "assets")), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        f = os.path.join(STATIC_DIR, full_path)
        return FileResponse(f if full_path and os.path.isfile(f) else os.path.join(STATIC_DIR, "index.html"))