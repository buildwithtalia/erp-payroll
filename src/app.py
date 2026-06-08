"""Payroll microservice — Neon-backed.

Depends on:
  - HR service (HR_SERVICE_URL) to resolve employee data
  - Accounting service (ACCOUNTING_SERVICE_URL) to record payroll expenses
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import date as date_type, datetime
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
        "payPeriodStart": p.pay_period_start.isoformat() if p.pay_period_start else None,
        "payPeriodEnd": p.pay_period_end.isoformat() if p.pay_period_end else None,
        "grossPay": _f(p.gross_pay),
        "deductions": _f(p.deductions),
        "taxWithheld": _f(p.tax_withheld),
        "netPay": _f(p.net_pay),
        "status": p.status,
        "processedAt": p.processed_at.isoformat() + "Z" if p.processed_at else None,
        "approvedAt": p.approved_at.isoformat() + "Z" if p.approved_at else None,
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
        resp = http.get(f"{HR_SERVICE_URL}/api/hr/employees/{employee_id}", timeout=3)
        if resp.status_code == 200:
            return resp.json().get("data")
    except Exception:
        pass
    return None


def _record_expense(description: str, amount: float) -> None:
    try:
        http.post(
            f"{ACCOUNTING_SERVICE_URL}/api/accounting/journal-entries",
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


def create_app() -> Flask:
    app = Flask(__name__)
    init_db(app)
    app.register_blueprint(make_health_blueprint("payroll-service"))

    @app.post("/api/payroll/process")
    def process_payroll():
        data = request.get_json() or {}
        employee_id = data.get("employeeId")
        gross_pay = float(data.get("grossPay", 6250))
        deductions = float(data.get("deductions", 1000))
        tax_withheld = round(gross_pay * 0.20, 2)
        net_pay = round(gross_pay - deductions - tax_withheld, 2)

        record = PayrollRecord(
            id=_new_id("pay"),
            employee_id=employee_id,
            pay_period_start=_parse_date(data.get("payPeriodStart")),
            pay_period_end=_parse_date(data.get("payPeriodEnd")),
            gross_pay=gross_pay,
            deductions=deductions,
            tax_withheld=tax_withheld,
            net_pay=net_pay,
            status="pending",
            processed_at=datetime.utcnow(),
        )
        db.session.add(record)
        db.session.commit()

        # Cross-service call: record expense in Accounting (fire-and-forget)
        _record_expense(f"Payroll expense for employee {employee_id}", gross_pay)

        return success(serialize_payroll(record), 201)

    @app.post("/api/payroll/process-batch")
    def process_batch_payroll():
        data = request.get_json() or {}
        employee_ids = data.get("employeeIds", [])
        results = []
        for eid in employee_ids:
            results.append({"employeeId": eid, "status": "processed", "netPay": 5000})
        batch = {
            "batchId": _new_id("batch"),
            "totalProcessed": len(employee_ids),
            "results": results,
        }
        return success(batch, 202)

    @app.post("/api/payroll/<payroll_id>/approve")
    def approve_payroll(payroll_id):
        rec = db.session.get(PayrollRecord, payroll_id)
        if not rec:
            return error("PAYROLL_NOT_FOUND", f"Payroll record {payroll_id} not found", status_code=404)
        rec.status = "approved"
        rec.approved_at = datetime.utcnow()
        db.session.commit()
        return success({
            **serialize_payroll(rec),
            "message": "Payroll approved successfully",
        })

    @app.get("/api/payroll")
    def get_all_payroll():
        page = int(request.args.get("page", 1))
        limit = int(request.args.get("limit", 10))
        rows = [serialize_payroll(p) for p in PayrollRecord.query.all()]
        return success(_paginate(rows, page, limit))

    @app.get("/api/payroll/<payroll_id>")
    def get_payroll_by_id(payroll_id):
        rec = db.session.get(PayrollRecord, payroll_id)
        if not rec:
            return error("PAYROLL_NOT_FOUND", f"Payroll record {payroll_id} not found", status_code=404)
        return success(serialize_payroll(rec))

    @app.get("/api/payroll/employee/<employee_id>")
    def get_employee_payroll_history(employee_id):
        page = int(request.args.get("page", 1))
        limit = int(request.args.get("limit", 10))
        rows = [serialize_payroll(p) for p in PayrollRecord.query.filter_by(employee_id=employee_id).all()]
        return success(_paginate(rows, page, limit))

    @app.errorhandler(404)
    def not_found(_):
        return error("NOT_FOUND", "Endpoint not found", status_code=404)

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 3012)), debug=False)
