"""FastAPI application skeleton for the DepPulse HTTP API."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request

from deppulse.models import (
    HealthCheckResponse,
    QuotaStatus,
    RepoDetailResponse,
)
from deppulse.scoring import evaluate_repo_health
from deppulse.storage import DepPulseStore

APP_VERSION = "0.1.0"

_REPO_NOT_FOUND = "repo_not_found"
_REPO_NOT_FOUND_MESSAGE = "Repository {database_id} is not cached."


def _resolve_token(token: str | None) -> str | None:
    """Resolve the GitHub credential strictly from the argument or server env."""
    if token:
        return token
    env_token = os.environ.get("GITHUB_TOKEN")
    return env_token or None


def _quota_status(token: str | None) -> QuotaStatus:
    """Build secret-free quota metadata for API responses."""
    return QuotaStatus(
        token_configured=bool(token),
        mode="authenticated" if token else "unauthenticated",
    )


def create_app(
    db_path: str | Path | None = None,
    token: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    """Create the DepPulse FastAPI app with an injected store, token, and HTTP client."""
    resolved_token = _resolve_token(token)
    store = DepPulseStore(db_path)

    app = FastAPI(title="DepPulse", version=APP_VERSION)
    app.state.store = store
    app.state.token = resolved_token
    app.state.http_client = http_client

    @app.get("/api/health", response_model=HealthCheckResponse)
    def health(request: Request) -> HealthCheckResponse:
        current_store: DepPulseStore = request.app.state.store
        if not current_store.health_check():
            raise HTTPException(status_code=503, detail="database_unavailable")
        return HealthCheckResponse(
            status="ok",
            version=APP_VERSION,
            database="ok",
            token_configured=bool(request.app.state.token),
        )

    @app.get("/api/repos/{database_id}", response_model=RepoDetailResponse)
    def get_repo(database_id: int, request: Request) -> RepoDetailResponse:
        current_store: DepPulseStore = request.app.state.store
        snapshot = current_store.get_repository(database_id)
        if snapshot is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "reason": _REPO_NOT_FOUND,
                    "message": _REPO_NOT_FOUND_MESSAGE.format(database_id=database_id),
                },
            )
        verdict = evaluate_repo_health(snapshot, assessed_at=datetime.now(UTC))
        cache_stale = not current_store.repository_is_fresh(snapshot)
        return RepoDetailResponse(
            repository=snapshot,
            verdict=verdict,
            cache_stale=cache_stale,
            quota=_quota_status(request.app.state.token),
        )

    @app.get("/api/quota", response_model=QuotaStatus)
    def get_quota(request: Request) -> QuotaStatus:
        return _quota_status(request.app.state.token)

    return app


app = create_app()
