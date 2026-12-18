"""Tests for enquiries, counseling slot booking, validation, and Supabase repository."""

import asyncio
import datetime as dt
import json

import httpx

from backend.config import Settings
from backend.database import SupabaseRepository, build_repository
from backend.models import AppointmentCreate, EnquiryCreate


def test_enquiry_creation_and_validation(make_client):
    with make_client() as client:
        bad = client.post(
            "/api/enquiries",
            json={
                "student_name": "A",
                "email": "not-an-email",
                "phone": "123",
                "program_interest": "B.Tech CSE",
            },
        )
        assert bad.status_code == 422

        good = client.post(
            "/api/enquiries",
            json={
                "session_id": "call-session-2001",
                "student_name": "Ananya Reddy",
                "email": "Ananya@Example.com",
                "phone": "+91 98765 43210",
                "program_interest": "B.Tech Computer Science and Engineering (CSE)",
                "qualification": "12th MPC",
                "message": "Please share B.Tech admission steps.",
            },
        )
        assert good.status_code == 201
        created = good.json()
        assert created["email"] == "ananya@example.com"
        assert created["status"] == "new"


def test_appointment_booking_prevents_double_booking_and_past_dates(make_client):
    tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
    yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()

    with make_client() as client:
        past_res = client.post(
            "/api/appointments",
            json={
                "student_name": "Rahul Sharma",
                "email": "rahul@example.com",
                "phone": "9876543210",
                "program_interest": "MBA",
                "preferred_date": yesterday,
                "preferred_time": "10:00 AM",
                "counseling_mode": "phone",
            },
        )
        assert past_res.status_code == 422

        first = client.post(
            "/api/appointments",
            json={
                "student_name": "Rahul Sharma",
                "email": "rahul@example.com",
                "phone": "9876543210",
                "program_interest": "MBA",
                "preferred_date": tomorrow,
                "preferred_time": "10:00 AM",
                "counseling_mode": "video",
            },
        )
        assert first.status_code == 201

        slots = client.get(f"/api/appointments/slots?date={tomorrow}")
        assert slots.status_code == 200
        slot_map = {s["time"]: s["available"] for s in slots.json()["slots"]}
        assert slot_map["10:00 AM"] is False
        assert slot_map["11:30 AM"] is True

        conflict = client.post(
            "/api/appointments",
            json={
                "student_name": "Priya Nair",
                "email": "priya@example.com",
                "phone": "9876500000",
                "program_interest": "BBA",
                "preferred_date": tomorrow,
                "preferred_time": "10:00 AM",
                "counseling_mode": "campus",
            },
        )
        assert conflict.status_code == 409


def test_supabase_repository_integration_with_mock_transport():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url), dict(request.headers), request.content.decode()))
        if request.method == "POST" and "/enquiries" in str(request.url):
            return httpx.Response(
                201,
                json=[
                    {
                        "id": "supa-enq-1",
                        "student_name": "Kiran Kumar",
                        "email": "kiran@example.com",
                        "phone": "9988776655",
                        "program_interest": "MBA",
                        "status": "new",
                        "created_at": "2026-12-18T00:00:00Z",
                    }
                ],
            )
        if request.method == "GET" and "/appointments" in str(request.url):
            return httpx.Response(200, json=[{"preferred_time": "02:00 PM"}])
        return httpx.Response(200, json=[])

    cfg = Settings(
        database_backend="auto",
        supabase_url="https://example.supabase.co",
        supabase_key="service-role-key-secret",
    )
    repo = build_repository(cfg)
    assert isinstance(repo, SupabaseRepository)

    async def _run():
        transport = httpx.MockTransport(handler)
        repo._client = lambda: httpx.AsyncClient(
            base_url=repo.base_url, headers=repo.headers, transport=transport
        )
        created = await repo.create_enquiry(
            EnquiryCreate(
                student_name="Kiran Kumar",
                email="kiran@example.com",
                phone="9988776655",
                program_interest="MBA",
            )
        )
        booked = await repo.get_booked_slots((dt.date.today() + dt.timedelta(days=2)).isoformat())
        return created, booked

    created, booked = asyncio.run(_run())
    assert created["id"] == "supa-enq-1"
    assert booked == ["02:00 PM"]
    assert calls[0][2]["apikey"] == "service-role-key-secret"
    assert json.loads(calls[0][3])["student_name"] == "Kiran Kumar"
