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
from shared import localization as l10n

from db import db, init_db
import models  # noqa: F401
from models import PayrollRecord

HR_SERVICE_URL = os.environ.get("HR_SERVICE_URL", "http://hr-service:3011")
ACCOUNTING_SERVICE_URL = os.environ.get("ACCOUNTING_SERVICE_URL", "http://accounting-service:3013")


def _f(value):
    return float(value) if value is not None else 0


# Money-bearing fields on a payroll record, used to attach localized currency data.
_PAYROLL_MONEY_FIELDS = ["grossPay", "deductions", "taxWithheld", "netPay", "bonus", "overtimePay"]


def _active_locale():
    """Resolve the request's locale, tolerant of no request context."""
    try:
        return l10n.resolve_locale_from_request(request)
    except RuntimeError:
        return None


def _localize(record, money_fields):
    """Attach a localization block resolved from the current request, if any."""
    locale = _active_locale()
    if not locale:
        return record
    return l10n.localize_record(record, money_fields, locale)


def _parse_date(value):
    if not value:
        return None
    try:
        return date_type.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def serialize_payroll(p: PayrollRecord, employee: dict | None = None) -> dict:
    payload = {
        "id": p.id,
        "employeeId": p.employee_id,
        "employeeName": employee.get("name") if employee else None,
        "departmentId": employee.get("departmentId") if employee else None,
        "departmentName": employee.get("departmentName") if employee else None,
        "payPeriodStart": p.pay_period_start.isoformat() if p.pay_period_start else None,
        "payPeriodEnd": p.pay_period_end.isoformat() if p.pay_period_end else None,
        "grossPay": _f(p.gross_pay),
        "deductions": _f(p.deductions),
        "taxWithheld": _f(p.tax_withheld),
        "netPay": _f(p.net_pay),
        "bonus": _f(p.bonus),
        "overtime": _f(p.overtime),
        "overtimePay": _f(p.overtime_pay),
        "status": p.status,
        "approvedBy": p.approved_by,
        "paymentDate": p.payment_date.isoformat() if p.payment_date else None,
        "paymentMethod": p.payment_method,
        "createdAt": p.processed_at.isoformat() + "Z" if p.processed_at else None,
        "updatedAt": p.approved_at.isoformat() + "Z" if p.approved_at else p.processed_at.isoformat() + "Z" if p.processed_at else None,
    }
    return _localize(payload, _PAYROLL_MONEY_FIELDS)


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
    """Fire-and-forget journal entry to Accounting for the total payroll cost."""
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
        if not employee_id:
            return error("VALIDATION_ERROR", "employeeId is required", status_code=400)

        # Cross-service: resolve employee (best-effort; proceed even if HR is down)
        employee = _get_employee(employee_id)

        gross_pay = float(data.get("grossPay", 6250))
        deductions = float(data.get("deductions", 0))
        bonus = float(data.get("bonus", 0))
        overtime_hours = float(data.get("overtime", 0))
        # Overtime pay: 1.5× hourly rate (hourly = monthly gross / 160)
        overtime_pay = round(overtime_hours * (gross_pay / 160) * 1.5, 2)
        tax_withheld = round(gross_pay * 0.20, 2)
        net_pay = round(gross_pay + bonus + overtime_pay - deductions - tax_withheld, 2)
        total_cost = round(gross_pay + bonus + overtime_pay, 2)

        record = PayrollRecord(
            id=_new_id("pay"),
            employee_id=employee_id,
            pay_period_start=_parse_date(data.get("payPeriodStart")),
            pay_period_end=_parse_date(data.get("payPeriodEnd")),
            gross_pay=gross_pay,
            deductions=deductions,
            tax_withheld=tax_withheld,
            net_pay=net_pay,
            bonus=bonus,
            overtime=overtime_hours,
            overtime_pay=overtime_pay,
            status="pending",
            processed_at=datetime.utcnow(),
        )
        db.session.add(record)
        db.session.commit()

        # Cross-service: record total payroll cost (gross + bonus + OT) in Accounting
        _record_expense(
            f"Payroll expense for employee {employee_id} "
            f"(gross={gross_pay}, bonus={bonus}, ot={overtime_pay})",
            total_cost,
        )

        return success(serialize_payroll(record, employee), 201)

    @app.post("/api/payroll/process-batch")
    @app.post("/api/payroll/batch-process")
    def process_batch_payroll():
        data = request.get_json() or {}
        pay_period_start = data.get("payPeriodStart")
        pay_period_end = data.get("payPeriodEnd")
        if not pay_period_start or not pay_period_end:
            return error("VALIDATION_ERROR", "payPeriodStart and payPeriodEnd are required", status_code=400)

        employee_ids = data.get("employeeIds", [])
        exclude = set(data.get("excludeEmployees", []))
        results, errors = [], []

        for eid in employee_ids:
            if eid in exclude:
                continue
            employee = _get_employee(eid)
            gross_pay = 6250.0
            deductions = 0.0
            bonus = 0.0
            overtime_pay = 0.0
            tax_withheld = round(gross_pay * 0.20, 2)
            net_pay = round(gross_pay + bonus + overtime_pay - deductions - tax_withheld, 2)
            total_cost = gross_pay + bonus + overtime_pay

            record = PayrollRecord(
                id=_new_id("pay"),
                employee_id=eid,
                pay_period_start=_parse_date(pay_period_start),
                pay_period_end=_parse_date(pay_period_end),
                gross_pay=gross_pay,
                deductions=deductions,
                tax_withheld=tax_withheld,
                net_pay=net_pay,
                bonus=bonus,
                overtime=0,
                overtime_pay=overtime_pay,
                status="pending",
                processed_at=datetime.utcnow(),
            )
            db.session.add(record)

            _record_expense(f"Batch payroll expense for employee {eid}", total_cost)
            results.append({
                "employeeId": eid,
                "employeeName": employee.get("name") if employee else None,
                "payrollId": record.id,
                "netPay": net_pay,
                "status": "pending",
            })

        db.session.commit()

        batch = {
            "batchId": _new_id("batch"),
            "payPeriodStart": pay_period_start,
            "payPeriodEnd": pay_period_end,
            "totalEmployees": len(employee_ids) - len(exclude),
            "successfulProcessing": len(results),
            "failedProcessing": len(errors),
            "totalGrossPay": sum(r["netPay"] for r in results),  # approximation pre-deductions
            "totalNetPay": sum(r["netPay"] for r in results),
            "status": "completed",
            "processedAt": datetime.utcnow().isoformat() + "Z",
            "payrollRecords": results,
            "errors": errors,
        }
        return success(batch, 202)

    @app.post("/api/payroll/<payroll_id>/approve")
    def approve_payroll(payroll_id):
        rec = db.session.get(PayrollRecord, payroll_id)
        if not rec:
            return error("PAYROLL_NOT_FOUND", f"Payroll record {payroll_id} not found", status_code=404)
        if rec.status not in ("pending",):
            return error("CONFLICT", f"Payroll record is already {rec.status}", status_code=409)
        rec.status = "approved"
        rec.approved_at = datetime.utcnow()
        rec.approved_by = request.headers.get("X-User-Id") or request.get_json(silent=True, force=True) and (request.get_json() or {}).get("approvedBy")
        db.session.commit()
        employee = _get_employee(rec.employee_id)
        return success({
            **serialize_payroll(rec, employee),
            "message": "Payroll approved successfully",
        })

    @app.get("/api/payroll")
    def get_all_payroll():
        page = int(request.args.get("page", 1))
        limit = int(request.args.get("limit", 10))
        status_filter = request.args.get("status")
        employee_filter = request.args.get("employeeId")
        query = PayrollRecord.query
        if status_filter:
            query = query.filter_by(status=status_filter)
        if employee_filter:
            query = query.filter_by(employee_id=employee_filter)
        rows = [serialize_payroll(p) for p in query.all()]
        return success(_paginate(rows, page, limit))

    @app.get("/api/payroll/<payroll_id>")
    def get_payroll_by_id(payroll_id):
        rec = db.session.get(PayrollRecord, payroll_id)
        if not rec:
            return error("PAYROLL_NOT_FOUND", f"Payroll record {payroll_id} not found", status_code=404)
        employee = _get_employee(rec.employee_id)
        return success(serialize_payroll(rec, employee))

    @app.get("/api/payroll/employee/<employee_id>")
    def get_employee_payroll_history(employee_id):
        page = int(request.args.get("page", 1))
        limit = int(request.args.get("limit", 10))
        employee = _get_employee(employee_id)
        records = PayrollRecord.query.filter_by(employee_id=employee_id).all()
        rows = [serialize_payroll(p, employee) for p in records]
        total_gross = sum(_f(p.gross_pay) + _f(p.bonus) + _f(p.overtime_pay) for p in records)
        total_net = sum(_f(p.net_pay) for p in records)
        return success({
            "employeeId": employee_id,
            "employeeName": employee.get("name") if employee else None,
            "totalRecords": len(rows),
            "totalGrossPay": round(total_gross, 2),
            "totalNetPay": round(total_net, 2),
            "payrollHistory": _paginate(rows, page, limit),
        })

    # ------------------------------------------------------------------ #
    # Localization
    # ------------------------------------------------------------------ #
    @app.get("/api/localization/locales")
    def list_locales():
        return success({"locales": l10n.supported_locales(), "default": l10n.DEFAULT_LOCALE})

    @app.get("/api/localization/currencies")
    def list_currencies():
        return success({"currencies": l10n.supported_currencies()})

    @app.get("/api/localization/languages")
    def list_languages():
        return success({"languages": l10n.supported_languages()})

    @app.get("/api/localization/resolve")
    def resolve_locale_endpoint():
        resolved = l10n.resolve_locale_from_request(request)
        return success(l10n.locale_info(resolved))

    @app.errorhandler(404)
    def not_found(_):
        return error("NOT_FOUND", "Endpoint not found", status_code=404)

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 3012)), debug=False)
