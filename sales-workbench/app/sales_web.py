from flask import Blueprint, abort, redirect, render_template, request, url_for

from . import sales
from .db import get_db, get_company, _now

bp = Blueprint('sales', __name__)


@bp.errorhandler(ValueError)
def validation_error(error):
    return render_template('sales_error.html', message=str(error)), 400


def company_required(company_id):
    if not get_company(company_id):
        abort(404)


def detail_redirect(company_id):
    return redirect(url_for('web.company_detail', company_id=company_id, _anchor='sales-followup'))


@bp.post('/companies/<int:company_id>/stage')
def stage(company_id):
    company_required(company_id)
    value = request.form.get('stage', '')
    if value not in sales.STAGES:
        raise ValueError('请选择有效跟进阶段')
    with get_db() as db:
        db.execute('UPDATE companies SET sales_stage=?, updated_at=? WHERE id=?', (value, _now(), company_id))
    return detail_redirect(company_id)


@bp.post('/companies/<int:company_id>/communications')
def add_communication(company_id):
    company_required(company_id)
    values = sales.communication_values(company_id, request.form)
    with get_db():
        sales.insert_communication(company_id, values)
    return detail_redirect(company_id)


@bp.post('/companies/<int:company_id>/communications/<int:record_id>/edit')
def edit_communication(company_id, record_id):
    company_required(company_id)
    db = get_db()
    old = db.execute('SELECT * FROM communication_records WHERE company_id=? AND id=?', (company_id, record_id)).fetchone()
    if old is None:
        abort(404)
    values = sales.communication_values(company_id, request.form, old)
    with db:
        db.execute('''UPDATE communication_records SET contact_id=?, contact_name=?, occurred_at=?,
            channel=?, content=?, next_action=?, updated_at=? WHERE company_id=? AND id=?''',
                   (*values, _now(), company_id, record_id))
    return detail_redirect(company_id)


@bp.post('/companies/<int:company_id>/communications/<int:record_id>/delete')
def delete_communication(company_id, record_id):
    company_required(company_id)
    with get_db() as db:
        result = db.execute('DELETE FROM communication_records WHERE company_id=? AND id=?', (company_id, record_id))
        if result.rowcount != 1:
            abort(404)
    return detail_redirect(company_id)


@bp.post('/companies/<int:company_id>/followups')
def add_task(company_id):
    company_required(company_id)
    contact_id, name = sales.contact_snapshot(company_id, request.form.get('contact_id', ''))
    due_at = sales.local_datetime(request.form.get('due_at', ''))
    subject = sales.text_value(request.form, 'subject', '回访事项', required=True, maximum=1000)
    with get_db():
        sales.insert_task(company_id, contact_id, name, due_at, subject)
    return detail_redirect(company_id)


@bp.post('/companies/<int:company_id>/followups/<int:task_id>/<action>')
def update_task(company_id, task_id, action):
    company_required(company_id)
    if action not in ('complete', 'postpone', 'cancel'):
        abort(404)
    db = get_db()
    # Serialize the state transition so double submissions never create duplicate notes/tasks.
    with db:
        db.execute('BEGIN IMMEDIATE')
        task = db.execute('SELECT * FROM followup_tasks WHERE company_id=? AND id=?', (company_id, task_id)).fetchone()
        if task is None:
            abort(404)
        if task['status'] != 'pending':
            return render_template('sales_error.html', message='该回访已处理，请刷新页面'), 409
        if action == 'postpone':
            due_at = sales.local_datetime(request.form.get('due_at', ''))
            if due_at <= task['due_at']:
                raise ValueError('延期时间应晚于原回访时间')
            db.execute('UPDATE followup_tasks SET due_at=?, updated_at=? WHERE id=?', (due_at, _now(), task_id))
        elif action == 'cancel':
            db.execute("UPDATE followup_tasks SET status='cancelled', updated_at=? WHERE id=?", (_now(), task_id))
        else:
            values = None
            if request.form.get('next_action', '').strip() and not request.form.get('content', '').strip():
                raise ValueError('填写下一步行动时，请同时填写本次沟通内容')
            if request.form.get('content', '').strip():
                data = request.form.to_dict()
                data['contact_id'] = str(task['contact_id'] or '')
                values = sales.communication_values(company_id, data, task)
            next_due = request.form.get('next_due_at', '').strip()
            if request.form.get('next_subject', '').strip() and not next_due:
                raise ValueError('请为下次回访事项选择时间')
            if next_due:
                next_due = sales.local_datetime(next_due)
                if next_due <= sales.beijing_now().strftime('%Y-%m-%dT%H:%M'):
                    raise ValueError('下次回访应安排在当前时间之后')
                subject = sales.text_value(request.form, 'next_subject', '下次回访事项', required=True, maximum=1000)
                sales.insert_task(company_id, task['contact_id'], task['contact_name'], next_due, subject)
            if values:
                sales.insert_communication(company_id, values)
            db.execute("UPDATE followup_tasks SET status='completed', completed_at=?, updated_at=? WHERE id=?", (_now(), _now(), task_id))
    return detail_redirect(company_id)


@bp.get('/daily-customers')
def daily_customers():
    data = sales.daily_customers(request.args.get('date', sales.beijing_now().date().isoformat()))
    return render_template('daily_customers.html', **data)
