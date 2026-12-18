"""Mounts every module's router under /api/v1."""

from fastapi import APIRouter

from app.modules.catalog.router import router as catalog_router
from app.modules.identity.router import router as identity_router
from app.modules.shipping.router import router as shipping_router
from app.modules.stores.router import router as stores_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(identity_router)
api_router.include_router(stores_router)
api_router.include_router(catalog_router)
api_router.include_router(shipping_router)
