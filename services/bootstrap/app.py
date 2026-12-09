from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import redis.asyncio as redis
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from services.billing.api import router as billing_router
from services.billing.inventory_client import InventoryClient
from services.bootstrap.config import Settings, get_settings
from services.bootstrap.errors import AppError
from services.bootstrap.health import install_health_routes
from services.bootstrap.logging import configure_logging
from services.bootstrap.middleware_request_id import RequestIdMiddleware
from services.inventory.api.documents import document_router
from services.inventory.api.imports import import_router
from services.inventory.api.media import media_router
from services.inventory.api.stock import stock_router
from services.inventory.api.v1.routes import router as inventory_router
from services.inventory.application.catalog_api import CatalogApi, SqlCatalogApi
from services.inventory.application.process_import import process_import_job
from services.inventory.infrastructure.database.session import create_engine, create_session_factory
from services.inventory.infrastructure.media.cloudinary import (
    CloudinaryMediaStore,
    cloudinary_credentials,
)
from services.inventory.infrastructure.media.local_store import ImageStore, LocalMediaStore
from services.inventory.infrastructure.messaging.rabbit import RabbitUploadBroker
from services.inventory.infrastructure.messaging.redis_events import RedisUploadEvents

logger = logging.getLogger(__name__)


def _error_body(code: str, message: str, details: list[dict[str, str]] | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or []}}


async def _run_upload_worker(
    app: FastAPI,
    broker: RabbitUploadBroker,
    session_factory: async_sessionmaker[AsyncSession],
    store: LocalMediaStore,
    events: RedisUploadEvents,
) -> None:
    while True:
        try:
            await broker.connect()
            app.state.upload_publisher = broker
            logger.info("import queue connected")

            async def handle(job_id):
                async with session_factory() as session:
                    return await process_import_job(session, store, events, job_id)

            await broker.consume(handle)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("import queue disconnected: %s", exc)
            app.state.upload_publisher = None
            await asyncio.sleep(5)


def create_app(
    settings: Settings | None = None,
    *,
    catalog_api: CatalogApi | None = None,
    check_redis: Callable[[], Awaitable[None]] | None = None,
    check_database: Callable[[], Awaitable[None]] | None = None,
    start_worker: bool = True,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, "vyapaar-backend")

    engine = create_engine(settings.database_url)
    inventory_session_factory = create_session_factory(engine)
    billing_engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    billing_session_factory = async_sessionmaker(billing_engine, expire_on_commit=False)
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    store = LocalMediaStore(Path(settings.media_root))
    image_store: ImageStore = store
    credentials = cloudinary_credentials(settings)
    if credentials is not None:
        api_key, api_secret, cloud_name = credentials
        image_store = CloudinaryMediaStore(
            api_key,
            api_secret,
            cloud_name,
            settings.cloudinary_folder,
            store,
        )
        logger.info("product images upload to Cloudinary")

    broker = RabbitUploadBroker(settings.rabbitmq_url)
    worker_task: asyncio.Task | None = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal worker_task
        if start_worker:
            worker_task = asyncio.create_task(
                _run_upload_worker(
                    app,
                    broker,
                    inventory_session_factory,
                    store,
                    RedisUploadEvents(redis_client),
                )
            )
        if settings.dev_auth_mode:
            logger.info("dev auth mode enabled; tenant is injected by the server")
        yield
        if worker_task is not None:
            worker_task.cancel()
            with suppress(asyncio.CancelledError):
                await worker_task
        await redis_client.aclose()
        await engine.dispose()
        await billing_engine.dispose()

    app = FastAPI(title="Vyapaar API", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = billing_session_factory
    app.state.inventory_session_factory = inventory_session_factory
    app.state.catalog_api = catalog_api or SqlCatalogApi(inventory_session_factory)
    app.state.inventory = InventoryClient(inventory_session_factory)
    app.state.upload_publisher = None

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIdMiddleware)

    async def readiness() -> dict[str, str]:
        checks = {"redis": "ok", "database": "ok"}
        try:
            if check_redis is not None:
                await check_redis()
            else:
                await redis_client.ping()
        except Exception:
            logger.exception("redis readiness failed")
            checks["redis"] = "error"
        try:
            if check_database is not None:
                await check_database()
            else:
                from services.inventory.api.health import check_database as db_check

                await db_check(engine)
        except Exception:
            logger.exception("database readiness failed")
            checks["database"] = "error"
        return checks

    app.include_router(install_health_routes(readiness))
    app.include_router(inventory_router)
    app.include_router(billing_router)
    app.include_router(media_router(settings, inventory_session_factory, image_store))
    app.include_router(import_router(settings, inventory_session_factory, store, app))
    app.include_router(document_router(settings, inventory_session_factory))
    app.include_router(stock_router(settings, inventory_session_factory))

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        details = []
        for error in exc.errors():
            field = ".".join(str(part) for part in error["loc"] if part not in {"query", "body"})
            details.append({"field": field, "message": error["msg"]})
        return JSONResponse(
            status_code=422,
            content=_error_body("VALIDATION_ERROR", "Request validation failed", details),
        )

    @app.exception_handler(HTTPException)
    async def handle_http(_request: Request, exc: HTTPException) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body("HTTP_ERROR", message),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(_request: Request, _exc: Exception) -> JSONResponse:
        logger.exception("unhandled error")
        return JSONResponse(
            status_code=500,
            content=_error_body("INTERNAL_ERROR", "An unexpected error occurred"),
        )

    return app