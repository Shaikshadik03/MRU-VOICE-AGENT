"""Tests for admin authorization, status workflows, and static asset allowlisting."""

import datetime as dt

from backend.config import Settings


def test_admin_endpoints_require_valid_token(make_client, test_settings):
    with make_client() as client:
        assert client.get("/api/admin/summary").status_code == 401
        assert (
            client.get(
                "/api/admin/summary", headers={"X-Admin-Token": "wrong-token"}
            ).status_code
            == 401
        )
        ok = client.get(
            "/api/admin/summary",
            headers={"Authorization": f"Bearer {test_settings.admin_token}"},
        )
        assert ok.status_code == 200
        assert ok.json()["total_enquiries"] == 0


def test_admin_disabled_when_admin_token_unset(make_client, tmp_path):
    cfg = Settings(admin_token="", sqlite_path=str(tmp_path / "noadmin.db"))
    with make_client(settings_override=cfg) as client:
        res = client.get("/api/admin/summary", headers={"X-Admin-Token": "anything"})
        assert res.status_code == 503


def test_admin_can_list_filter_and_update_enquiries_and_appointments(make_client, test_settings):
    headers = {"X-Admin-Token": test_settings.admin_token}
    tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()

    with make_client() as client:
        enq = client.post(
            "/api/enquiries",
            json={
                "student_name": "Deepika Rao",
                "email": "deepika@example.com",
                "phone": "9123456789",
                "program_interest": "B.Sc. (Hons.) Agriculture (ICAR-accredited)",
                "message": "Need hostel details",
            },
        ).json()
        appt = client.post(
            "/api/appointments",
            json={
                "student_name": "Vikram Das",
                "email": "vikram@example.com",
                "phone": "9876543211",
                "program_interest": "BBA",
                "preferred_date": tomorrow,
                "preferred_time": "11:30 AM",
                "counseling_mode": "campus",
            },
        ).json()

        patch_enq = client.patch(
            f"/api/admin/enquiries/{enq['id']}",
            headers=headers,
            json={"status": "contacted"},
        )
        assert patch_enq.status_code == 200
        assert patch_enq.json()["status"] == "contacted"

        patch_appt = client.patch(
            f"/api/admin/appointments/{appt['id']}",
            headers=headers,
            json={"status": "completed"},
        )
        assert patch_appt.status_code == 200
        assert patch_appt.json()["status"] == "completed"

        filtered = client.get("/api/admin/enquiries?status=contacted&search=Deepika", headers=headers)
        assert filtered.status_code == 200
        assert filtered.json()["count"] == 1


def test_sensitive_files_never_exposed_and_health_leaks_no_secrets(make_client, test_settings):
    with make_client() as client:
        for secret_path in ("/.env", "/.env.example", "/backend/config.py", "/data/mru_knowledge.json", "/supabase/schema.sql"):
            assert client.get(secret_path).status_code == 404

        health = client.get("/api/health")
        assert health.status_code == 200
        assert test_settings.gemini_api_key not in health.text
        assert test_settings.admin_token not in health.text

        root = client.get("/")
        assert root.status_code == 200
        assert "Unofficial Prototype" in root.text
        assert 'id="apiKey"' not in root.text
