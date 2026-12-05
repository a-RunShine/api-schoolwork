"""FastAPI application exposing the DepPulse scan, compare, and export API."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from deppulse.clients.github import GitHubEnrichmentClient
from deppulse.clients.mapping import PackageMapperClient
from deppulse.manifests import ManifestParseError
from deppulse.models import (
    Ecosystem,
    HealthCheckResponse,
    ManifestScanResult,
    ManifestScanSummary,
    PackageCompareResponse,
    QuotaStatus,
    RepoDetailResponse,
)
from deppulse.service import DepPulseService
from deppulse.storage import DepPulseStore
from deppulse.utils import default_now

APP_VERSION = "0.1.0"

STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_FILE = STATIC_DIR / "index.html"

_REPO_NOT_FOUND = "repo_not_found"
_REPO_NOT_FOUND_MESSAGE = "Repository {database_id} is not cached."
_SCAN_NOT_FOUND = "scan_not_found"
_SCAN_NOT_FOUND_MESSAGE = "Scan {scan_id} is not stored."
_INVALID_MANIFEST = "invalid_manifest"
_INVALID_PACKAGES = "invalid_packages"

_DEFAULT_TIMEOUT_SECONDS = 20.0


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


def _build_service(
    store: DepPulseStore,
    client: httpx.AsyncClient,
    token: str | None,
    now_fn: Callable[[], datetime],
) -> DepPulseService:
    return DepPulseService(
        store,
        PackageMapperClient(client, now_fn=now_fn),
        GitHubEnrichmentClient(client, token=token, now_fn=now_fn),
        now_fn=now_fn,
    )


def _ensure_service(app: FastAPI) -> DepPulseService:
    """Return the app's service, creating the owned HTTP client on first use."""
    service = getattr(app.state, "service", None)
    if service is not None:
        return service

    client = app.state.http_client
    if client is None:
        client = httpx.AsyncClient(timeout=_DEFAULT_TIMEOUT_SECONDS)
        app.state.owned_client = client
        app.state.http_client = client

    service = _build_service(
        app.state.store, client, app.state.token, app.state.now_fn
    )
    app.state.service = service
    return service


def _track_quota(request: Request, quota: QuotaStatus | None) -> None:
    if quota is not None:
        request.app.state.last_quota = quota


def _invalid_manifest(message: str) -> HTTPException:
    return HTTPException(
        status_code=422, detail={"reason": _INVALID_MANIFEST, "message": message}
    )


def _parse_bool(value: object, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


async def _read_manifest_payload(request: Request) -> tuple[str, str | None, str | None, bool]:
    """Extract (content, manifest_type, filename, use_cache) from JSON or multipart."""
    content_type = request.headers.get("content-type", "").lower()
    if content_type.startswith("multipart/form-data") or content_type.startswith(
        "application/x-www-form-urlencoded"
    ):
        form = await request.form()
        upload = form.get("file")
        filename: str | None = None
        raw_content: object = form.get("content")
        if upload is not None and not isinstance(upload, str):
            filename = getattr(upload, "filename", None)
            raw_content = await upload.read()
        if isinstance(raw_content, bytes):
            content = raw_content.decode("utf-8", errors="replace")
        elif isinstance(raw_content, str):
            content = raw_content
        else:
            content = ""
        manifest_type = form.get("manifest_type")
        use_cache = _parse_bool(form.get("use_cache"), default=True)
        return (
            content,
            manifest_type if isinstance(manifest_type, str) and manifest_type else None,
            filename,
            use_cache,
        )

    try:
        body = await request.json()
    except Exception as exc:  # noqa: BLE001 - surfaced as a structured 422
        raise _invalid_manifest("Request body must be valid JSON.") from exc
    if not isinstance(body, dict):
        raise _invalid_manifest("Request body must be a JSON object.")
    content = body.get("content")
    if not isinstance(content, str):
        raise _invalid_manifest("'content' must be a string.")
    manifest_type = body.get("manifest_type")
    filename = body.get("filename")
    return (
        content,
        manifest_type if isinstance(manifest_type, str) and manifest_type else None,
        filename if isinstance(filename, str) and filename else None,
        _parse_bool(body.get("use_cache"), default=True),
    )


def create_app(
    db_path: str | Path | None = None,
    token: str | None = None,
    http_client: httpx.AsyncClient | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> FastAPI:
    """Create the DepPulse FastAPI app with an injected store, token, and HTTP client."""
    resolved_token = _resolve_token(token)
    clock = now_fn or default_now
    store = DepPulseStore(db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        _ensure_service(app)
        try:
            yield
        finally:
            owned: httpx.AsyncClient | None = app.state.owned_client
            if owned is not None:
                await owned.aclose()
            app.state.owned_client = None
            app.state.http_client = None
            app.state.service = None

    app = FastAPI(title="DepPulse", version=APP_VERSION, lifespan=lifespan)
    app.state.store = store
    app.state.token = resolved_token
    app.state.http_client = http_client
    app.state.owned_client = None
    app.state.now_fn = clock
    app.state.last_quota = _quota_status(resolved_token)
    app.state.service = (
        _build_service(store, http_client, resolved_token, clock)
        if http_client is not None
        else None
    )

    @app.get("/", include_in_schema=False)
    def console_index() -> Response:
        """Serve the single-file Web Console shell.

        The console is fully self-contained (inline CSS/JS, inline SVG icons) so it
        renders offline and never needs a CDN. It reads only public API routes and
        never receives the server-side GitHub credential.
        """
        if not INDEX_FILE.is_file():
            raise HTTPException(status_code=404, detail="console_not_built")
        return FileResponse(
            INDEX_FILE,
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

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

    @app.post("/api/analyze/manifest", response_model=ManifestScanResult)
    async def analyze_manifest(request: Request) -> ManifestScanResult:
        content, manifest_type, filename, use_cache = await _read_manifest_payload(request)
        if not content.strip():
            raise _invalid_manifest("Manifest content is empty.")

        current = _ensure_service(request.app)
        try:
            result = await current.analyze_manifest(
                content,
                manifest_type=manifest_type,
                filename=filename,
                use_cache=use_cache,
            )
        except ManifestParseError as exc:
            raise _invalid_manifest(str(exc)) from exc

        _track_quota(request, result.quota)
        return result

    @app.get("/api/scans", response_model=list[ManifestScanSummary])
    def list_scans(request: Request, limit: int = Query(default=20, ge=1, le=200)):
        current_store: DepPulseStore = request.app.state.store
        return current_store.list_scans(limit=limit)

    @app.get("/api/scans/{scan_id}", response_model=ManifestScanResult)
    def get_scan(scan_id: str, request: Request) -> ManifestScanResult:
        current_store: DepPulseStore = request.app.state.store
        result = current_store.get_scan(scan_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "reason": _SCAN_NOT_FOUND,
                    "message": _SCAN_NOT_FOUND_MESSAGE.format(scan_id=scan_id),
                },
            )
        return result

    @app.get("/api/scans/{scan_id}/export")
    def export_scan(
        scan_id: str,
        request: Request,
        format: Literal["json", "markdown"] = "json",
    ) -> Response:
        current_store: DepPulseStore = request.app.state.store
        result = current_store.get_scan(scan_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "reason": _SCAN_NOT_FOUND,
                    "message": _SCAN_NOT_FOUND_MESSAGE.format(scan_id=scan_id),
                },
            )

        filename = f"deppulse-scan-{scan_id}"
        if format == "markdown":
            body = _ensure_service(request.app).render_scan_markdown(result)
            return Response(
                content=body,
                media_type="text/markdown; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}.md"'
                },
            )

        return Response(
            content=result.model_dump_json(),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}.json"'},
        )

    @app.get("/api/packages/compare", response_model=PackageCompareResponse)
    async def compare_packages(
        request: Request,
        ecosystem: Annotated[Ecosystem, Query()],
        packages: Annotated[list[str], Query()] = (),
        use_cache: bool = Query(default=True),
    ) -> PackageCompareResponse:
        names: list[str] = []
        for value in packages or []:
            names.extend(part for part in value.split(",") if part.strip())

        current = _ensure_service(request.app)
        try:
            result = await current.compare_packages(
                ecosystem, names, use_cache=use_cache
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"reason": _INVALID_PACKAGES, "message": str(exc)},
            ) from exc

        _track_quota(request, result.quota)
        return result

    @app.get("/api/repos/{database_id}", response_model=RepoDetailResponse)
    async def get_repo(
        database_id: int,
        request: Request,
        refresh: bool = Query(default=False),
    ) -> RepoDetailResponse:
        detail = await _ensure_service(request.app).inspect_repo(
            database_id, refresh=refresh
        )
        if detail is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "reason": _REPO_NOT_FOUND,
                    "message": _REPO_NOT_FOUND_MESSAGE.format(database_id=database_id),
                },
            )
        _track_quota(request, detail.quota)
        return detail

    @app.get("/api/quota", response_model=QuotaStatus)
    def get_quota(request: Request) -> QuotaStatus:
        return request.app.state.last_quota

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    return app


app = create_app()
