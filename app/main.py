"""DeliverIQ FastAPI Application Entrypoint."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database import SessionLocal, init_db
from app.ml_service import ml_service
from app.routers import (
    alerts,
    analytics,
    auth,
    integrations,
    models_router,
    orders,
    restaurants,
    riders,
    rules,
    simulator,
)
from app.services.seed import seed_database
from app.services.worker import start_background_worker, worker_state

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    ml_service.load()
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()

    worker_task = None
    if settings.WORKER_ENABLED:
        worker_task = asyncio.create_task(start_background_worker())
    try:
        yield
    finally:
        worker_state["running"] = False
        if worker_task:
            worker_task.cancel()
            try:
                await worker_task
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title="DeliverIQ API",
    description=(
        "AI-Powered Food Delivery Intelligence & Operations Platform. "
        "Predicts delivery ETAs, detects delay risk, recommends optimal riders, "
        "triggers idempotent automated alerts, and integrates with restaurant POS systems."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register API routers
app.include_router(auth.router)
app.include_router(restaurants.router)
app.include_router(orders.router)
app.include_router(riders.router)
app.include_router(alerts.router)
app.include_router(rules.router)
app.include_router(analytics.router)
app.include_router(integrations.router)
app.include_router(models_router.router)
app.include_router(simulator.router)


@app.get("/api/health", tags=["Health"])
def health_check():
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "database": "sqlite" if settings.is_sqlite else "postgresql",
        "ml_loaded": ml_service.loaded,
        "active_model": ml_service.active_version,
        "worker_running": worker_state["running"],
        "worker_cycles": worker_state["cycles_completed"],
    }


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_spa():
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return {"message": "DeliverIQ API is running. Visit /docs for Swagger UI."}
