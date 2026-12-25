import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from uuid import uuid4
import httpx
import yaml
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.exceptions import HTTPException
from app.integrations.calendar import ProductionCalendar
from app.routers import core, equipment
from app.services.auth import AuthService
from app.services.bookings import BookingError, BookingService
from app.services.equipment import EquipmentService
from app.services.resources import ResourceService
from app.settings import Settings

logger = logging.getLogger(__name__)

ERROR_STATUS = {
    "UNAUTHORIZED": 401, "FORBIDDEN": 403, "NOT_FOUND": 404,
    "INVALID_REQUEST": 400, "VALIDATION_ERROR": 422, "NON_WORKING_DAY": 422,
    "RESOURCE_INACTIVE": 409, "SLOT_TAKEN": 409, "BOOKING_LIMIT_REACHED": 409,
    "IDEMPOTENCY_MISMATCH": 409, "INVALID_STATE": 409,
    "EQUIPMENT_EXISTS": 409, "EQUIPMENT_ALREADY_ASSIGNED": 409,
}

async def expire_bookings(service, interval):
    while True:
        try:
            count = await service.expire()
        except Exception:
            logger.exception("Could not expire pending bookings")
            count = 0
        await asyncio.sleep(0 if count == 100 else interval)

@asynccontextmanager
async def lifespan(app):
    settings = Settings()
    key = settings.signing_key()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        app.state.auth = AuthService(sessions, key, settings.token_minutes)
        await app.state.auth.initialize()
        app.state.resources = ResourceService(sessions)
        app.state.equipment = EquipmentService(sessions)
        async with httpx.AsyncClient(
            base_url=settings.calendar_base_url.rstrip("/") + "/",
            trust_env=False,
            timeout=httpx.Timeout(connect=0.6, read=1.0, write=1.0, pool=0.6),
        ) as client:
            app.state.bookings = BookingService(sessions, ProductionCalendar(client))
            worker = asyncio.create_task(expire_bookings(app.state.bookings, settings.expiry_interval_seconds))
            try:
                yield
            finally:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker
    finally:
        await engine.dispose()

app = FastAPI(title="Meeting Room Booking API", lifespan=lifespan)

def openapi():
    if app.openapi_schema is None:
        schema = yaml.safe_load(Path("openapi.yaml").read_text(encoding="utf-8"))
        schema["servers"] = [{"url": "/api/v1"}]
        app.openapi_schema = schema
    return app.openapi_schema

app.openapi = openapi
app.include_router(core.router, prefix="/api/v1")
app.include_router(equipment.router, prefix="/api/v1")

@app.middleware("http")
async def request_id(request: Request, call_next):
    request.state.request_id = f"req_{uuid4().hex}"
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response

def error_response(request, status, code, message, details=None, headers=None):
    return JSONResponse(
        {"error": {
            "code": code, "message": message, "details": details or [],
            "request_id": request.state.request_id,
        }},
        status_code=status,
        headers=headers,
    )

@app.exception_handler(BookingError)
async def domain_error(request, error):
    details = []
    if error.field:
        details.append({"field": error.field, "issue": "business_rule", "message": str(error)})
    headers = {"WWW-Authenticate": "Bearer"} if error.code == "UNAUTHORIZED" else None
    return error_response(request, ERROR_STATUS[error.code], error.code, str(error), details, headers)

@app.exception_handler(RequestValidationError)
async def invalid_request(request, error):
    messages = {
        "missing": ("required", "Обязательное поле"),
        "greater_than_equal": ("minimum", "Значение меньше допустимого"),
        "less_than_equal": ("maximum", "Значение больше допустимого"),
        "literal_error": ("enum", "Недопустимое значение"),
    }
    details = []
    errors = error.errors()
    if any(item["type"] == "json_invalid" for item in errors):
        return error_response(request, 400, "INVALID_REQUEST", "Некорректный JSON")
    for item in errors:
        issue, message = messages.get(item["type"], ("format", "Недопустимый формат значения"))
        parts = item["loc"][1:]
        path = ""
        for part in parts:
            path += f"[{part}]" if isinstance(part, int) else f"{'.' if path else ''}{part}"
        details.append({"field": path, "issue": issue, "message": message})
    return error_response(request, 422, "VALIDATION_ERROR", "Некорректные данные запроса", details)

@app.exception_handler(HTTPException)
async def http_error(request, error):
    code = "NOT_FOUND" if error.status_code == 404 else "INVALID_REQUEST"
    return error_response(request, error.status_code, code, "Запрос отклонён", headers=error.headers)

@app.exception_handler(Exception)
async def internal_error(request, error):
    logger.error("Request %s failed", request.state.request_id, exc_info=error)
    return error_response(request, 500, "INTERNAL_ERROR", "Внутренняя ошибка сервиса")