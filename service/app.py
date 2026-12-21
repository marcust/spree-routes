"""Spree route-upload and static viewer service."""
from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from parser import MAX_UPLOAD_BYTES, RouteValidationError, detect_and_parse
from storage import (
    DuplicateSubmissionError,
    check_rate_limit,
    connect_db,
    init_db,
    list_pending_submissions,
    record_rate_limit,
    save_submission,
)
from templates import (
    render_plan_error,
    render_plan_trampoline,
    render_submit_form,
    render_success,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("spree-routes")

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,63}$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
ROUTE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
DEFAULT_CATALOGUE_URL = "https://routes.runspree.app/routes.json"
GPX_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.gpx$")
PNG_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.png$")
TRUTHY_CONSENT = {"yes", "on", "true", "1"}
READ_CHUNK_BYTES = 64 * 1024


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, str(default))))
    except ValueError:
        return default


def _sanitize_filename(raw: str | None) -> str | None:
    cleaned = CONTROL_RE.sub("", str(raw or "")).strip()
    if not cleaned:
        return None
    base = re.split(r"[/\\]", cleaned)[-1].strip()[:200]
    if not base or base in (".", ".."):
        return None
    return base


def create_app() -> FastAPI:
    static_dir = Path(os.environ.get("STATIC_DIR", "/repo")).resolve()
    data_dir = Path(os.environ.get("DATA_DIR", "/data")).resolve()
    ip_per_hour = _env_int("RATE_LIMIT_IP_PER_HOUR", 10)
    ip_per_day = _env_int("RATE_LIMIT_IP_PER_DAY", 30)
    email_per_day = _env_int("RATE_LIMIT_EMAIL_PER_DAY", 5)
    watch_token = os.environ.get("SPREE_WATCH_TOKEN", "").strip()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_db(data_dir)
        yield

    app = FastAPI(
        title="Spree Routes",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    def _safe_file(subdir: str | None, filename: str, media_type: str, cors: bool = False) -> Response:
        base = (static_dir / subdir).resolve() if subdir else static_dir
        target = (base / filename).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return JSONResponse({"error": "Not found"}, status_code=404)
        if not target.is_file():
            return JSONResponse({"error": "Not found"}, status_code=404)
        headers: dict[str, str] = {"Cache-Control": "no-cache"}
        if cors:
            headers["Access-Control-Allow-Origin"] = "*"
        return FileResponse(target, media_type=media_type, headers=headers)

    def _client_ip(request: Request) -> str:
        peer = request.client.host if request.client else "unknown"
        forwarded = request.headers.get("x-real-ip", "").strip()
        if forwarded:
            try:
                peer_ip = ipaddress.ip_address(peer)
                if peer_ip.is_loopback or peer_ip.is_private:
                    ipaddress.ip_address(forwarded)
                    return forwarded
            except ValueError:
                pass
        return peer

    def _wants_json(request: Request, force_json: bool) -> bool:
        if force_json:
            return True
        accept = request.headers.get("accept", "").lower()
        return "application/json" in accept and "text/html" not in accept

    def _error_response(
        message: str,
        status_code: int,
        wants_json: bool,
        suggested_name: str = "",
        headers: dict[str, str] | None = None,
    ) -> Response:
        if wants_json:
            return JSONResponse({"error": message}, status_code=status_code, headers=headers)
        resp_headers = {"Cache-Control": "no-store"}
        if headers:
            resp_headers.update(headers)
        return HTMLResponse(
            render_submit_form(error=message, suggested_name=suggested_name),
            status_code=status_code,
            headers=resp_headers,
        )

    @app.api_route("/healthz", methods=["GET", "HEAD"])
    async def healthz() -> Response:
        routes_file = static_dir / "routes.json"
        if not routes_file.is_file():
            return JSONResponse({"status": "error", "detail": "routes.json missing"}, status_code=503)
        try:
            with connect_db(data_dir) as conn:
                conn.execute("SELECT 1").fetchone()
        except Exception:
            return JSONResponse({"status": "error", "detail": "database unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    @app.get("/internal/pending-submissions")
    async def internal_pending_submissions(request: Request) -> Response:
        provided = request.headers.get("x-watch-token")
        if (
            not watch_token
            or not provided
            or not hmac.compare_digest(provided.encode("utf-8"), watch_token.encode("utf-8"))
        ):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return JSONResponse(
            list_pending_submissions(data_dir),
            headers={"Cache-Control": "no-store"},
        )

    # Explicitly whitelisted static catalogue routes (never expose /service, /.git, or /data).
    @app.api_route("/", methods=["GET", "HEAD"])
    @app.api_route("/index.html", methods=["GET", "HEAD"])
    async def viewer_index() -> Response:
        return _safe_file(None, "index.html", "text/html; charset=utf-8")

    @app.api_route("/routes.json", methods=["GET", "HEAD"])
    async def routes_json() -> Response:
        return _safe_file(None, "routes.json", "application/json", cors=True)

    @app.api_route("/gpx/{filename}", methods=["GET", "HEAD"])
    async def gpx_file(filename: str) -> Response:
        if not GPX_NAME_RE.match(filename):
            return JSONResponse({"error": "Not found"}, status_code=404)
        return _safe_file("gpx", filename, "application/gpx+xml", cors=True)

    @app.api_route("/png/{filename}", methods=["GET", "HEAD"])
    async def png_file(filename: str) -> Response:
        if not PNG_NAME_RE.match(filename):
            return JSONResponse({"error": "Not found"}, status_code=404)
        return _safe_file("png", filename, "image/png", cors=True)

    @app.api_route("/thumb/{filename}", methods=["GET", "HEAD"])
    async def thumb_file(filename: str) -> Response:
        if not PNG_NAME_RE.match(filename):
            return JSONResponse({"error": "Not found"}, status_code=404)
        return _safe_file("thumb", filename, "image/png", cors=True)

    @app.api_route("/run", methods=["GET", "HEAD"])
    @app.api_route("/run/", methods=["GET", "HEAD"])
    @app.api_route("/run/index.html", methods=["GET", "HEAD"])
    async def run_deeplink() -> Response:
        return _safe_file("run", "index.html", "text/html; charset=utf-8")

    @app.api_route("/plan", methods=["GET", "HEAD"])
    @app.api_route("/plan/", methods=["GET", "HEAD"])
    async def plan_deeplink(request: Request) -> Response:
        qp = request.query_params
        route_id = CONTROL_RE.sub("", qp.get("route", "")).strip()
        if not route_id or not ROUTE_ID_RE.match(route_id):
            return HTMLResponse(
                render_plan_error("Bitte gib eine gültige Route-ID an (?route=<id>)."),
                status_code=400,
                headers={"Cache-Control": "no-store"},
            )

        name = CONTROL_RE.sub(" ", qp.get("name", "")).strip()[:100] or None
        km = CONTROL_RE.sub("", qp.get("km", "")).strip()[:20] or None
        raw_cat = CONTROL_RE.sub("", qp.get("catalogue", "")).strip()[:500]
        catalogue = raw_cat if raw_cat.startswith("https://") else DEFAULT_CATALOGUE_URL
        text = qp.get("text", "")[:4000].strip() or None

        route_found = False
        routes_path = static_dir / "routes.json"
        if routes_path.is_file():
            try:
                catalog = json.loads(routes_path.read_text(encoding="utf-8"))
                match = next(
                    (r for r in catalog.get("routes", []) if str(r.get("id")) == route_id),
                    None,
                )
                if match is not None:
                    route_found = True
                    if not name and match.get("name"):
                        name = str(match["name"])[:100]
                    if not km and match.get("km") is not None:
                        km = str(match["km"])
            except Exception:
                pass

        params: dict[str, str] = {"route": route_id}
        if name:
            params["name"] = name
        if km:
            params["km"] = km
        params["catalogue"] = catalogue
        if text:
            params["text"] = text
        deep_link = "spree://plan?" + urlencode(params)

        return HTMLResponse(
            render_plan_trampoline(
                route_id=route_id,
                name=name,
                km=km,
                catalogue=catalogue,
                deep_link=deep_link,
                route_found=route_found,
            ),
            headers={"Cache-Control": "no-store"},
        )

    @app.api_route("/submit", methods=["GET", "HEAD"])
    async def submit_form() -> Response:
        return HTMLResponse(render_submit_form(), headers={"Cache-Control": "no-store"})

    async def _handle_submit(request: Request, force_json: bool) -> Response:
        wants_json = _wants_json(request, force_json)
        client_ip = _client_ip(request)

        with connect_db(data_dir) as conn:
            ok_h, retry_h = check_rate_limit(conn, "ip", client_ip, ip_per_hour, 3600)
            if not ok_h:
                logger.warning("rate_limit_exceeded scope=ip_hour")
                return _error_response(
                    "Too many submissions from this network. Please try again later.",
                    429,
                    wants_json,
                    headers={"Retry-After": str(retry_h)},
                )
            ok_d, retry_d = check_rate_limit(conn, "ip", client_ip, ip_per_day, 86400)
            if not ok_d:
                logger.warning("rate_limit_exceeded scope=ip_day")
                return _error_response(
                    "Daily submission limit reached for this network. Please try again tomorrow.",
                    429,
                    wants_json,
                    headers={"Retry-After": str(retry_d)},
                )
            record_rate_limit(conn, "ip", client_ip)
            conn.commit()

        # Quick Content-Length guard (allow modest multipart overhead over 10 MB).
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > MAX_UPLOAD_BYTES + (2 * 1024 * 1024):
                    return _error_response(
                        "File exceeds the 10 MB size limit.",
                        413,
                        wants_json,
                    )
            except ValueError:
                pass

        try:
            # One file plus a handful of text fields; anything more is not our form.
            form = await request.form(max_files=1, max_fields=10)
        except Exception:
            return _error_response("Invalid form upload.", 400, wants_json)

        try:
            honeypot = str(form.get("website") or "").strip()
            if honeypot:
                logger.info("submission_rejected reason=honeypot")
                return _error_response("Submission rejected.", 400, wants_json)

            raw_name = CONTROL_RE.sub(" ", str(form.get("suggested_name") or "")).strip()
            raw_email = CONTROL_RE.sub("", str(form.get("contact_email") or "")).strip()
            consent_val = str(form.get("consent") or "").strip().lower()

            if len(raw_name) < 2 or len(raw_name) > 120:
                return _error_response(
                    "Suggested route name must be between 2 and 120 characters.",
                    400,
                    wants_json,
                    suggested_name=raw_name[:120],
                )
            if len(raw_email) > 254 or not EMAIL_RE.match(raw_email):
                return _error_response(
                    "Please enter a valid contact email address.",
                    400,
                    wants_json,
                    suggested_name=raw_name,
                )
            if consent_val not in TRUTHY_CONSENT:
                return _error_response(
                    "You must tick the consent checkbox to submit a route.",
                    400,
                    wants_json,
                    suggested_name=raw_name,
                )

            with connect_db(data_dir) as conn:
                ok_e, retry_e = check_rate_limit(conn, "email", raw_email, email_per_day, 86400)
                if not ok_e:
                    logger.warning("rate_limit_exceeded scope=email_day")
                    return _error_response(
                        "Daily submission limit reached for this email address.",
                        429,
                        wants_json,
                        suggested_name=raw_name,
                        headers={"Retry-After": str(retry_e)},
                    )

            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                return _error_response(
                    "Please attach a GPX, TCX, or FIT route file.",
                    400,
                    wants_json,
                    suggested_name=raw_name,
                )

            buf = bytearray()
            while True:
                chunk = await upload.read(READ_CHUNK_BYTES)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > MAX_UPLOAD_BYTES:
                    return _error_response(
                        "File exceeds the 10 MB size limit.",
                        413,
                        wants_json,
                        suggested_name=raw_name,
                    )

            raw_bytes = bytes(buf)
            if not raw_bytes:
                return _error_response(
                    "Uploaded file is empty.",
                    400,
                    wants_json,
                    suggested_name=raw_name,
                )

            try:
                # CPU-bound (up to 10 MB XML/FIT): keep it off the event loop so one
                # large upload does not stall every other request.
                parsed = await run_in_threadpool(detect_and_parse, raw_bytes, raw_name)
            except RouteValidationError as exc:
                logger.info("submission_rejected reason=validation detail=%s", str(exc)[:120])
                return _error_response(str(exc), 400, wants_json, suggested_name=raw_name)

            try:
                result: dict[str, Any] = await run_in_threadpool(
                    save_submission,
                    data_dir=data_dir,
                    raw_bytes=raw_bytes,
                    parsed=parsed,
                    suggested_name=raw_name,
                    contact_email=raw_email,
                    client_ip=client_ip,
                    original_filename=_sanitize_filename(upload.filename),
                )
            except DuplicateSubmissionError as exc:
                return _error_response(str(exc), 409, wants_json, suggested_name=raw_name)

            with connect_db(data_dir) as conn:
                record_rate_limit(conn, "email", raw_email)
                conn.commit()

            # Never log email or IP address.
            logger.info(
                "submission_accepted id=%s format=%s km=%.2f points=%d status=pending",
                result["id"],
                result["format"],
                result["km"],
                result["point_count"],
            )

            if wants_json:
                return JSONResponse(result, status_code=201)
            return HTMLResponse(
                render_success(result),
                status_code=201,
                headers={"Cache-Control": "no-store"},
            )
        finally:
            await form.close()

    @app.post("/submit")
    async def submit_route(request: Request) -> Response:
        return await _handle_submit(request, force_json=False)

    @app.post("/api/submit")
    async def api_submit_route(request: Request) -> Response:
        return await _handle_submit(request, force_json=True)

    return app


app = create_app()
