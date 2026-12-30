"""Student dashboard, complaint submission, photo validation, and isolation tests."""

from __future__ import annotations

import io

from models import Building, Category, Complaint, Notification
from tests.conftest import login_as, make_png_bytes


def test_student_submit_with_valid_photo_receipt_and_search(client, app) -> None:
    login_as(client, "riya@student.edu", "Student@123")
    with app.app_context():
        cat = Category.query.first()
        bld = Building.query.first()
        cat_id, bld_id = cat.id, bld.id

    resp = client.post(
        "/student/complaints/new",
        data={
            "title": "  Projector HDMI cable broken  ",
            "category_id": cat_id,
            "building_id": bld_id,
            "location_detail": "West stairwell",
            "description": "HDMI cable in Lecture Hall 101 has bent pins and no display signal.",
            "photo": (io.BytesIO(make_png_bytes()), "broken.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"FMC-0002" in resp.data

    with app.app_context():
        receipt = Notification.query.filter(
            Notification.message.ilike("%Receipt: Your complaint FMC-0002%")
        ).first()
        assert receipt is not None

    search_resp = client.get("/student/dashboard?q=FMC-0002")
    assert b"Projector HDMI cable broken" in search_resp.data

    empty_filter = client.get("/student/dashboard?q=nonexistent_xyz")
    assert b"Clear filters" in empty_filter.data


def test_invalid_photo_and_trimmed_field_validation_preserves_text(client, app) -> None:
    login_as(client, "riya@student.edu", "Student@123")
    with app.app_context():
        cat = Category.query.first()
        bld = Building.query.first()
        cat_id, bld_id = cat.id, bld.id

    # Trimmed title < 5 chars rejected while keeping description text
    short_title = client.post(
        "/student/complaints/new",
        data={
            "title": "   abc   ",
            "category_id": cat_id,
            "building_id": bld_id,
            "location_detail": "Room 204",
            "description": "Valid description text that should remain visible.",
        },
        follow_redirects=True,
    )
    assert b"Short title must be 5 to 100 characters" in short_title.data
    assert b"Valid description text that should remain visible." in short_title.data

    resp = client.post(
        "/student/complaints/new",
        data={
            "title": "Broken switch",
            "category_id": cat_id,
            "building_id": bld_id,
            "location_detail": "Lab 2",
            "description": "Light switch near the main door is loose and sparking.",
            "photo": (io.BytesIO(b"not-a-valid-image"), "fake.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"not a valid JPEG or PNG image" in resp.data
    assert b"Light switch near the main door is loose and sparking." in resp.data


def test_student_cannot_access_other_student_complaint(client, app) -> None:
    client.post(
        "/register",
        data={
            "name": "Other Student",
            "email": "other@student.edu",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    login_as(client, "other@student.edu", "Password123")
    with app.app_context():
        c = Complaint.query.filter_by(reference_code="FMC-0001").first()
        cid = c.id
    assert client.get(f"/student/complaints/{cid}").status_code == 403
