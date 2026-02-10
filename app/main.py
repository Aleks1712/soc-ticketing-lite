from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from app.db.database import Base, engine
from app.api.routes import router as tickets_router

def create_app() -> FastAPI:
    app = FastAPI(
        title="SOC Ticketing Lite",
        version="0.1.0",
        description="Lightweight ticket system for SOC/IR workflow (FastAPI + SQLite)."
    )

    @app.get("/")
    def root():
        # Nice default UX: send people straight to the interactive docs.
        return RedirectResponse(url="/docs")

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    Base.metadata.create_all(bind=engine)
    app.include_router(tickets_router)
    return app

app = create_app()
