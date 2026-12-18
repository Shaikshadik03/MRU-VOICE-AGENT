"""FastAPI application serving the MRU Voice AI frontend and secure backend APIs."""

from contextlib import asynccontextmanager
import datetime as dt
import hmac
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from backend.config import (
    ALLOWED_GEMINI_MODELS,
    COUNSELING_TIME_SLOTS,
    PROJECT_ROOT,
    Settings,
    get_settings,
)
from backend.database import StorageRepository, build_repository
from backend.gemini_client import GeminiClient, GeminiClientError
from backend.knowledge import list_all_programs, load_knowledge_base
from backend.models import (
    AppointmentCreate,
    AppointmentStatusUpdate,
    CallEndRequest,
    ChatRequest,
    ChatResponse,
    EnquiryCreate,
    EnquiryStatusUpdate,
)

STATIC_ASSET_MEDIA_TYPES: dict[str, tuple[Path, str]] = {
    "index.html": (PROJECT_ROOT / "index.html", "text/html; charset=utf-8"),
    "index.css": (PROJECT_ROOT / "index.css", "text/css; charset=utf-8"),
    "app.js": (PROJECT_ROOT / "app.js", "application/javascript; charset=utf-8"),
    "admin.html": (PROJECT_ROOT / "admin.html", "text/html; charset=utf-8"),
    "admin.js": (PROJECT_ROOT / "admin.js", "application/javascript; charset=utf-8"),
}


def create_app(
    settings: Settings | None = None,
    repository: StorageRepository | None = None,
    gemini_client: GeminiClient | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    resolved_repo = repository or build_repository(resolved_settings)
    resolved_gemini = gemini_client or GeminiClient(resolved_settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await resolved_repo.init()
        yield

    app = FastAPI(
        title=resolved_settings.app_name,
        version="2.0.0",
        lifespan=lifespan,
    )

    app.state.settings = resolved_settings
    app.state.repo = resolved_repo
    app.state.gemini = resolved_gemini

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Content-Type", "Authorization", "X-Admin-Token"],
    )

    def require_admin(
        authorization: str | None = Header(default=None),
        x_admin_token: str | None = Header(default=None),
    ) -> None:
        expected = resolved_settings.admin_token.strip()
        if not expected:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Admin access is disabled until ADMIN_TOKEN is configured on the server.",
            )
        provided = ""
        if x_admin_token:
            provided = x_admin_token.strip()
        elif authorization and authorization.lower().startswith("bearer "):
            provided = authorization[7:].strip()

        if not provided or not hmac.compare_digest(provided, expected):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing admin token.",
            )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        kb = load_knowledge_base()
        return {
            "status": "ok",
            "app_name": resolved_settings.app_name,
            "app_status": "unofficial_prototype",
            "ai_configured": bool(resolved_settings.gemini_api_key.strip()),
            "demo_mode": resolved_settings.demo_mode,
            "default_model": resolved_settings.resolved_default_model(),
            "allowed_models": list(ALLOWED_GEMINI_MODELS),
            "database_backend": resolved_repo.backend_name,
            "admin_configured": bool(resolved_settings.admin_token.strip()),
            "max_history_turns": resolved_settings.max_history_turns,
            "prototype_notice": kb.get("prototype_notice", ""),
        }

    @app.get("/api/knowledge")
    async def get_knowledge() -> dict[str, Any]:
        kb = dict(load_knowledge_base())
        kb["programs"] = list_all_programs()
        kb["time_slots"] = list(COUNSELING_TIME_SLOTS)
        return kb

    @app.post("/api/chat", response_model=ChatResponse)
    async def chat(payload: ChatRequest, request: Request) -> ChatResponse:
        if await request.is_disconnected():
            raise HTTPException(status_code=499, detail="Client disconnected")

        try:
            reply_text, model_used, used_demo = await resolved_gemini.generate_reply(
                message=payload.message,
                history=payload.history,
                custom_prompt=payload.system_prompt,
                requested_model=payload.model,
            )
        except GeminiClientError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        if await request.is_disconnected():
            raise HTTPException(status_code=499, detail="Client disconnected")

        await resolved_repo.record_call_turn(payload.session_id, model_used)
        kb = load_knowledge_base()
        return ChatResponse(
            reply=reply_text,
            session_id=payload.session_id,
            model=model_used,
            demo_mode=used_demo,
            sources=kb.get("sources", []),
        )

    @app.post("/api/calls/end")
    async def end_call(payload: CallEndRequest) -> dict[str, str]:
        await resolved_repo.end_call_log(payload.session_id, payload.turn_count)
        return {"status": "ended", "session_id": payload.session_id}

    @app.post("/api/enquiries", status_code=status.HTTP_201_CREATED)
    async def create_enquiry(payload: EnquiryCreate) -> dict[str, Any]:
        return await resolved_repo.create_enquiry(payload)

    @app.get("/api/appointments/slots")
    async def appointment_slots(
        date: dt.date = Query(..., description="Date in YYYY-MM-DD format"),
    ) -> dict[str, Any]:
        if date < dt.date.today():
            raise HTTPException(status_code=400, detail="Date cannot be in the past")
        date_str = date.isoformat()
        booked = set(await resolved_repo.get_booked_slots(date_str))
        return {
            "date": date_str,
            "slots": [
                {"time": slot, "available": slot not in booked}
                for slot in COUNSELING_TIME_SLOTS
            ],
        }

    @app.post("/api/appointments", status_code=status.HTTP_201_CREATED)
    async def create_appointment(payload: AppointmentCreate) -> dict[str, Any]:
        date_str = payload.preferred_date.isoformat()
        if await resolved_repo.has_appointment_conflict(date_str, payload.preferred_time):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"The {payload.preferred_time} slot on {date_str} is already booked. Please choose another time.",
            )
        return await resolved_repo.create_appointment(payload)

    @app.get("/api/admin/summary", dependencies=[Depends(require_admin)])
    async def admin_summary() -> dict[str, int]:
        return await resolved_repo.get_summary()

    @app.get("/api/admin/enquiries", dependencies=[Depends(require_admin)])
    async def admin_list_enquiries(
        status_filter: str | None = Query(default=None, alias="status"),
        search: str | None = Query(default=None),
    ) -> dict[str, Any]:
        if status_filter and status_filter not in {"new", "contacted", "resolved"}:
            raise HTTPException(status_code=400, detail="Invalid enquiry status filter")
        items = await resolved_repo.list_enquiries(status=status_filter, search=search)
        return {"items": items, "count": len(items)}

    @app.patch("/api/admin/enquiries/{enquiry_id}", dependencies=[Depends(require_admin)])
    async def admin_update_enquiry(
        enquiry_id: str, payload: EnquiryStatusUpdate
    ) -> dict[str, Any]:
        updated = await resolved_repo.update_enquiry_status(enquiry_id, payload.status)
        if not updated:
            raise HTTPException(status_code=404, detail="Enquiry not found")
        return updated

    @app.get("/api/admin/appointments", dependencies=[Depends(require_admin)])
    async def admin_list_appointments(
        status_filter: str | None = Query(default=None, alias="status"),
        search: str | None = Query(default=None),
    ) -> dict[str, Any]:
        if status_filter and status_filter not in {"scheduled", "completed", "cancelled"}:
            raise HTTPException(status_code=400, detail="Invalid appointment status filter")
        items = await resolved_repo.list_appointments(status=status_filter, search=search)
        return {"items": items, "count": len(items)}

    @app.patch("/api/admin/appointments/{appointment_id}", dependencies=[Depends(require_admin)])
    async def admin_update_appointment(
        appointment_id: str, payload: AppointmentStatusUpdate
    ) -> dict[str, Any]:
        updated = await resolved_repo.update_appointment_status(appointment_id, payload.status)
        if not updated:
            raise HTTPException(status_code=404, detail="Appointment not found")
        return updated

    @app.get("/api/admin/calls", dependencies=[Depends(require_admin)])
    async def admin_list_calls(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        items = await resolved_repo.list_call_logs(limit=limit)
        return {"items": items, "count": len(items)}

    def _serve_asset(asset_key: str) -> FileResponse:
        path, media_type = STATIC_ASSET_MEDIA_TYPES[asset_key]
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Asset not found")
        return FileResponse(path, media_type=media_type)

    @app.get("/", include_in_schema=False)
    async def serve_root() -> FileResponse:
        return _serve_asset("index.html")

    @app.get("/admin", include_in_schema=False)
    async def serve_admin() -> FileResponse:
        return _serve_asset("admin.html")

    @app.get("/{asset_name}", include_in_schema=False)
    async def serve_allowlisted_asset(asset_name: str) -> FileResponse:
        if asset_name not in STATIC_ASSET_MEDIA_TYPES:
            raise HTTPException(status_code=404, detail="Not found")
        return _serve_asset(asset_name)

    return app


app = create_app()
