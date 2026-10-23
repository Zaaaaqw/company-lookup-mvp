"""Local sales records. Business dates use Beijing time, independent of Windows timezone."""
from datetime import date, datetime, time, timedelta, timezone

from .db import get_db, _now


STAGES = ('待联系', '已联系', '需求确认', '已报价', '样品测试', '待成交', '暂缓', '结束')
CHANNELS = ('电话', '微信', '拜访')
BEIJING = timezone(timedelta(hours=8))


def beijing_now():
    return datetime.now(BEIJING)


def text_value(data, key, label, required=False, maximum=10000):
    value = data.get(key, '').strip()
    if required and not value:
        raise ValueError(f'请填写{label}')
    if len(value) > maximum:
        raise ValueError(f'{label}最多 {maximum} 个字符')
    return value


def local_datetime(value):
    try:
        parsed = datetime.strptime(value, '%Y-%m-%dT%H:%M')
        if parsed.strftime('%Y-%m-%dT%H:%M') != value:
            raise ValueError()
        return value
    except (ValueError, TypeError):
        raise ValueError('请填写有效日期和时间（北京时间）') from None


def contact_snapshot(company_id, value, previous=None):
    if not value:
        return None, ''
    try:
        contact_id = int(value)
    except (ValueError, TypeError):
        raise ValueError('请选择有效联系人') from None
    row = get_db().execute('SELECT name FROM company_contacts WHERE company_id=? AND id=?',
                           (company_id, contact_id)).fetchone()
    if row:
        return contact_id, row['name']
    # Retain a deleted contact's historical identity when editing its own record.
    if previous and previous['contact_id'] == contact_id:
        return contact_id, previous['contact_name']
    raise ValueError('联系人不属于该公司或已删除')


def communication_values(company_id, data, previous=None):
    contact_id, contact_name = contact_snapshot(company_id, data.get('contact_id', ''), previous)
    occurred_at = local_datetime(data.get('occurred_at', ''))
    channel = data.get('channel', '')
    if channel not in CHANNELS:
        raise ValueError('请选择电话、微信或拜访')
    return (contact_id, contact_name, occurred_at, channel,
            text_value(data, 'content', '沟通内容', required=True),
            text_value(data, 'next_action', '下一步行动', maximum=2000))


def insert_communication(company_id, values):
    now = _now()
    return get_db().execute('''INSERT INTO communication_records
        (company_id, contact_id, contact_name, occurred_at, channel, content, next_action, created_at, updated_at)
        VALUES (?,?,?,?,?,?,?,?,?)''', (company_id, *values, now, now)).lastrowid


def insert_task(company_id, contact_id, contact_name, due_at, subject):
    now = _now()
    return get_db().execute('''INSERT INTO followup_tasks
        (company_id, contact_id, contact_name, due_at, subject, created_at, updated_at)
        VALUES (?,?,?,?,?,?,?)''', (company_id, contact_id, contact_name, due_at, subject, now, now)).lastrowid


def company_sales(company_id):
    db = get_db()
    return {
        'communications': [dict(r) for r in db.execute('''SELECT * FROM communication_records
            WHERE company_id=? ORDER BY occurred_at DESC, id DESC''', (company_id,))],
        'tasks': [dict(r) for r in db.execute('''SELECT * FROM followup_tasks WHERE company_id=?
            ORDER BY CASE WHEN status='pending' THEN 0 ELSE 1 END, due_at, id''', (company_id,))],
        'stages': STAGES, 'channels': CHANNELS,
        'local_now': beijing_now().strftime('%Y-%m-%dT%H:%M'),
    }


def daily_customers(day):
    try:
        selected = date.fromisoformat(day)
        start = datetime.combine(selected, time.min, tzinfo=BEIJING)
        end = start + timedelta(days=1)
    except (ValueError, TypeError, OverflowError):
        raise ValueError('请选择有效统计日期') from None
    bounds = (start.isoformat(), end.isoformat())
    db = get_db()
    companies = [dict(r) for r in db.execute('''SELECT id, name, created_at FROM companies
        WHERE julianday(created_at)>=julianday(?) AND julianday(created_at)<julianday(?)
        ORDER BY created_at DESC, id DESC''', bounds)]
    contacts = [dict(r) for r in db.execute('''SELECT p.*, c.name AS company_name FROM company_contacts p
        JOIN companies c ON c.id=p.company_id
        WHERE julianday(p.created_at)>=julianday(?) AND julianday(p.created_at)<julianday(?)
        ORDER BY p.created_at DESC, p.id DESC''', bounds)]
    return {'day': day, 'companies': companies, 'contacts': contacts}


def dashboard():
    today = beijing_now().date()
    start = today.isoformat() + 'T00:00'
    end = (today + timedelta(days=1)).isoformat() + 'T00:00'
    tasks = [dict(r) for r in get_db().execute('''SELECT t.*, c.name AS company_name,
        c.purchase_status FROM followup_tasks t JOIN companies c ON c.id=t.company_id
        WHERE t.status='pending' AND t.due_at<? ORDER BY t.due_at, t.id''', (end,))]
    return {'daily': daily_customers(today.isoformat()),
            'today_tasks': [t for t in tasks if t['due_at'] >= start],
            'overdue_tasks': [t for t in tasks if t['due_at'] < start]}
