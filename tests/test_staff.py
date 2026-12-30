"""Maintenance staff worklist, privacy, progress note, and resolution tests."""

from __future__ import annotations

import io

from models import Complaint, User
from tests.conftest import login_as, make_png_bytes


def test_staff_task_isolation_privacy_and_repair_flow(client, app) -> None:
    login_as(client, "admin@fixmycampus.edu", "Admin@123")
    with app.app_context():
        c = Complaint.query.filter_by(reference_code="FMC-0001").first()
        kdas = User.query.filter_by(email="kdas@fixmycampus.edu").first()
        cid, kdas_id = c.id, kdas.id

    client.post(f"/admin/complaints/{cid}/assign", data={"staff_id": kdas_id})
    client.post("/logout")

    # M. Ali has no assigned jobs and cannot access K. Das's task
    login_as(client, "mali@fixmycampus.edu", "Staff@123")
    empty_dash = client.get("/staff/dashboard")
    assert b"No tasks assigned" in empty_dash.data
    assert client.get(f"/staff/complaints/{cid}").status_code == 403
    client.post("/logout")

    # K. Das views task detail (must not expose student email/phone)
    login_as(client, "kdas@fixmycampus.edu", "Staff@123")
    detail = client.get(f"/staff/complaints/{cid}")
    assert detail.status_code == 200
    assert b"riya@student.edu" not in detail.data
    assert b"555-0301" not in detail.data

    start_resp = client.post(
        f"/staff/complaints/{cid}/start",
        data={"notes": "Inspecting fan capacitor."},
        follow_redirects=True,
    )
    assert b"In progress" in start_resp.data

    note_resp = client.post(
        f"/staff/complaints/{cid}/note",
        data={"notes": "Replaced faulty 2.5uF capacitor."},
        follow_redirects=True,
    )
    assert b"Progress note added" in note_resp.data

    # Short resolution note (< 10 chars) must be rejected
    short_res = client.post(
        f"/staff/complaints/{cid}/resolve",
        data={"resolution_notes": "Fixed."},
        follow_redirects=True,
    )
    assert b"10 to 1,000 characters" in short_res.data

    res_resp = client.post(
        f"/staff/complaints/{cid}/resolve",
        data={
            "resolution_notes": "Fan tested at all speeds and working normally.",
            "completion_photo": (io.BytesIO(make_png_bytes((20, 200, 90))), "done.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"marked as Resolved" in res_resp.data

    # Staff cannot close or submit student feedback
    assert client.post(f"/student/complaints/{cid}/confirm").status_code == 403
    assert client.post(f"/student/complaints/{cid}/feedback").status_code == 403

    # Completed view shows resolved task and Resolved today counter >= 1
    completed_view = client.get("/staff/dashboard?view=completed")
    assert b"FMC-0001" in completed_view.data
    assert b"Resolved today" in completed_view.data
