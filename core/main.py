import os
import sys
import asyncio
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Depends
from fastapi.responses import FileResponse, Response

from core.config import BASE_DIR, BOT_NAME, BUILD, CORE_HOST, CORE_PORT
from core.log_buffer import install_log_capture
from core.database import init_db
from core.llm import llm_provider
from core.memory_worker import start_memory_worker, stop_memory_worker

install_log_capture()
from core.scheduler import start_scheduler, stop_scheduler
from core.mqtt_service import mqtt_manager
from core.adapter_manager import adapter_manager
from core.security import verify_dashboard_network_access
from core.api.routes import router
from core.api.mobile_routes import mobile_router
from core.api.dashboard_routes import dashboard_router, finance_api_router, schedule_api_router

# aiomqtt requires SelectorEventLoop on Windows (ProactorEventLoop lacks add_reader)
if sys.platform == "win32" and hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

_lock_file = None


def acquire_instance_lock():
    """Prevent concurrent core instances on both Windows (msvcrt) and POSIX (fcntl)."""
    global _lock_file
    lock_path = os.path.join(BASE_DIR, "myprivatebot.lock")
    _lock_file = open(lock_path, "a+")
    try:
        if sys.platform == "win32":
            import msvcrt
            _lock_file.seek(0)
            msvcrt.locking(_lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _lock_file.seek(0)
        _lock_file.truncate()
        _lock_file.write(str(os.getpid()))
        _lock_file.flush()
    except OSError:
        _lock_file.close()
        _lock_file = None
        print(f"CRITICAL: Another {BOT_NAME} instance is already running! Stop it before starting a new one.")
        raise SystemExit(1)


def release_instance_lock():
    global _lock_file
    lock_file = _lock_file
    _lock_file = None
    if not lock_file:
        return
    try:
        if sys.platform == "win32":
            import msvcrt
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_file, fcntl.LOCK_UN)
    except Exception:
        pass
    finally:
        try:
            lock_file.close()
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    lock_acquired = False
    scheduler_started = False
    worker_started = False
    mqtt_started = False

    try:
        acquire_instance_lock()
        lock_acquired = True

        print(f"\n=== {BOT_NAME.upper()} CORE (FastAPI + Web Control Plane + IoT) ONLINE | Build: {BUILD} ===")
        await init_db()
        await llm_provider.sync_from_db()

        await start_scheduler()
        scheduler_started = True

        await start_memory_worker()
        worker_started = True

        await mqtt_manager.start()
        mqtt_started = True

        adapter_manager.start_enabled()

        yield

    finally:
        print(f"\n=== {BOT_NAME.upper()} CORE SHUTTING DOWN ===")
        try:
            adapter_manager.stop_all()
        except Exception as exc:
            print("[SHUTDOWN ERROR] Adapters:", type(exc).__name__)
        if worker_started:
            try:
                await stop_memory_worker()
            except Exception as exc:
                print("[SHUTDOWN ERROR] Memory worker:", type(exc).__name__)
        if mqtt_started:
            try:
                await mqtt_manager.stop()
            except Exception as exc:
                print("[SHUTDOWN ERROR] MQTT:", type(exc).__name__)
        if scheduler_started:
            try:
                stop_scheduler()
            except Exception as exc:
                print("[SHUTDOWN ERROR] Scheduler:", type(exc).__name__)
        if lock_acquired:
            release_instance_lock()


app = FastAPI(title=f"{BOT_NAME} Core", version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path in ("/", "/chat", "/manifest.json") or request.url.path.startswith("/v1/dashboard"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'self';"
        )
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


app.include_router(router)
app.include_router(mobile_router)
app.include_router(dashboard_router)
app.include_router(schedule_api_router)
app.include_router(finance_api_router)


@app.get("/", dependencies=[Depends(verify_dashboard_network_access)])
async def serve_dashboard():
    return FileResponse(os.path.join(BASE_DIR, "web", "index.html"))


@app.get("/chat", dependencies=[Depends(verify_dashboard_network_access)])
async def serve_focus_chat():
    return FileResponse(os.path.join(BASE_DIR, "web", "chat.html"))


@app.get("/manifest.json")
async def serve_manifest():
    return FileResponse(os.path.join(BASE_DIR, "web", "manifest.json"), media_type="application/manifest+json")


@app.get("/icon.svg")
async def serve_icon():
    return FileResponse(os.path.join(BASE_DIR, "web", "icon.svg"), media_type="image/svg+xml")


@app.get("/user-custom.css")
async def serve_user_custom_css():
    custom_path = os.path.join(BASE_DIR, "user_custom", "custom.css")
    if os.path.isfile(custom_path):
        return FileResponse(custom_path, media_type="text/css")
    return Response(content="/* Add personal overrides in user_custom/custom.css */\n", media_type="text/css")


if __name__ == "__main__":
    uvicorn.run(app, host=CORE_HOST, port=CORE_PORT, reload=False, loop="asyncio")
