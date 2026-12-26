import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.idempotency import Replay, replay_response
from app.api.pagination import NEXT_CURSOR
from app.api.router import api_router
from app.core.ai.errors import AIError
from app.core.config import get_settings
from app.core.middleware import (
    CrossOriginMiddleware,
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.secrets import init_secret_manager
from app.core.telemetry import setup_error_reports, setup_traces

settings = get_settings()

# Initialize secret manager at module load time
# In production, Vault is required. In development, falls back to env vars.
_deployment_env = os.getenv("DEPLOYMENT_ENV", "development")
_require_vault = _deployment_env == "production"
_vault_url = os.getenv("VAULT_ADDR")
_vault_token = os.getenv("VAULT_TOKEN")

init_secret_manager(
    vault_url=_vault_url,
    vault_token=_vault_token,
    env=_deployment_env,
    require_vault=_require_vault,
)


setup_error_reports()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.core.logging_config import setup_logging
    from app.core.metrics import start_sampler, stop_sampler

    from app.db.session import check_database_role

    setup_logging()
    check_database_role(_deployment_env)
    start_sampler()
    if settings.demo_enabled:
        # Next to the API, not before it: indexing calls a provider, and a slow
        # or failing provider must not keep the server down.
        from scripts.seed_public_demo import seed_in_background

        seed_in_background()
    yield
    stop_sampler()


app = FastAPI(
    title=settings.app_name,
    description="AI Knowledge Infrastructure Platform",
    version="0.4.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.expose_docs else None,
    redoc_url="/redoc" if settings.expose_docs else None,
    openapi_url="/openapi.json" if settings.expose_docs else None,
)

# Security: Request size limit (10 MB)
app.add_middleware(RequestSizeLimitMiddleware, max_size=10 * 1024 * 1024)

# Security: Security headers (CSP, HSTS, etc.)
app.add_middleware(SecurityHeadersMiddleware)

# Metrics (/metrics + request metrics middleware)
from app.core.metrics import setup_metrics
setup_metrics(app)

# CORS
app.add_middleware(
    CrossOriginMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # The dashboard ends its session only when this header comes with a 401.
    expose_headers=[NEXT_CURSOR, "WWW-Authenticate"],
)

# Last, so that it is around all the others and their log lines carry its id.
from app.core.tracing import setup_tracing
setup_tracing(app)

# Routers
app.include_router(api_router)


app.add_exception_handler(Replay, replay_response)


@app.exception_handler(AIError)
async def no_answer(_request: Request, exc: AIError):
    return JSONResponse(
        {"detail": str(exc), "code": exc.code},
        status_code=503,
        headers={"Retry-After": str(exc.retry_after)},
    )


setup_traces("scout-api", app)


# Health
@app.get("/health")
async def health_check():
    return {"status": "ok", "service": "scout-api", "version": "0.4.0"}


@app.get("/health/ready")
def readiness_check():
    """503 when a required dependency is down, so load balancers skip this replica."""
    from app.core.health import readiness

    status_code, body = readiness()
    return JSONResponse(body, status_code=status_code)
