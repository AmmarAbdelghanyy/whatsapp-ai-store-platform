"""Health checks used by Docker and the reverse proxy."""

from fastapi import APIRouter, HTTPException

from app.core.db import get_database

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    """The process is running."""
    return {"status": "ok"}


@router.get("/ready")
async def ready() -> dict[str, str]:
    """The process can reach the database."""
    try:
        await get_database().ping()
    except Exception as exc:  # any connection failure means not ready
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return {"status": "ok"}
