"""Loopback viewer and one-at-a-time local conversion session."""

from contextlib import asynccontextmanager
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from secrets import token_hex
import shutil
from threading import Lock, Thread

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from .model_setup import DEFAULT_MODEL
from .workflow import process
from .cast import RIGS, MODES, bake

VIEWER = Path(__file__).resolve().with_name("viewer")
EXPORTS = {
    "game.json",
    "root.glb",
    "inplace.glb",
    "cycle.glb",
    "loop.glb",
    "before.bvh",
    "before.glb",
    "motion.glb",
    "motion.bvh",
    "report.json",
    "track.json",
}
EXPORTS.update(
    f"{key}_{mode}.{ext}" for key in RIGS for mode in MODES for ext in ("glb", "json")
)
EXPORTS.add("cast.json")
TYPES = {".mov", ".mp4", ".mkv", ".webm", ".avi", ".json"}


def create_app(port=7864, model=DEFAULT_MODEL):
    jobs = {}
    busy = Lock()
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @asynccontextmanager
    async def lifespan(app):
        with TemporaryDirectory(prefix="stanceik-") as temp:
            app.state.root = Path(temp)
            yield
            with busy:
                jobs.clear()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local(request: Request, call_next):
        host = request.headers.get("host", "")
        if (
            host not in allowed
            or request.headers.get("origin", f"http://{host}") != f"http://{host}"
        ):
            return JSONResponse({"detail": "loopback"}, 403)
        if (
            request.method not in ("GET", "HEAD")
            and request.headers.get("x-stanceik") != "1"
        ):
            return JSONResponse({"detail": "client"}, 403)
        res = await call_next(request)
        res.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Cache-Control"] = "no-store"
        res.headers["Referrer-Policy"] = "no-referrer"
        return res

    @app.get("/api/config")
    def config():
        return {
            "studio": "StanceIK",
            "video": model.is_file()
            and all(find_spec(k) is not None for k in ("av", "mediapipe", "cv2")),
        }

    def work(key, source, out):
        try:

            def progress(stage):
                jobs[key] = {"stage": stage}

            process(source, out, model=model, progress=progress)
            try:
                bake(out)
            except (ValueError, IndexError, KeyError, ArithmeticError):
                pass  # An unsupported target does not invalidate a complete source take.
            progress("finished")
        except (ImportError, FileNotFoundError):
            jobs[key] = {"stage": "error", "error": "errorModel"}
        except Exception:
            jobs[key] = {"stage": "error", "error": "errorInput"}
        finally:
            source.unlink(missing_ok=True)
            busy.release()

    @app.post("/api/jobs", status_code=202)
    async def ingest(request: Request):
        ext = Path("clip." + request.query_params.get("type", "").lower()).suffix
        if ext not in TYPES:
            raise HTTPException(415, "errorInput")
        if ext != ".json" and not config()["video"]:
            raise HTTPException(422, "errorModel")
        limit = 32_000_000 if ext == ".json" else (512 << 20)
        size = request.headers.get("content-length", "")
        if size and (not size.isdecimal() or len(size) > 10 or int(size) > limit):
            raise HTTPException(413, "errorInput")
        if not busy.acquire(False):
            raise HTTPException(409, "busy")
        key = token_hex(16)
        source = app.state.root / (key + ext)
        try:
            total = 0
            with source.open("xb") as f:
                async for piece in request.stream():
                    total += len(piece)
                    if total > limit:
                        raise HTTPException(413, "errorInput")
                    f.write(piece)
            if not total:
                raise HTTPException(400, "errorInput")
            while len(jobs) >= 6:
                stale = next(iter(jobs))
                jobs.pop(stale)
                shutil.rmtree(app.state.root / stale, ignore_errors=True)
            jobs[key] = {"stage": "working"}
            Thread(
                target=work, args=(key, source, app.state.root / key), daemon=True
            ).start()
        except BaseException:
            source.unlink(missing_ok=True)
            jobs.pop(key, None)
            busy.release()
            raise
        return {"id": key}

    @app.get("/api/jobs/{key}")
    def status(key: str):
        if key not in jobs:
            raise HTTPException(404)
        return jobs[key]

    @app.get("/api/jobs/{key}/{name}")
    def artifact(key: str, name: str):
        if name not in EXPORTS or status(key)["stage"] != "finished":
            raise HTTPException(404)
        file = app.state.root / key / name
        if not file.is_file():
            raise HTTPException(404)
        return FileResponse(file)

    app.mount("/", StaticFiles(directory=VIEWER, html=True))
    return app


def serve(port=7864):
    import uvicorn

    uvicorn.run(
        create_app(port),
        host="127.0.0.1",
        port=port,
        proxy_headers=False,
        access_log=False,
    )
