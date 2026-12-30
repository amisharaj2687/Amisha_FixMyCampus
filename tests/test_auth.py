"""Authentication, registration validation, active-account, and role authorization tests."""

from __future__ import annotations

from models import User, db
from tests.conftest import login_as


def test_student_registration_validation_and_login(client, app) -> None:
    # Password < 8 chars must be rejected
    short_pw = client.post(
        "/register",
        data={
            "name": "  Aarav Patel  ",
            "email": "AARAV@STUDENT.EDU",
            "password": "short",
            "confirm_password": "short",
        },
        follow_redirects=True,
    )
    assert b"at least 8 characters" in short_pw.data

    # Valid registration trims name and stores lowercase email
    resp = client.post(
        "/register",
        data={
            "name": "  Aarav Patel  ",
            "email": "  AARAV@STUDENT.EDU  ",
            "password": "Password123",
            "confirm_password": "Password123",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Account created successfully" in resp.data

    with app.app_context():
        created = User.query.filter_by(email="aarav@student.edu").first()
        assert created is not None
        assert created.name == "Aarav Patel"
        assert created.role == "student"

    login_resp = login_as(client, "aarav@student.edu", "Password123")
    assert login_resp.status_code == 200
    assert b"My complaints" in login_resp.data
    assert b"You have no complaints yet" in login_resp.data
    assert "no-store" in login_resp.headers.get("Cache-Control", "")


def test_student_cannot_access_admin_or_staff(client) -> None:
    login_as(client, "riya@student.edu", "Student@123")
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/staff/dashboard").status_code == 403


def test_signout_requires_new_signin(client) -> None:
    login_as(client, "riya@student.edu", "Student@123")
    out = client.post("/logout", follow_redirects=False)
    assert out.status_code == 302
    protected = client.get("/student/dashboard", follow_redirects=False)
    assert protected.status_code == 302
    assert "/login" in protected.headers["Location"]


def test_inactive_account_cannot_login(client, app) -> None:
    with app.app_context():
        student = User.query.filter_by(email="riya@student.edu").first()
        student.active = False
        db.session.commit()

    resp = login_as(client, "riya@student.edu", "Student@123")
    assert b"deactivated" in resp.data
    assert client.get("/student/dashboard").status_code == 302


def test_profile_and_password_update(client) -> None:
    login_as(client, "riya@student.edu", "Student@123")
    prof_resp = client.post(
        "/profile",
        data={
            "name": "Riya S.",
            "department_or_specialty": "CSE",
            "phone": "555-1234",
            "submit": "Update Profile",
        },
        follow_redirects=True,
    )
    assert b"Profile updated successfully" in prof_resp.data

    pw_resp = client.post(
        "/profile/password",
        data={
            "current_password": "Student@123",
            "new_password": "NewPassword@456",
            "confirm_password": "NewPassword@456",
        },
        follow_redirects=True,
    )
    assert b"Password changed successfully" in pw_resp.data
