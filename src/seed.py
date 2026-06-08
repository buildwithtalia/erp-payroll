"""Seed initial payroll records into Neon."""
from __future__ import annotations

from datetime import date, datetime

from app import create_app
from db import db
from models import PayrollRecord


def seed() -> None:
    app = create_app()
    with app.app_context():
        db.session.query(PayrollRecord).delete()
        db.session.add_all([
            PayrollRecord(id="pay-001", employee_id="emp-001",
                          pay_period_start=date(2026, 5, 1), pay_period_end=date(2026, 5, 31),
                          gross_pay=7_916, deductions=1_200, tax_withheld=1_583, net_pay=5_133,
                          status="approved", processed_at=datetime(2026, 6, 1, 9, 0),
                          approved_at=datetime(2026, 6, 1, 10, 0)),
            PayrollRecord(id="pay-002", employee_id="emp-002",
                          pay_period_start=date(2026, 5, 1), pay_period_end=date(2026, 5, 31),
                          gross_pay=6_250, deductions=1_000, tax_withheld=1_250, net_pay=4_000,
                          status="approved", processed_at=datetime(2026, 6, 1, 9, 0),
                          approved_at=datetime(2026, 6, 1, 10, 0)),
            PayrollRecord(id="pay-003", employee_id="emp-003",
                          pay_period_start=date(2026, 5, 1), pay_period_end=date(2026, 5, 31),
                          gross_pay=5_416, deductions=900, tax_withheld=1_083, net_pay=3_433,
                          status="pending", processed_at=datetime(2026, 6, 1, 9, 0)),
        ])
        db.session.commit()
        print("Payroll seed complete.")


if __name__ == "__main__":
    seed()
