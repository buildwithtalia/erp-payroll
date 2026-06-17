"""Payroll service tables (prefixed payroll_*)."""
from __future__ import annotations

from db import db


class PayrollRecord(db.Model):
    __tablename__ = "payroll_records"
    id = db.Column(db.String, primary_key=True)
    employee_id = db.Column(db.String, index=True)
    pay_period_start = db.Column(db.Date)
    pay_period_end = db.Column(db.Date)
    gross_pay = db.Column(db.Numeric(12, 2))
    deductions = db.Column(db.Numeric(12, 2))
    tax_withheld = db.Column(db.Numeric(12, 2))
    net_pay = db.Column(db.Numeric(12, 2))
    bonus = db.Column(db.Numeric(12, 2), default=0)
    overtime = db.Column(db.Numeric(12, 2), default=0)
    overtime_pay = db.Column(db.Numeric(12, 2), default=0)
    status = db.Column(db.String, default="pending")
    payment_date = db.Column(db.Date)
    payment_method = db.Column(db.String)
    approved_by = db.Column(db.String)
    processed_at = db.Column(db.DateTime)
    approved_at = db.Column(db.DateTime)
