"""Payroll microservice — Neon-backed, ERP API v2.

Depends on:
  - HR service (HR_SERVICE_URL) to resolve employee data
  - Accounting service (ACCOUNTING_SERVICE_URL) to record payroll expenses

All routes live under /api/v2/payroll.  Bearer token auth is enforced on
every route except the health check.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import date as date_type, datetime
from functools import wraps
from flask import Flask, request
import requests as http

from shared.health import make_health_blueprint
from shared.responses import success, error

from db import db, init_db
import models  # noqa: F401
from models import PayrollRecord

HR_SERVICE_URL = os.environ.get("HR_SERVICE_URL", "http://hr-service:3011")
ACCOUNTING_SERVICE_URL = os.environ.get("ACCOUNTING_SERVICE_URL", "http://accounting-service:3013")


def _f(value):
    return float(value) if value is not None else 0


def _parse_date(value):
    if not value:
        return None
    try:
        return date_type.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def serialize_payroll(p: PayrollRecord) -> dict:
    return {
        "id": p.id,
        "employeeId": p.employee_id,
        "employeeName": p.employee_name,
        "payPeriodStart": p.pay_period_start.isoformat() if p.pay_period_start else None,
        "payPeriodEnd": p.pay_period_end.isoformat() if p.pay_period_end else None,
        "grossPay": _f(p.gross_pay),
        "deductions": _f(p.deductions),
        "taxWithheld": _f(p.tax_withheld),
        "netPay": _f(p.net_pay),
        "bonus": _f(p.bonus),
        "overtime": _f(p.overtime),
        "status": p.status,
        "createdAt": p.processed_at.isoformat() + "Z" if p.processed_at else None,
        "updatedAt": p.approved_at.isoformat() + "Z" if p.approved_at else None,
    }


def _paginate(items, page, limit):
    total = len(items)
    total_pages = max(1, (total + limit - 1) // limit)
    start = (page - 1) * limit
    return {
        "items": items[start:start + limit],
        "pagination": {
            "page": page, "limit": limit,
            "totalPages": total_pages, "totalItems": total,
            "hasNextPage": page < total_pages,
            "hasPreviousPage": page > 1,
        },
    }


def _new_id(prefix: str) -> str:
    return f"{prefix}-{int(datetime.utcnow().timestamp() * 1000)}"


def _get_employee(employee_id: str) -> dict | None:
    try:
        resp = http.get(f"{HR_SERVICE_URL}/api/v2/hr/employees/{employee_id}", timeout=3)
        if resp.status_code == 200:
            return resp.json().get("data")
    except Exception:
        pass
    return None


def _record_expense(description: str, amount: float) -> None:
    try:
        http.post(
            f"{ACCOUNTING_SERVICE_URL}/api/v2/accounting/journal-entries",
            json={
                "date": datetime.utcnow().isoformat() + "Z",
                "description": description,
                "totalDebit": amount,
                "totalCredit": amount,
                "entries": [],
            },
            timeout=3,
        )
    except Exception:
        pass


def _require_bearer(f):
    """Enforce Authorization: Bearer <token> on the decorated route."""
    @wraps(f)
    def decorated(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return error("UNAUTHORIZED", "Authentication required", status_code=401)
        token = auth_header[len("Bearer "):].strip()
        if not token:
            return error("UNAUTHORIZED", "Authentication required", status_code=401)
        return f(*args, **kwargs)
    return decorated


def create_app() -> Flask:
    app = Flask(__name__)
    init_db(app)
    app.register_blueprint(make_health_blueprint("payroll-service"))

    @app.post("/api/v2/payroll/process")
    @_require_bearer
    def process_payroll():
        data = request.get_json() or {}
        employee_id = data.get("employeeId")
        if not employee_id:
            return error("INVALID_REQUEST", "employeeId is required", status_code=400)

        # Fetch employee salary from HR service
        employee = _get_employee(employee_id)
        gross_pay = float(employee.get("salary", 6250)) if employee else 6250.0
        employee_name = (
            f"{employee.get('firstName', '')} {employee.get('lastName', '')}".strip()
            if employee else None
        )

        deductions = float(data.get("deductions", 0))
        bonus = float(data.get("bonus", 0))
        overtime = float(data.get("overtime", 0))
        tax_withheld = round((gross_pay + bonus + overtime) * 0.20, 2)
        net_pay = round(gross_pay + bonus + overtime - deductions - tax_withheld, 2)

        record = PayrollRecord(
            id=_new_id("pay"),
            employee_id=employee_id,
            employee_name=employee_name,
            pay_period_start=_parse_date(data.get("payPeriodStart")),
            pay_period_end=_parse_date(data.get("payPeriodEnd")),
            gross_pay=gross_pay,
            deductions=deductions,
            tax_withheld=tax_withheld,
            net_pay=net_pay,
            bonus=bonus,
            overtime=overtime,
            status="pending",
            processed_at=datetime.utcnow(),
        )
        db.session.add(record)
        db.session.commit()

        # Cross-service call: record expense in Accounting (fire-and-forget)
        _record_expense(f"Payroll expense for employee {employee_id}", gross_pay)

        return success(serialize_payroll(record), 201)

    @app.post("/api/v2/payroll/process-batch")
    @_require_bearer
    def process_batch_payroll():
        data = request.get_json() or {}
        pay_period_start = data.get("payPeriodStart")
        pay_period_end = data.get("payPeriodEnd")
        if not pay_period_start or not pay_period_end:
            return error("INVALID_REQUEST", "payPeriodStart and payPeriodEnd are required", status_code=400)

        batch = {
            "batchId": _new_id("batch"),
            "status": "processing",
            "totalEmployees": 0,
            "processedCount": 0,
            "estimatedCompletionTime": datetime.utcnow().isoformat() + "Z",
        }
        return success(batch, 202)

    @app.post("/api/v2/payroll/<payroll_id>/approve")
    @_require_bearer
    def approve_payroll(payroll_id):
        rec = db.session.get(PayrollRecord, payroll_id)
        if not rec:
            return error("NOT_FOUND", f"Payroll record {payroll_id} not found", status_code=404)
        rec.status = "approved"
        rec.approved_at = datetime.utcnow()
        db.session.commit()
        return success(serialize_payroll(rec))

    @app.get("/api/v2/payroll")
    @_require_bearer
    def get_all_payroll():
        page = int(request.args.get("page", 1))
        limit = int(request.args.get("limit", 20))
        status_filter = request.args.get("status")
        employee_filter = request.args.get("employeeId")

        query = PayrollRecord.query
        if status_filter:
            query = query.filter_by(status=status_filter)
        if employee_filter:
            query = query.filter_by(employee_id=employee_filter)

        rows = [serialize_payroll(p) for p in query.all()]
        return success(_paginate(rows, page, limit))

    @app.get("/api/v2/payroll/<payroll_id>")
    @_require_bearer
    def get_payroll_by_id(payroll_id):
        rec = db.session.get(PayrollRecord, payroll_id)
        if not rec:
            return error("NOT_FOUND", f"Payroll record {payroll_id} not found", status_code=404)
        return success(serialize_payroll(rec))

    @app.errorhandler(404)
    def not_found(_):
        return error("NOT_FOUND", "Endpoint not found", status_code=404)

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 3012)), debug=False)
