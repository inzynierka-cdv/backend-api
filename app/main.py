from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.calls.router import router as calls_router
from app.companies.router import router as companies_router
from app.core.config import settings
from app.preferences.router import router as preferences_router
from app.shortlist.router import router as shortlist_router
from app.users.router import router as users_router


app = FastAPI(title=settings.app_name)

app.include_router(companies_router)
app.include_router(calls_router)
app.include_router(preferences_router)
app.include_router(shortlist_router)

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
