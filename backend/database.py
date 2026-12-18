"""Storage repositories supporting SQLite (default) and Supabase REST API."""

from abc import ABC, abstractmethod
import asyncio
import datetime as dt
from pathlib import Path
import sqlite3
from typing import Any
import uuid

import httpx

from backend.config import Settings
from backend.models import AppointmentCreate, AppointmentStatus, EnquiryCreate, EnquiryStatus


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _matches_search(row: dict[str, Any], search: str | None) -> bool:
    if not search:
        return True
    needle = search.strip().lower()
    if not needle:
        return True
    haystack = " ".join(
        str(row.get(k, "") or "")
        for k in ("student_name", "email", "phone", "program_interest", "message", "notes")
    ).lower()
    return needle in haystack


class StorageRepository(ABC):
    """Abstract async repository for enquiries, appointments, and call logs."""

    backend_name: str

    @abstractmethod
    async def init(self) -> None:
        """Initialize schema or verify connection."""

    @abstractmethod
    async def create_enquiry(self, data: EnquiryCreate) -> dict[str, Any]:
        """Persist a new admission enquiry."""

    @abstractmethod
    async def list_enquiries(
        self, status: str | None = None, search: str | None = None
    ) -> list[dict[str, Any]]:
        """List enquiries ordered newest first."""

    @abstractmethod
    async def update_enquiry_status(
        self, enquiry_id: str, status: EnquiryStatus
    ) -> dict[str, Any] | None:
        """Update enquiry workflow status."""

    @abstractmethod
    async def has_appointment_conflict(self, preferred_date: str, preferred_time: str) -> bool:
        """Return True if an active scheduled appointment occupies the slot."""

    @abstractmethod
    async def get_booked_slots(self, preferred_date: str) -> list[str]:
        """Return time slots currently scheduled on a date."""

    @abstractmethod
    async def create_appointment(self, data: AppointmentCreate) -> dict[str, Any]:
        """Persist a new counseling appointment."""

    @abstractmethod
    async def list_appointments(
        self, status: str | None = None, search: str | None = None
    ) -> list[dict[str, Any]]:
        """List appointments ordered newest first."""

    @abstractmethod
    async def update_appointment_status(
        self, appointment_id: str, status: AppointmentStatus
    ) -> dict[str, Any] | None:
        """Update appointment workflow status."""

    @abstractmethod
    async def record_call_turn(self, session_id: str, model: str) -> None:
        """Create or increment call log turn counter."""

    @abstractmethod
    async def end_call_log(self, session_id: str, turn_count: int | None = None) -> None:
        """Mark a call session as ended."""

    @abstractmethod
    async def list_call_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent call sessions."""

    @abstractmethod
    async def get_summary(self) -> dict[str, int]:
        """Return aggregate dashboard counts."""


class SQLiteRepository(StorageRepository):
    """Local zero-configuration SQLite persistence backend."""

    backend_name = "sqlite"

    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_sync(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS enquiries (
                    id TEXT PRIMARY KEY,
                    session_id TEXT,
                    student_name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    program_interest TEXT NOT NULL,
                    qualification TEXT NOT NULL DEFAULT '',
                    message TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'web_voice_agent',
                    status TEXT NOT NULL DEFAULT 'new',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS appointments (
                    id TEXT PRIMARY KEY,
                    session_id TEXT,
                    student_name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    program_interest TEXT NOT NULL,
                    preferred_date TEXT NOT NULL,
                    preferred_time TEXT NOT NULL,
                    counseling_mode TEXT NOT NULL DEFAULT 'phone',
                    notes TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'scheduled',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS call_logs (
                    session_id TEXT PRIMARY KEY,
                    model TEXT NOT NULL,
                    turn_count INTEGER NOT NULL DEFAULT 0,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    status TEXT NOT NULL DEFAULT 'active'
                )
                """
            )
            conn.commit()

    async def init(self) -> None:
        await asyncio.to_thread(self._init_sync)

    async def create_enquiry(self, data: EnquiryCreate) -> dict[str, Any]:
        record = {
            "id": str(uuid.uuid4()),
            "session_id": data.session_id,
            "student_name": data.student_name,
            "email": data.email,
            "phone": data.phone,
            "program_interest": data.program_interest,
            "qualification": data.qualification,
            "message": data.message,
            "source": "web_voice_agent",
            "status": "new",
            "created_at": _utc_now_iso(),
        }

        def _insert() -> dict[str, Any]:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO enquiries (
                        id, session_id, student_name, email, phone,
                        program_interest, qualification, message, source, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    tuple(record.values()),
                )
                conn.commit()
            return record

        return await asyncio.to_thread(_insert)

    async def list_enquiries(
        self, status: str | None = None, search: str | None = None
    ) -> list[dict[str, Any]]:
        def _query() -> list[dict[str, Any]]:
            sql = "SELECT * FROM enquiries"
            params: list[Any] = []
            if status:
                sql += " WHERE status = ?"
                params.append(status)
            sql += " ORDER BY created_at DESC"
            with self._connect() as conn:
                rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            return [r for r in rows if _matches_search(r, search)]

        return await asyncio.to_thread(_query)

    async def update_enquiry_status(
        self, enquiry_id: str, status: EnquiryStatus
    ) -> dict[str, Any] | None:
        def _update() -> dict[str, Any] | None:
            with self._connect() as conn:
                cur = conn.execute(
                    "UPDATE enquiries SET status = ? WHERE id = ?",
                    (status, enquiry_id),
                )
                conn.commit()
                if cur.rowcount == 0:
                    return None
                row = conn.execute("SELECT * FROM enquiries WHERE id = ?", (enquiry_id,)).fetchone()
                return dict(row) if row else None

        return await asyncio.to_thread(_update)

    async def has_appointment_conflict(self, preferred_date: str, preferred_time: str) -> bool:
        def _check() -> bool:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT 1 FROM appointments
                    WHERE preferred_date = ? AND preferred_time = ? AND status = 'scheduled'
                    LIMIT 1
                    """,
                    (preferred_date, preferred_time),
                ).fetchone()
                return row is not None

        return await asyncio.to_thread(_check)

    async def get_booked_slots(self, preferred_date: str) -> list[str]:
        def _query() -> list[str]:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT preferred_time FROM appointments
                    WHERE preferred_date = ? AND status = 'scheduled'
                    """,
                    (preferred_date,),
                ).fetchall()
                return [r["preferred_time"] for r in rows]

        return await asyncio.to_thread(_query)

    async def create_appointment(self, data: AppointmentCreate) -> dict[str, Any]:
        record = {
            "id": str(uuid.uuid4()),
            "session_id": data.session_id,
            "student_name": data.student_name,
            "email": data.email,
            "phone": data.phone,
            "program_interest": data.program_interest,
            "preferred_date": data.preferred_date.isoformat(),
            "preferred_time": data.preferred_time,
            "counseling_mode": data.counseling_mode,
            "notes": data.notes,
            "status": "scheduled",
            "created_at": _utc_now_iso(),
        }

        def _insert() -> dict[str, Any]:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO appointments (
                        id, session_id, student_name, email, phone, program_interest,
                        preferred_date, preferred_time, counseling_mode, notes, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    tuple(record.values()),
                )
                conn.commit()
            return record

        return await asyncio.to_thread(_insert)

    async def list_appointments(
        self, status: str | None = None, search: str | None = None
    ) -> list[dict[str, Any]]:
        def _query() -> list[dict[str, Any]]:
            sql = "SELECT * FROM appointments"
            params: list[Any] = []
            if status:
                sql += " WHERE status = ?"
                params.append(status)
            sql += " ORDER BY created_at DESC"
            with self._connect() as conn:
                rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            return [r for r in rows if _matches_search(r, search)]

        return await asyncio.to_thread(_query)

    async def update_appointment_status(
        self, appointment_id: str, status: AppointmentStatus
    ) -> dict[str, Any] | None:
        def _update() -> dict[str, Any] | None:
            with self._connect() as conn:
                cur = conn.execute(
                    "UPDATE appointments SET status = ? WHERE id = ?",
                    (status, appointment_id),
                )
                conn.commit()
                if cur.rowcount == 0:
                    return None
                row = conn.execute(
                    "SELECT * FROM appointments WHERE id = ?", (appointment_id,)
                ).fetchone()
                return dict(row) if row else None

        return await asyncio.to_thread(_update)

    async def record_call_turn(self, session_id: str, model: str) -> None:
        now = _utc_now_iso()

        def _upsert() -> None:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO call_logs (session_id, model, turn_count, started_at, status)
                    VALUES (?, ?, 1, ?, 'active')
                    ON CONFLICT(session_id) DO UPDATE SET
                        turn_count = call_logs.turn_count + 1,
                        model = excluded.model
                    """,
                    (session_id, model, now),
                )
                conn.commit()

        await asyncio.to_thread(_upsert)

    async def end_call_log(self, session_id: str, turn_count: int | None = None) -> None:
        now = _utc_now_iso()

        def _update() -> None:
            with self._connect() as conn:
                if turn_count is None:
                    conn.execute(
                        "UPDATE call_logs SET ended_at = ?, status = 'ended' WHERE session_id = ?",
                        (now, session_id),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO call_logs (session_id, model, turn_count, started_at, ended_at, status)
                        VALUES (?, 'unknown', ?, ?, ?, 'ended')
                        ON CONFLICT(session_id) DO UPDATE SET
                            ended_at = excluded.ended_at,
                            status = 'ended',
                            turn_count = MAX(call_logs.turn_count, excluded.turn_count)
                        """,
                        (session_id, turn_count, now, now),
                    )
                conn.commit()

        await asyncio.to_thread(_update)

    async def list_call_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        def _query() -> list[dict[str, Any]]:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM call_logs ORDER BY started_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [dict(r) for r in rows]

        return await asyncio.to_thread(_query)

    async def get_summary(self) -> dict[str, int]:
        def _query() -> dict[str, int]:
            with self._connect() as conn:
                total_enquiries = conn.execute("SELECT COUNT(*) FROM enquiries").fetchone()[0]
                new_enquiries = conn.execute(
                    "SELECT COUNT(*) FROM enquiries WHERE status = 'new'"
                ).fetchone()[0]
                total_appointments = conn.execute("SELECT COUNT(*) FROM appointments").fetchone()[0]
                scheduled_appointments = conn.execute(
                    "SELECT COUNT(*) FROM appointments WHERE status = 'scheduled'"
                ).fetchone()[0]
                total_calls = conn.execute("SELECT COUNT(*) FROM call_logs").fetchone()[0]
            return {
                "total_enquiries": total_enquiries,
                "new_enquiries": new_enquiries,
                "total_appointments": total_appointments,
                "scheduled_appointments": scheduled_appointments,
                "total_calls": total_calls,
            }

        return await asyncio.to_thread(_query)


class SupabaseRepository(StorageRepository):
    """Supabase PostgREST persistence backend using server-side credentials."""

    backend_name = "supabase"

    def __init__(self, supabase_url: str, supabase_key: str) -> None:
        self.base_url = f"{supabase_url.rstrip('/')}/rest/v1"
        self.headers = {
            "apikey": supabase_key,
            "Authorization": f"Bearer {supabase_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, headers=self.headers, timeout=15.0)

    async def init(self) -> None:
        # Schema is provisioned via supabase/schema.sql in the Supabase project.
        return None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        async with self._client() as client:
            response = await client.request(
                method, path, params=params, json=json_body, headers=extra_headers
            )
            response.raise_for_status()
            return response.json() if response.content else []

    async def create_enquiry(self, data: EnquiryCreate) -> dict[str, Any]:
        payload = {
            "session_id": data.session_id,
            "student_name": data.student_name,
            "email": data.email,
            "phone": data.phone,
            "program_interest": data.program_interest,
            "qualification": data.qualification,
            "message": data.message,
            "source": "web_voice_agent",
            "status": "new",
        }
        rows = await self._request("POST", "/enquiries", json_body=payload)
        return rows[0]

    async def list_enquiries(
        self, status: str | None = None, search: str | None = None
    ) -> list[dict[str, Any]]:
        params = {"select": "*", "order": "created_at.desc"}
        if status:
            params["status"] = f"eq.{status}"
        rows = await self._request("GET", "/enquiries", params=params)
        return [r for r in rows if _matches_search(r, search)]

    async def update_enquiry_status(
        self, enquiry_id: str, status: EnquiryStatus
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "PATCH",
            "/enquiries",
            params={"id": f"eq.{enquiry_id}"},
            json_body={"status": status},
        )
        return rows[0] if rows else None

    async def has_appointment_conflict(self, preferred_date: str, preferred_time: str) -> bool:
        rows = await self._request(
            "GET",
            "/appointments",
            params={
                "select": "id",
                "preferred_date": f"eq.{preferred_date}",
                "preferred_time": f"eq.{preferred_time}",
                "status": "eq.scheduled",
                "limit": "1",
            },
        )
        return len(rows) > 0

    async def get_booked_slots(self, preferred_date: str) -> list[str]:
        rows = await self._request(
            "GET",
            "/appointments",
            params={
                "select": "preferred_time",
                "preferred_date": f"eq.{preferred_date}",
                "status": "eq.scheduled",
            },
        )
        return [r["preferred_time"] for r in rows]

    async def create_appointment(self, data: AppointmentCreate) -> dict[str, Any]:
        payload = {
            "session_id": data.session_id,
            "student_name": data.student_name,
            "email": data.email,
            "phone": data.phone,
            "program_interest": data.program_interest,
            "preferred_date": data.preferred_date.isoformat(),
            "preferred_time": data.preferred_time,
            "counseling_mode": data.counseling_mode,
            "notes": data.notes,
            "status": "scheduled",
        }
        rows = await self._request("POST", "/appointments", json_body=payload)
        return rows[0]

    async def list_appointments(
        self, status: str | None = None, search: str | None = None
    ) -> list[dict[str, Any]]:
        params = {"select": "*", "order": "created_at.desc"}
        if status:
            params["status"] = f"eq.{status}"
        rows = await self._request("GET", "/appointments", params=params)
        return [r for r in rows if _matches_search(r, search)]

    async def update_appointment_status(
        self, appointment_id: str, status: AppointmentStatus
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "PATCH",
            "/appointments",
            params={"id": f"eq.{appointment_id}"},
            json_body={"status": status},
        )
        return rows[0] if rows else None

    async def record_call_turn(self, session_id: str, model: str) -> None:
        existing = await self._request(
            "GET",
            "/call_logs",
            params={"select": "session_id,turn_count", "session_id": f"eq.{session_id}"},
        )
        if existing:
            next_count = int(existing[0].get("turn_count", 0)) + 1
            await self._request(
                "PATCH",
                "/call_logs",
                params={"session_id": f"eq.{session_id}"},
                json_body={"turn_count": next_count, "model": model},
            )
        else:
            await self._request(
                "POST",
                "/call_logs",
                json_body={
                    "session_id": session_id,
                    "model": model,
                    "turn_count": 1,
                    "status": "active",
                },
            )

    async def end_call_log(self, session_id: str, turn_count: int | None = None) -> None:
        payload: dict[str, Any] = {"ended_at": _utc_now_iso(), "status": "ended"}
        if turn_count is not None:
            payload["turn_count"] = turn_count
        await self._request(
            "PATCH",
            "/call_logs",
            params={"session_id": f"eq.{session_id}"},
            json_body=payload,
        )

    async def list_call_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        return await self._request(
            "GET",
            "/call_logs",
            params={"select": "*", "order": "started_at.desc", "limit": str(limit)},
        )

    async def get_summary(self) -> dict[str, int]:
        enquiries = await self.list_enquiries()
        appointments = await self.list_appointments()
        calls = await self.list_call_logs(limit=500)
        return {
            "total_enquiries": len(enquiries),
            "new_enquiries": sum(1 for e in enquiries if e.get("status") == "new"),
            "total_appointments": len(appointments),
            "scheduled_appointments": sum(
                1 for a in appointments if a.get("status") == "scheduled"
            ),
            "total_calls": len(calls),
        }


def build_repository(settings: Settings) -> StorageRepository:
    """Create the configured storage repository."""
    backend = settings.resolved_database_backend()
    if backend == "supabase":
        return SupabaseRepository(settings.supabase_url, settings.supabase_key)
    return SQLiteRepository(settings.sqlite_path)
