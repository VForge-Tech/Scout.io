import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.middleware import RequestSizeLimitMiddleware, SecurityHeadersMiddleware
from app.core.rate_limit import limiter
from app.core.secrets import init_secret_manager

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.core.logging_config import setup_logging
    from app.core.metrics import start_sampler, stop_sampler

    from app.db.session import check_database_role

    setup_logging()
    check_database_role(_deployment_env)
    start_sampler()
    yield
    stop_sampler()


app = FastAPI(
    title=settings.app_name,
    description="AI Knowledge Infrastructure Platform",
    version="0.4.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# Rate limiting
from slowapi import Limiter
from slowapi.util import get_remote_address

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# Security: Request size limit (10 MB)
app.add_middleware(RequestSizeLimitMiddleware, max_size=10 * 1024 * 1024)

# Security: Security headers (CSP, HSTS, etc.)
app.add_middleware(SecurityHeadersMiddleware)

# Tracing
from app.core.tracing import setup_tracing
setup_tracing(app)

# Metrics (/metrics + request metrics middleware)
from app.core.metrics import setup_metrics
setup_metrics(app)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routers
app.include_router(api_router)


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
