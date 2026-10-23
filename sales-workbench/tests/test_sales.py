import sqlite3
import re
from html import unescape
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from app import create_app
from app.db import (init_db, get_db, get_company, upsert_company,
                    add_company_contact, set_purchase_status, delete_company_contact)


class SalesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app({'TESTING': True, 'DATABASE': str(Path(self.temp.name) / 'test.db'),
                               'DATA_DIR': self.temp.name, 'CSRF_TOKEN': 'test-token'})
        self.ctx = self.app.app_context()
        self.ctx.push()
        init_db()
        self.client = self.app.test_client()
        self.client.environ_base['HTTP_X_CSRF_TOKEN'] = 'test-token'
        self.company = upsert_company({'name': '上海跟进公司'})
        self.other = upsert_company({'name': '北京其他公司'})
        self.person = add_company_contact(self.company, {'name': '张工', 'contact': '示例号码'})
        self.other_person = add_company_contact(self.other, {'name': '李工'})
        self.clock = patch('app.sales.beijing_now', return_value=datetime(2026, 10, 22, 10, tzinfo=timezone(timedelta(hours=8))))
        self.clock.start()

    def tearDown(self):
        self.clock.stop()
        self.ctx.pop()
        self.temp.cleanup()

    def post(self, suffix, data=None, company=None):
        return self.client.post(f'/companies/{company or self.company}/{suffix}', data=data or {})

    def communication(self, **extra):
        data = dict(contact_id=str(self.person), occurred_at='2026-10-22T09:00',
                    channel='电话', content=' 确认电表需求 ', next_action='发送资料')
        data.update(extra)
        return data

    def task(self, due='2026-10-22T15:00'):
        response = self.post('followups', dict(contact_id=str(self.person), due_at=due, subject='确认选型'))
        self.assertEqual(response.status_code, 302)
        return get_db().execute('SELECT MAX(id) FROM followup_tasks').fetchone()[0]

    def test_stage_independent_of_purchase_and_survives_refresh(self):
        set_purchase_status(self.company, '已采购')
        self.assertEqual(self.post('stage', {'stage': '已报价'}).status_code, 302)
        upsert_company({'name': '上海跟进公司', 'industry': '制造'})
        self.assertEqual(get_company(self.company)['sales_stage'], '已报价')
        self.assertEqual(get_company(self.company)['purchase_status'], '已采购')
        self.assertEqual(self.post('stage', {'stage': 'bad'}).status_code, 400)
        self.assertEqual(get_company(self.company)['sales_stage'], '已报价')

    def test_communications_create_edit_delete_and_order(self):
        self.assertEqual(self.post('communications', self.communication()).status_code, 302)
        record = dict(get_db().execute('SELECT * FROM communication_records').fetchone())
        self.assertEqual(record['content'], '确认电表需求')
        self.assertEqual(record['contact_name'], '张工')
        self.assertEqual(self.post('communications', self.communication(occurred_at='2026-10-23T09:00', content='第二次沟通')).status_code, 302)
        html = self.client.get(f'/companies/{self.company}').get_data(as_text=True)
        self.assertLess(html.index('第二次沟通'), html.index('确认电表需求'))
        path = f"communications/{record['id']}"
        self.assertEqual(self.post(path + '/edit', self.communication(content='修正需求')).status_code, 302)
        self.assertEqual(get_db().execute('SELECT content FROM communication_records WHERE id=?', (record['id'],)).fetchone()[0], '修正需求')
        self.assertEqual(self.post(path + '/delete').status_code, 302)
        self.assertEqual(get_db().execute('SELECT COUNT(*) FROM communication_records').fetchone()[0], 1)

    def test_record_validation_and_contact_scope(self):
        for changes in ({'content': ' '}, {'occurred_at': '2026-02-30T09:00'},
                        {'channel': '任意'}, {'contact_id': str(self.other_person)},
                        {'contact_id': 'abc'}, {'content': 'x' * 10001}):
            with self.subTest(changes=changes):
                self.assertEqual(self.post('communications', self.communication(**changes)).status_code, 400)
        self.assertEqual(get_db().execute('SELECT COUNT(*) FROM communication_records').fetchone()[0], 0)

    def test_history_keeps_contact_name_after_contact_deleted(self):
        self.assertEqual(self.post('communications', self.communication()).status_code, 302)
        self.task()
        delete_company_contact(self.company, self.person)
        html = self.client.get(f'/companies/{self.company}').get_data(as_text=True)
        self.assertIn('张工', html)
        record = get_db().execute('SELECT id FROM communication_records').fetchone()[0]
        # Unchanged historical association is still editable after contact deletion.
        self.assertEqual(self.post(f'communications/{record}/edit', self.communication(content='补充')).status_code, 302)

    def test_record_edit_and_delete_reject_other_company(self):
        self.assertEqual(self.post('communications', self.communication()).status_code, 302)
        record = get_db().execute('SELECT id FROM communication_records').fetchone()[0]
        self.assertEqual(self.post(f'communications/{record}/delete', company=self.other).status_code, 404)
        self.assertEqual(self.post(f'communications/{record}/edit', self.communication(), company=self.other).status_code, 404)
        self.assertEqual(get_db().execute('SELECT COUNT(*) FROM communication_records').fetchone()[0], 1)

    def test_task_complete_with_note_and_next_visit_is_atomic_and_not_duplicated(self):
        task = self.task()
        data = self.communication(content='回访完成', next_due_at='2026-10-25T10:00', next_subject='跟进报价')
        self.assertEqual(self.post(f'followups/{task}/complete', data).status_code, 302)
        rows = get_db().execute('SELECT * FROM followup_tasks ORDER BY id').fetchall()
        self.assertEqual([r['status'] for r in rows], ['completed', 'pending'])
        self.assertEqual(rows[1]['due_at'], '2026-10-25T10:00')
        self.assertEqual(rows[1]['subject'], '跟进报价')
        self.assertEqual(get_db().execute('SELECT content FROM communication_records').fetchone()[0], '回访完成')
        self.assertEqual(self.post(f'followups/{task}/complete', data).status_code, 409)
        self.assertEqual(get_db().execute('SELECT COUNT(*) FROM followup_tasks').fetchone()[0], 2)

    def test_invalid_next_visit_preserves_pending_task_and_no_note(self):
        task = self.task()
        result = self.post(f'followups/{task}/complete', self.communication(next_due_at='bad', content='保留输入'))
        self.assertEqual(result.status_code, 400)
        self.assertEqual(get_db().execute('SELECT status FROM followup_tasks WHERE id=?', (task,)).fetchone()[0], 'pending')
        self.assertEqual(get_db().execute('SELECT COUNT(*) FROM communication_records').fetchone()[0], 0)

    def test_task_postpone_cancel_and_company_scope(self):
        task = self.task()
        self.assertEqual(self.post(f'followups/{task}/cancel', company=self.other).status_code, 404)
        self.assertEqual(self.post(f'followups/{task}/postpone', {'due_at': '2026-10-20T09:00'}).status_code, 400)
        self.assertEqual(self.post(f'followups/{task}/postpone', {'due_at': '2026-10-24T10:00'}).status_code, 302)
        self.assertEqual(get_db().execute('SELECT due_at FROM followup_tasks').fetchone()[0], '2026-10-24T10:00')
        self.assertEqual(self.post(f'followups/{task}/cancel').status_code, 302)
        self.assertEqual(get_db().execute('SELECT status FROM followup_tasks').fetchone()[0], 'cancelled')
        self.assertEqual(self.post(f'followups/{task}/complete').status_code, 409)

    def test_task_rejects_invalid_date_blank_subject_and_wrong_contact(self):
        for data in ({'subject': '事项', 'due_at': 'bad'}, {'subject': ' ', 'due_at': '2026-10-22T12:00'},
                     {'subject': '事项', 'due_at': '2026-10-22T12:00', 'contact_id': self.other_person}):
            self.assertEqual(self.post('followups', data).status_code, 400)

    def test_completion_rejects_incomplete_optional_fields_without_losing_them(self):
        for data in ({'next_subject': '应保留的事项'}, {'next_action': '应保留的行动'},
                     {'next_due_at': '2026-10-21T10:00', 'next_subject': '已过去的时间'}):
            with self.subTest(data=data):
                task = self.task()
                self.assertEqual(self.post(f'followups/{task}/complete', data).status_code, 400)
                self.assertEqual(get_db().execute('SELECT status FROM followup_tasks WHERE id=?', (task,)).fetchone()[0], 'pending')

    def test_daily_statistics_reject_overflow_date(self):
        self.assertEqual(self.client.get('/daily-customers?date=9999-12-31').status_code, 400)

    def test_completion_rolls_back_next_task_when_note_write_fails(self):
        task = self.task()
        with patch('app.sales.insert_communication', side_effect=sqlite3.OperationalError('disk full')):
            with self.assertRaises(sqlite3.OperationalError):
                self.post(f'followups/{task}/complete', self.communication(next_due_at='2026-10-25T10:00', next_subject='再次回访'))
        self.assertEqual(get_db().execute('SELECT COUNT(*) FROM followup_tasks').fetchone()[0], 1)
        self.assertEqual(get_db().execute('SELECT status FROM followup_tasks').fetchone()[0], 'pending')

    def test_stage_filter_is_preserved_in_pagination_links(self):
        for index in range(21):
            company = upsert_company({'name': f'筛选公司{index:02d}'})
            self.assertEqual(self.post('stage', {'stage': '已报价'}, company=company).status_code, 302)
        response = self.client.get('/companies?q=筛选&stage=已报价')
        next_link = unescape(re.search(r'href="([^"]+)">下一页</a>', response.get_data(as_text=True)).group(1))
        page = self.client.get(next_link).get_data(as_text=True)
        self.assertIn('第 2 / 2 页', page)
        self.assertEqual(page.count('class="customer-directory-row"'), 1)
        self.assertNotIn('北京其他公司', page)

    def test_empty_statistics_and_task_lists_render(self):
        response = self.client.get('/daily-customers?date=2000-01-01')
        self.assertEqual(response.status_code, 200)
        self.assertIn('新增公司：0', response.get_data(as_text=True))
        self.assertIn('新增联系人：0', response.get_data(as_text=True))
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('暂无今日待办事项', html)
        self.assertIn('暂无已逾期事项', html)

    def test_home_tasks_use_today_and_overdue_beijing_dates(self):
        today = self.task('2026-10-22T23:59')
        overdue = self.task('2026-10-21T23:59')
        future = self.task('2026-10-23T00:00')
        completed = self.task('2026-10-22T09:00')
        self.assertEqual(self.post(f'followups/{completed}/complete').status_code, 302)
        with patch('app.sales.beijing_now', return_value=datetime(2026, 10, 22, 10, tzinfo=timezone(timedelta(hours=8)))):
            html = self.client.get('/').get_data(as_text=True)
        self.assertIn(f'data-task-id="{today}"', html)
        self.assertIn(f'data-task-id="{overdue}"', html)
        self.assertNotIn(f'data-task-id="{future}"', html)
        self.assertNotIn(f'data-task-id="{completed}"', html)
        self.assertIn('已逾期', html)
        self.assertIn('今日待办', html)

    def test_daily_statistics_use_creation_not_refresh_and_beijing_midnight(self):
        # 16:00 UTC is the start of the next Beijing day.
        db = get_db()
        db.execute('UPDATE companies SET created_at=? WHERE id=?', ('2026-10-21T16:00:00+00:00', self.company))
        db.execute('UPDATE companies SET created_at=? WHERE id=?', ('2026-10-21T15:59:59+00:00', self.other))
        db.execute('UPDATE company_contacts SET created_at=? WHERE id=?', ('2026-10-22T15:59:59+00:00', self.person))
        db.execute('UPDATE company_contacts SET created_at=? WHERE id=?', ('2026-10-22T16:00:00+00:00', self.other_person))
        db.commit()
        upsert_company({'name': '上海跟进公司'})
        result = self.client.get('/daily-customers?date=2026-10-22')
        self.assertEqual(result.status_code, 200)
        html = result.get_data(as_text=True)
        self.assertIn('新增公司：1', html)
        self.assertIn('新增联系人：1', html)
        self.assertIn('上海跟进公司', html)
        self.assertNotIn('北京其他公司', html)
        self.assertIn('张工', html)
        self.assertNotIn('李工', html)
        self.assertEqual(self.client.get('/daily-customers?date=bad').status_code, 400)

    def test_list_filters_stage_and_search_and_shows_earliest_pending_task(self):
        self.assertEqual(self.post('stage', {'stage': '已报价'}).status_code, 302)
        self.task('2026-10-25T09:00')
        self.task('2026-10-23T09:00')
        html = self.client.get('/companies?q=公司&stage=已报价').get_data(as_text=True)
        self.assertIn('上海跟进公司', html)
        self.assertNotIn('北京其他公司', html)
        self.assertIn('2026-10-23 09:00', html)
        self.assertNotIn('2026-10-25 09:00', html)
        self.assertEqual(self.client.get('/companies?stage=bad').status_code, 400)

    def test_new_post_routes_require_csrf_and_escape_record_content(self):
        paths = ['stage', 'communications', 'communications/1/edit', 'communications/1/delete',
                 'followups', 'followups/1/complete', 'followups/1/postpone', 'followups/1/cancel']
        untrusted = self.app.test_client()
        for path in paths:
            self.assertEqual(untrusted.post(f'/companies/{self.company}/{path}').status_code, 403)
        self.assertEqual(self.post('communications', self.communication(content='<script>alert(1)</script>')).status_code, 302)
        html = self.client.get(f'/companies/{self.company}').get_data(as_text=True)
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertEqual(html.count('method="post"'), html.count('name="_csrf_token"'))

    def test_upgrade_is_idempotent_and_retains_business_records(self):
        self.assertEqual(self.post('stage', {'stage': '需求确认'}).status_code, 302)
        self.assertEqual(self.post('communications', self.communication()).status_code, 302)
        task = self.task()
        init_db()
        init_db()
        self.assertEqual(get_company(self.company)['sales_stage'], '需求确认')
        self.assertEqual(get_db().execute('SELECT COUNT(*) FROM communication_records').fetchone()[0], 1)
        self.assertEqual(get_db().execute('SELECT id FROM followup_tasks').fetchone()[0], task)

    def test_legacy_schema_upgrade_retains_old_customer(self):
        legacy = Path(self.temp.name) / 'legacy.db'
        with sqlite3.connect(str(legacy)) as connection:
            connection.executescript("CREATE TABLE companies (id INTEGER PRIMARY KEY, name TEXT, purchase_status TEXT); INSERT INTO companies VALUES (1, '旧客户', '已采购');")
        connection.close()
        app = create_app({'TESTING': True, 'DATABASE': str(legacy)})
        with app.app_context():
            init_db()
            row = get_db().execute('SELECT * FROM companies').fetchone()
            self.assertEqual(row['name'], '旧客户')
            self.assertEqual(row['purchase_status'], '已采购')
            self.assertEqual(row['sales_stage'], '待联系')
