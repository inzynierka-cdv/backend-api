import logging
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.calls.repository import CallSourceUnavailable

from app.calls.router import router as calls_router
from app.companies.router import router as companies_router
from app.core.config import settings
from app.dictionaries.router import router as dictionaries_router
from app.preferences.router import router as preferences_router
from app.shortlist.router import router as shortlist_router
from app.suggest.router import router as suggest_router
from app.users.router import router as users_router


# Bez tego wpisy INFO z loggerow aplikacji (routery) znikaja, a WARNING+ idzie bez czasu i nazwy loggera: uvicorn
# konfiguruje tylko swoje loggery. Logi ida na stdout kontenera, a z niego do Cloud Logging (sterownik gcplogs w repo deploy).
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

app = FastAPI(title=settings.app_name)
logger = logging.getLogger(__name__)


@app.exception_handler(CallSourceUnavailable)
def call_source_unavailable(request: Request, error: CallSourceUnavailable) -> JSONResponse:
    logger.warning("Call source unavailable: %s", error)
    return JSONResponse(status_code=503, content={"detail": "Nie udało się odczytać naborów"})

app.include_router(companies_router)
app.include_router(calls_router)
app.include_router(preferences_router)
app.include_router(shortlist_router)
app.include_router(dictionaries_router)
app.include_router(suggest_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)

app.include_router(users_router)


@app.get("/health")
def health():
    return {"status": "ok"}
