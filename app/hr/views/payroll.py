import csv
import io
from datetime import date, datetime

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...extensions import db
from .. import PAYROLL_ROLES, guard
from ..forms import PayrollRunForm, PayslipForm
from ..models import DEDUCTION_FIELDS, EARNING_FIELDS, FIELD_LABELS, Payslip, PayrollRun
from ..services import generate_payslips
from . import clean

payroll_bp = Blueprint("hr_payroll", __name__, url_prefix="/hr/payroll")
guard(payroll_bp, PAYROLL_ROLES)


def _run(run_id) -> PayrollRun:
    return db.session.get(PayrollRun, run_id) or abort(404)


def _flash_skipped(skipped):
    if skipped:
        names = ", ".join(skipped[:5]) + (f" and {len(skipped) - 5} more" if len(skipped) > 5 else "")
        flash(f"Skipped (no salary set): {names}.", "warning")


@payroll_bp.route("/")
def index():
    runs = db.session.scalars(db.select(PayrollRun).order_by(PayrollRun.year.desc(), PayrollRun.month.desc())).all()
    return render_template("hr/payroll/index.html", runs=runs)


@payroll_bp.route("/new", methods=["GET", "POST"])
def create():
    form = PayrollRunForm()
    if request.method == "GET":
        form.period.data = date.today().strftime("%Y-%m")
    if form.validate_on_submit():
        year, month = (int(x) for x in form.period.data.split("-"))
        existing = db.session.scalar(db.select(PayrollRun).filter_by(year=year, month=month))
        if existing:
            flash(f"Payroll for {existing.period_label} already exists.", "warning")
            return redirect(url_for("hr_payroll.view", run_id=existing.id))
        run = PayrollRun(year=year, month=month, note=clean(form.note.data), created_by_id=current_user.id)
        db.session.add(run)
        skipped = generate_payslips(run)
        db.session.commit()
        flash(f"Payroll for {run.period_label} generated with {len(run.payslips)} payslip(s).", "success")
        _flash_skipped(skipped)
        return redirect(url_for("hr_payroll.view", run_id=run.id))
    return render_template(
        "hr/form.html", form=form, title="Run payroll", subtitle="Generate payslips for a month",
        back=("Payroll", url_for("hr_payroll.index")),
        hints={"period": "Everyone employed during the month with a salary set is included. "
                         "Unpaid leave, absences and days before joining / after exit become loss of pay."},
    )


@payroll_bp.route("/<int:run_id>")
def view(run_id):
    run = _run(run_id)
    slips = sorted(run.payslips, key=lambda p: (p.employee.first_name or "", p.employee.last_name or ""))
    return render_template("hr/payroll/view.html", run=run, slips=slips)


@payroll_bp.route("/<int:run_id>/regenerate", methods=["POST"])
def regenerate(run_id):
    run = _run(run_id)
    if not run.is_editable:
        flash("Only a draft payroll can be regenerated.", "error")
    else:
        skipped = generate_payslips(run)
        db.session.commit()
        flash(f"Payslips rebuilt from current salary, leave and attendance — {len(run.payslips)} payslip(s).", "success")
        _flash_skipped(skipped)
    return redirect(url_for("hr_payroll.view", run_id=run.id))


def _set_status(run_id, new_status, allowed_from, stamp=None):
    run = _run(run_id)
    if run.status not in allowed_from:
        flash(f"A {run.status} payroll can't be moved to {new_status}.", "error")
        return redirect(url_for("hr_payroll.view", run_id=run.id))
    if new_status == "processed" and not run.payslips:
        flash("There are no payslips to process.", "error")
        return redirect(url_for("hr_payroll.view", run_id=run.id))
    run.status = new_status
    if stamp:
        setattr(run, stamp, datetime.utcnow())
    if new_status == "draft":
        run.processed_at = None
    db.session.commit()
    flash(f"Payroll for {run.period_label} is now {run.status_label.lower()}.", "success")
    return redirect(url_for("hr_payroll.view", run_id=run.id))


@payroll_bp.route("/<int:run_id>/process", methods=["POST"])
def process(run_id):
    return _set_status(run_id, "processed", ("draft",), "processed_at")


@payroll_bp.route("/<int:run_id>/reopen", methods=["POST"])
def reopen(run_id):
    return _set_status(run_id, "draft", ("processed",))


@payroll_bp.route("/<int:run_id>/paid", methods=["POST"])
def mark_paid(run_id):
    return _set_status(run_id, "paid", ("processed",), "paid_at")


@payroll_bp.route("/<int:run_id>/delete", methods=["POST"])
def delete(run_id):
    run = _run(run_id)
    if run.status == "paid":
        flash("A paid payroll is kept for the record and can't be deleted.", "error")
        return redirect(url_for("hr_payroll.view", run_id=run.id))
    label = run.period_label
    db.session.delete(run)
    db.session.commit()
    flash(f"Payroll for {label} deleted.", "success")
    return redirect(url_for("hr_payroll.index"))


@payroll_bp.route("/<int:run_id>/export.csv")
def export(run_id):
    run = _run(run_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = EARNING_FIELDS + ("bonus",) + DEDUCTION_FIELDS + ("lop_deduction",)
    w.writerow(["Employee code", "Name", "Department", "Bank", "Account number", "IFSC", "PAN",
                "Days in month", "LOP days", "Paid days"]
               + [FIELD_LABELS[c] for c in cols] + ["Gross", "Total deductions", "Net pay"])
    for p in sorted(run.payslips, key=lambda p: p.employee.employee_code or ""):
        e = p.employee
        w.writerow([e.employee_code, e.full_name, e.department.name if e.department else "",
                    e.bank_name or "", e.bank_account_no or "", e.bank_ifsc or "", e.pan or "",
                    p.days_in_month, p.lop_days, p.paid_days]
                   + [getattr(p, c) for c in cols] + [p.gross, p.total_deductions, p.net_pay])
    filename = f"payroll-{run.year}-{run.month:02d}.csv"
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


# --- payslips --------------------------------------------------------------------

@payroll_bp.route("/payslips/<int:slip_id>")
def payslip(slip_id):
    slip = db.session.get(Payslip, slip_id) or abort(404)
    return render_template("hr/payroll/payslip.html", slip=slip, emp=slip.employee, run=slip.run,
                           earnings=EARNING_FIELDS, deductions=DEDUCTION_FIELDS, labels=FIELD_LABELS)


@payroll_bp.route("/payslips/<int:slip_id>/edit", methods=["GET", "POST"])
def edit_payslip(slip_id):
    slip = db.session.get(Payslip, slip_id) or abort(404)
    if not slip.run.is_editable:
        flash("Reopen the payroll before editing payslips.", "error")
        return redirect(url_for("hr_payroll.view", run_id=slip.run_id))
    form = PayslipForm(obj=slip)
    if form.validate_on_submit():
        if form.lop_days.data is not None and form.lop_days.data > slip.days_in_month:
            form.lop_days.errors.append(f"Can't exceed {slip.days_in_month} days.")
        else:
            for f in ("lop_days", "bonus") + DEDUCTION_FIELDS:
                setattr(slip, f, getattr(form, f).data or 0)
            slip.note = clean(form.note.data)
            slip.recalculate()
            db.session.commit()
            flash(f"Payslip for {slip.employee.full_name} updated — net pay is now recalculated.", "success")
            return redirect(url_for("hr_payroll.view", run_id=slip.run_id))
    return render_template(
        "hr/form.html", form=form, title="Adjust payslip",
        subtitle=f"{slip.employee.full_name} · {slip.run.period_label}",
        back=(f"Payroll {slip.run.period_label}", url_for("hr_payroll.view", run_id=slip.run_id)),
        hints={"lop_days": f"Out of {slip.days_in_month} days. Loss of pay is recalculated from this.",
               "bonus": "One-off amount added to gross for this month only."},
        sections=(("Attendance", "", ("lop_days",)), ("Additions", "", ("bonus",)),
                  ("Deductions", "", DEDUCTION_FIELDS), ("Note", "", ("note",))),
    )


@payroll_bp.route("/payslips/<int:slip_id>/delete", methods=["POST"])
def delete_payslip(slip_id):
    slip = db.session.get(Payslip, slip_id) or abort(404)
    run_id = slip.run_id
    if not slip.run.is_editable:
        flash("Reopen the payroll before removing payslips.", "error")
    else:
        name = slip.employee.full_name
        db.session.delete(slip)
        db.session.commit()
        flash(f"{name} removed from this payroll. Regenerate to add them back.", "success")
    return redirect(url_for("hr_payroll.view", run_id=run_id))
