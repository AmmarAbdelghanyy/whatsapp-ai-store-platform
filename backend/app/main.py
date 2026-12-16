"""API server entry point: uv run uvicorn app.main:app --reload"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import health
from app.core.db import get_database


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await get_database().dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="WhatsApp AI Store Platform", version="0.1.0", lifespan=lifespan)
    app.include_router(health.router)
    return app


app = create_app()
