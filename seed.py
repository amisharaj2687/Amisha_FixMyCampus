"""Database seeding script for initial tables and fictional demo accounts."""

from __future__ import annotations

from models import ActivityHistory, Building, Category, Complaint, Notification, User, db


def seed_initial_data() -> None:
    """Populate initial campus data idempotently when tables are empty."""
    if User.query.first() is not None:
        return

    admin = User(
        name="Campus Admin",
        email="admin@fixmycampus.edu",
        role="admin",
        department_or_specialty="Facilities Management",
        phone="555-0100",
        active=True,
    )
    admin.set_password("Admin@123")

    staff_1 = User(
        name="K. Das",
        email="kdas@fixmycampus.edu",
        role="staff",
        department_or_specialty="Electrical",
        phone="555-0201",
        active=True,
    )
    staff_1.set_password("Staff@123")

    staff_2 = User(
        name="M. Ali",
        email="mali@fixmycampus.edu",
        role="staff",
        department_or_specialty="Plumbing",
        phone="555-0202",
        active=True,
    )
    staff_2.set_password("Staff@123")

    staff_3 = User(
        name="A. Sen",
        email="asen@fixmycampus.edu",
        role="staff",
        department_or_specialty="Electrical",
        phone="555-0203",
        active=True,
    )
    staff_3.set_password("Staff@123")

    student_1 = User(
        name="Riya Sharma",
        email="riya@student.edu",
        role="student",
        department_or_specialty="Computer Science",
        phone="555-0301",
        active=True,
    )
    student_1.set_password("Student@123")

    db.session.add_all([admin, staff_1, staff_2, staff_3, student_1])
    db.session.flush()

    categories = [
        Category(name="Electrical", description="Lights, fans, outlets, switches, breakers"),
        Category(name="Plumbing", description="Leaks, taps, drains, restrooms, water supply"),
        Category(name="Furniture", description="Desks, chairs, doors, windows, locks"),
        Category(name="IT & Technical", description="Wi-Fi, projectors, lab PCs, AV systems"),
        Category(name="Sanitation", description="Washrooms, waste bins, deep cleaning"),
        Category(name="Civil", description="Masonry, flooring, roofing, plastering"),
        Category(name="Others", description="General campus maintenance requests"),
    ]
    db.session.add_all(categories)

    buildings = [
        Building(name="Academic Block A", code="ABA", description="Main lecture halls and labs"),
        Building(name="Academic Block B", code="ABB", description="Engineering workshops"),
        Building(name="Central Library", code="LIB", description="Study rooms and archives"),
        Building(name="Student Hostel North", code="SHN", description="Residential hostel wing"),
    ]
    db.session.add_all(buildings)
    db.session.flush()

    sample = Complaint(
        reference_code="FMC-0001",
        title="Classroom ceiling fan not working",
        description="The front-row ceiling fan in Room 204 makes a humming noise and does not spin.",
        location_detail="Room 204, 2nd Floor",
        building_id=buildings[0].id,
        category_id=categories[0].id,
        student_id=student_1.id,
        priority="Medium",
        status="Pending",
    )
    db.session.add(sample)
    db.session.flush()

    db.session.add(
        ActivityHistory(
            complaint_id=sample.id,
            actor_id=student_1.id,
            action="Complaint Submitted",
            from_status=None,
            to_status="Pending",
            notes="Initial student complaint submitted.",
        )
    )
    db.session.add(
        Notification(
            user_id=admin.id,
            complaint_id=sample.id,
            message="New complaint FMC-0001 submitted by Riya Sharma.",
        )
    )
    db.session.commit()


if __name__ == "__main__":
    from app import create_app

    app = create_app()
    with app.app_context():
        seed_initial_data()
        print("Seeded FixMyCampus database successfully.")
