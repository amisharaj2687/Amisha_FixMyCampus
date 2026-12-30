"""Admin queue, matching, people/category continuity, reports, and CSV tests."""

from __future__ import annotations

from datetime import timedelta

from models import Building, Category, Complaint, User, db, utc_now
from routes.admin import suggest_lowest_workload_staff
from tests.conftest import login_as


def test_admin_matching_reassign_active_work_guard_and_csv(client, app) -> None:
    login_as(client, "admin@fixmycampus.edu", "Admin@123")

    create_resp = client.post(
        "/admin/users",
        data={
            "name": "N. Rao",
            "email": "nrao@fixmycampus.edu",
            "role": "staff",
            "department_or_specialty": "IT & Technical",
            "phone": "555-0299",
            "password": "StaffPassword1",
        },
        follow_redirects=True,
    )
    assert b"Created staff account for N. Rao" in create_resp.data

    with app.app_context():
        c = Complaint.query.filter_by(reference_code="FMC-0001").first()
        elec_cat = Category.query.filter_by(name="Electrical").first()
        plumb_cat = Category.query.filter_by(name="Plumbing").first()
        asen = User.query.filter_by(email="asen@fixmycampus.edu").first()
        kdas = User.query.filter_by(email="kdas@fixmycampus.edu").first()
        mali = User.query.filter_by(email="mali@fixmycampus.edu").first()
        cid = c.id
        elec_id, plumb_id = elec_cat.id, plumb_cat.id
        asen_id, kdas_id, mali_id = asen.id, kdas.id, mali.id

        # Lowest workload tie-breaker by name: A. Sen < K. Das (both 0 active)
        suggested_initial = suggest_lowest_workload_staff(category=elec_cat)
        assert suggested_initial is not None
        assert suggested_initial.staff.id == asen_id

    # Non-matching worker (M. Ali = Plumbing) rejected for Electrical
    mismatch = client.post(
        f"/admin/complaints/{cid}/assign",
        data={"category_id": elec_id, "priority": "Medium", "staff_id": mali_id, "reason": "Test"},
        follow_redirects=True,
    )
    assert b"does not match" in mismatch.data

    # Assign FMC-0001 to A. Sen (Electrical)
    assign_resp = client.post(
        f"/admin/complaints/{cid}/assign",
        data={"category_id": elec_id, "priority": "High", "staff_id": asen_id, "reason": "Check fan"},
        follow_redirects=True,
    )
    assert b"assigned to A. Sen" in assign_resp.data

    # Lowest workload suggestion for Electrical now picks K. Das (0 active vs A. Sen 1 active)
    with app.app_context():
        elec_cat = db.session.get(Category, elec_id)
        suggested_next = suggest_lowest_workload_staff(category=elec_cat)
        assert suggested_next is not None
        assert suggested_next.staff.id == kdas_id

    # Cannot disable worker or change category while Assigned/In progress jobs exist
    disable_blocked = client.post(f"/admin/users/{asen_id}/toggle", follow_redirects=True)
    assert b"Transfer all Assigned and In progress jobs" in disable_blocked.data

    cat_change_blocked = client.post(
        f"/admin/users/{asen_id}/edit",
        data={"name": "A. Sen", "department_or_specialty": "Plumbing"},
        follow_redirects=True,
    )
    assert b"Transfer all Assigned and In progress jobs" in cat_change_blocked.data

    # Reassignment without reason fails
    bad_reassign = client.post(
        f"/admin/complaints/{cid}/assign",
        data={"category_id": elec_id, "priority": "High", "staff_id": kdas_id, "reason": ""},
        follow_redirects=True,
    )
    assert b"reassignment reason is required" in bad_reassign.data

    # Reassignment to matching worker (K. Das) with reason records both IDs
    good_reassign = client.post(
        f"/admin/complaints/{cid}/assign",
        data={
            "category_id": elec_id,
            "priority": "High",
            "staff_id": kdas_id,
            "reason": "A. Sen on emergency call",
        },
        follow_redirects=True,
    )
    assert b"assigned to K. Das" in good_reassign.data
    assert f"ID {asen_id}".encode() in good_reassign.data
    assert f"ID {kdas_id}".encode() in good_reassign.data

    # Changing category to Plumbing removes K. Das and requires reassignment
    triage_resp = client.post(
        f"/admin/complaints/{cid}/triage",
        data={"category_id": plumb_id, "priority": "Critical"},
        follow_redirects=True,
    )
    assert b"Priority/category updated" in triage_resp.data
    with app.app_context():
        reloaded = db.session.get(Complaint, cid)
        assert reloaded.assigned_staff_id is None
        assert reloaded.status == "Pending"
        assert reloaded.description.startswith("The front-row ceiling fan")

    # Old worker (A. Sen) cannot access task after reassignment
    client.post("/logout")
    login_as(client, "asen@fixmycampus.edu", "Staff@123")
    assert client.get(f"/staff/complaints/{cid}").status_code == 403
    client.post("/logout")

    # Filtered CSV export omits student contact details/notes and respects filters
    login_as(client, "admin@fixmycampus.edu", "Admin@123")
    csv_resp = client.get(f"/admin/reports/export.csv?category_id={plumb_id}")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.content_type
    assert b"ID,Category,Building,Priority,Status,Created At,Latest Resolution At" in csv_resp.data
    assert b"FMC-0001" in csv_resp.data
    assert b"riya@student.edu" not in csv_resp.data
    assert b"555-0301" not in csv_resp.data

    # CSV with zero matches returns headers only
    empty_csv = client.get("/admin/reports/export.csv?date_from=2099-01-01")
    lines = empty_csv.data.decode("utf-8").strip().splitlines()
    assert len(lines) == 1


def test_admin_categories_and_last_admin_protection(client, app) -> None:
    login_as(client, "admin@fixmycampus.edu", "Admin@123")

    # Duplicate category rejected
    dup_cat = client.post(
        "/admin/categories",
        data={"name": "electrical", "description": ""},
        follow_redirects=True,
    )
    assert b"already exists" in dup_cat.data

    # Blank category rejected
    blank_cat = client.post(
        "/admin/categories",
        data={"name": "   ", "description": ""},
        follow_redirects=True,
    )
    assert b"valid category name" in blank_cat.data

    # Rename & retire Furniture; retired category hidden from student new complaint dropdown
    with app.app_context():
        furn = Category.query.filter_by(name="Furniture").first()
        furn_id = furn.id
        admin_user = User.query.filter_by(email="admin@fixmycampus.edu").first()
        admin_id = admin_user.id

    ren = client.post(
        f"/admin/categories/{furn_id}/rename",
        data={"name": "Carpentry & Furniture"},
        follow_redirects=True,
    )
    assert b"renamed to" in ren.data

    retire = client.post(f"/admin/categories/{furn_id}/toggle", follow_redirects=True)
    assert b"retired" in retire.data

    # Cannot disable own/last active admin
    self_disable = client.post(f"/admin/users/{admin_id}/toggle", follow_redirects=True)
    assert b"cannot deactivate your own" in self_disable.data

    client.post("/logout")
    login_as(client, "riya@student.edu", "Student@123")
    new_form = client.get("/student/complaints/new")
    assert b"Carpentry &amp; Furniture" not in new_form.data


def test_admin_queue_priority_order_pagination_and_no_match(client, app) -> None:
    login_as(client, "admin@fixmycampus.edu", "Admin@123")

    with app.app_context():
        student = User.query.filter_by(email="riya@student.edu").first()
        it_cat = Category.query.filter_by(name="IT & Technical").first()
        bld = Building.query.first()
        now = utc_now()

        crit = Complaint(
            reference_code="FMC-0010",
            title="Critical server room leak",
            description="Water dripping near main campus network rack.",
            location_detail="Server Room B1",
            building_id=bld.id,
            category_id=it_cat.id,
            student_id=student.id,
            priority="Critical",
            status="Pending",
            created_at=now - timedelta(hours=3),
        )
        low = Complaint(
            reference_code="FMC-0011",
            title="Low priority chipped paint",
            description="Minor paint scuff near hallway.",
            location_detail="Corridor 1",
            building_id=bld.id,
            category_id=it_cat.id,
            student_id=student.id,
            priority="Low",
            status="Pending",
            created_at=now - timedelta(hours=5),
        )
        db.session.add_all([low, crit])
        db.session.commit()
        crit_id = crit.id

    queue = client.get("/admin/dashboard?per_page=2&page=1")
    html = queue.data.decode("utf-8")
    assert queue.status_code == 200
    assert "Showing 1&ndash;2 of 3" in html
    assert html.index("FMC-0010") < html.index("FMC-0001")

    page2 = client.get("/admin/dashboard?per_page=2&page=2")
    assert b"FMC-0011" in page2.data

    no_match_detail = client.get(f"/admin/complaints/{crit_id}")
    assert b"No matching worker available" in no_match_detail.data

    # Reports page shows N/A mean time when no resolved/closed cases exist
    report = client.get("/admin/reports/")
    assert b"N/A" in report.data

