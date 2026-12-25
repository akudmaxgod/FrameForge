"""When a new video is due on which channel: the rhythm and the marks. The dates themselves are counted by the page, in local time."""
import json
import uuid
from datetime import datetime, timedelta

from ..db import dump, now
from ..domain import DomainError

MARKS = {'done', 'ready', 'skip'}
MAX_PLANS, MAX_EVERY, KEEP_MARKS = 200, 365, 180
LOCAL = '%Y-%m-%dT%H:%M'


def _local(value, message='Укажите дату и время первой выкладки.'):
    try:
        if len(value) != 16:
            raise ValueError
        return datetime.strptime(value, LOCAL).strftime(LOCAL)
    except (TypeError, ValueError):
        raise DomainError(message) from None


class Plans:
    def __init__(self, db):
        self.db = db

    def show(self):
        return [{'id': row['id'], **json.loads(row['plan_json'])} for row in self.db.all('SELECT id,plan_json FROM my_plans ORDER BY created_at,id')]

    def _plan(self, identity):
        row = isinstance(identity, str) and self.db.one('SELECT plan_json FROM my_plans WHERE id=?', (identity,))
        if not row:
            raise DomainError('График не найден. Обновите страницу.', 404)
        return json.loads(row['plan_json'])

    def _write(self, identity, plan):
        with self.db.transaction() as conn:
            conn.execute('INSERT INTO my_plans(id,plan_json,created_at) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET plan_json=excluded.plan_json',
                         (identity, dump(plan), now()))

    def save(self, data):
        identity, channel, every, days = data.get('id'), data.get('channel') or '', data.get('every'), data.get('weekdays') or []
        old = self._plan(identity) if identity else None
        known = isinstance(channel, str) and channel and self.db.one('SELECT title FROM my_channels WHERE channel_id=?', (channel,))
        if channel and not known:
            raise DomainError('Канал не найден.', 404)
        name = known['title'] if known else data.get('name')
        if not isinstance(name, str) or not name.strip():
            raise DomainError('Впишите название канала.')
        if not isinstance(days, list) or not all(type(item) is int and 1 <= item <= 7 for item in days):
            raise DomainError('Выберите дни недели.')
        if not days and not (type(every) is int and 1 <= every <= MAX_EVERY):
            raise DomainError(f'Шаг графика: от 1 до {MAX_EVERY} дней.')
        rhythm = {'every': 0 if days else every, 'weekdays': sorted(set(days)), 'first': _local(data.get('first'))}
        if not old and self.db.one('SELECT COUNT(*) AS n FROM my_plans')['n'] >= MAX_PLANS:
            raise DomainError(f'Больше {MAX_PLANS} графиков не поместится.')
        same = old and all(old[key] == value for key, value in rhythm.items())
        # Dates before the plan was made or changed are nobody's debt.
        self._write(identity or uuid.uuid4().hex, {'name': name.strip()[:100], 'channel': channel, **rhythm,
                                                   'since': old['since'] if same else datetime.now().strftime(LOCAL), 'marks': old['marks'] if old else {}})

    def mark(self, data):
        plan, slot, mark = self._plan(data.get('id')), _local(data.get('slot'), 'Нет такой даты.'), data.get('mark')
        if mark and mark not in MARKS:
            raise DomainError('Нет такой отметки.')
        edge = (datetime.now() - timedelta(KEEP_MARKS)).strftime(LOCAL)
        marks = {key: value for key, value in plan['marks'].items() if key >= edge and key != slot}
        self._write(data['id'], {**plan, 'marks': {**marks, slot: mark} if mark else marks})

    def drop(self, data):
        self._plan(data.get('id'))
        with self.db.transaction() as conn:
            conn.execute('DELETE FROM my_plans WHERE id=?', (data['id'],))

    def forget_channel(self, channel):
        """The channel is no longer connected; its plan stays and is marked by hand."""
        for plan in self.show():
            if plan['channel'] == channel:
                self._write(plan.pop('id'), {**plan, 'channel': ''})
