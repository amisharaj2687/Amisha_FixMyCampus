"""End-to-end complaint lifecycle tests covering Wireframes 04-07, reopening, and notifications."""

from __future__ import annotations

import io

from models import Category, Complaint, User, db
from tests.conftest import login_as, make_png_bytes


def test_complete_lifecycle_including_confirm_without_rating_reopen_and_second_repair(
    client, app
) -> None:
    with app.app_context():
        c = Complaint.query.filter_by(reference_code="FMC-0001").first()
        elec_cat = Category.query.filter_by(name="Electrical").first()
        kdas = User.query.filter_by(email="kdas@fixmycampus.edu").first()
        asen = User.query.filter_by(email="asen@fixmycampus.edu").first()
        cid, original_ref = c.id, c.reference_code
        elec_id, kdas_id, asen_id = elec_cat.id, kdas.id, asen.id

    # Admin assigns K. Das
    login_as(client, "admin@fixmycampus.edu", "Admin@123")
    client.post(
        f"/admin/complaints/{cid}/assign",
        data={"category_id": elec_id, "priority": "Medium", "staff_id": kdas_id},
    )
    client.post("/logout")

    # K. Das starts repair and resolves
    login_as(client, "kdas@fixmycampus.edu", "Staff@123")
    client.post(f"/staff/complaints/{cid}/start", data={"notes": "Opening fan housing"})
    dup_start = client.post(
        f"/staff/complaints/{cid}/start",
        data={"notes": "Duplicate start"},
        follow_redirects=True,
    )
    assert b"Cannot start repair" in dup_start.data

    client.post(
        f"/staff/complaints/{cid}/resolve",
        data={
            "resolution_notes": "Tightened wiring connector.",
            "completion_photo": (io.BytesIO(make_png_bytes()), "repair1.png"),
        },
        content_type="multipart/form-data",
    )
    client.post("/logout")

    # Student views Updates (unread first), confirms repair WITHOUT rating (allowed!)
    login_as(client, "riya@student.edu", "Student@123")
    updates = client.get("/notifications/")
    assert updates.status_code == 200
    assert b"Review repair" in updates.data

    conf_resp = client.post(
        f"/student/complaints/{cid}/confirm",
        data={"rating": "", "notes": "Spinning smoothly now."},
        follow_redirects=True,
    )
    assert b"confirmed and closed" in conf_resp.data

    # Duplicate confirm reloads current state instead of recording a second response
    dup_conf = client.post(
        f"/student/complaints/{cid}/confirm",
        data={"rating": "", "notes": "Duplicate"},
        follow_redirects=True,
    )
    assert b"Reloaded current state" in dup_conf.data

    # Reopen via GET page + POST form
    reopen_page = client.get(f"/student/complaints/{cid}/reopen")
    assert reopen_page.status_code == 200
    assert b"What still needs attention?" in reopen_page.data

    reopen_resp = client.post(
        f"/student/complaints/{cid}/reopen",
        data={"reason": "Fan stopped working again after 2 hours."},
        follow_redirects=True,
    )
    assert b"reopened with the same reference ID" in reopen_resp.data

    with app.app_context():
        reloaded = db.session.get(Complaint, cid)
        assert reloaded.id == cid
        assert reloaded.reference_code == original_ref
        assert reloaded.status == "Reopened"
        assert reloaded.resolution_notes == "Tightened wiring connector."
        assert reloaded.completion_photo_filename is not None
        assert len(reloaded.history) == 6
    client.post("/logout")

    # Admin assigns A. Sen (matching Electrical) for second repair
    login_as(client, "admin@fixmycampus.edu", "Admin@123")
    client.post(
        f"/admin/complaints/{cid}/assign",
        data={"category_id": elec_id, "priority": "High", "staff_id": asen_id},
    )
    client.post("/logout")

    login_as(client, "asen@fixmycampus.edu", "Staff@123")
    client.post(f"/staff/complaints/{cid}/start", data={"notes": "Replacing motor unit"})
    client.post(
        f"/staff/complaints/{cid}/resolve",
        data={"resolution_notes": "Installed new motor assembly."},
    )
    client.post("/logout")

    # Student confirms WITH rating inside confirm form (feedback stored once)
    login_as(client, "riya@student.edu", "Student@123")
    client.post(
        f"/student/complaints/{cid}/confirm",
        data={"rating": "5", "notes": "Second repair fixed it completely!"},
    )

    # Duplicate feedback must be rejected
    dup_fb = client.post(
        f"/student/complaints/{cid}/feedback",
        data={"rating": 4, "comment": "Again"},
        follow_redirects=True,
    )
    assert b"already been submitted" in dup_fb.data

    with app.app_context():
        final = db.session.get(Complaint, cid)
        assert final.status == "Closed"
        assert final.reference_code == original_ref
        assert final.feedback is not None
        assert final.feedback.rating == 5
        actions = [h.action for h in final.history]
        assert "Repair Resolved" in actions
        assert "Complaint Reopened" in actions
        assert len(actions) == 10
