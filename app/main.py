from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.migrate import upgrade_db
from app.routes import api, dashboard, day, log, settings, snooze
from app.seed import seed_defaults
from app.services import ValidationError
from app.web import HERE, templates


@asynccontextmanager
async def lifespan(_app: FastAPI):
    engine = get_engine()
    upgrade_db(engine)
    with Session(engine) as session:
        seed_defaults(session)
    scheduler = None
    if get_settings().reminders_enabled:
        from app.scheduler import start_scheduler

        scheduler = start_scheduler()
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)


def create_app() -> FastAPI:
    app = FastAPI(title="fifteen-minutes", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.include_router(log.router)
    app.include_router(day.router)
    app.include_router(dashboard.router)
    app.include_router(settings.router)
    app.include_router(snooze.router)
    app.include_router(api.router)

    @app.exception_handler(ValidationError)
    async def validation_error(request: Request, exc: ValidationError):
        return templates.TemplateResponse(
            request, "error.html", {"message": str(exc)}, status_code=400
        )

    @app.get("/", include_in_schema=False)
    def index():
        return RedirectResponse("/log")

    return app


app = create_app()
