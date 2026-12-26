import time
import unittest
from datetime import datetime, timedelta, timezone

from imagegen.activity import snapshot
from imagegen.db import uid
from tests import test_veo_animation as fixtures


class TestActivity(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.TestVeoAnimationPlan(); self.fixture.setUp(); self.addCleanup(self.fixture.tearDown)
        self.app = self.fixture.app
        self.service = self.app.service
        self.project = self.service.create_project({'title': 'Индикатор', 'story': 'Короткая история.'})['id']
        self.service.active_project_id = self.project

    def own(self):
        view = snapshot(self.app, self.service, time.time())
        return next(item for item in view['projects'] if item['id'] == self.project)

    def test_idle_open_project_shows_stages_only(self):
        item = self.own()
        self.assertFalse(item['busy'])
        self.assertEqual(item['tasks'], [])
        self.assertEqual([stage['label'] for stage in item['stages']], ['Сцены', 'Кадры', 'Озвучка', 'Монтаж', 'Видео'])

    def export(self, status, hours=0, asset=None, **more):
        made = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        row = {'id': uid(), 'project_id': self.project, 'edit_revision': 1, 'snapshot': '{}', 'status': status, 'asset_id': asset, 'created_at': made, 'updated_at': made, **more}
        with self.service.db.transaction() as connection:
            connection.execute(f"INSERT INTO edit_exports({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
        return row['id']

    def test_an_export_is_followed_to_its_result(self):
        self.export('completed', 30, 'old')
        self.assertEqual(self.own()['tasks'], [])                         # yesterday's result is not news
        self.export('failed', 3, error='Нет места на диске')
        item = self.own()
        self.assertEqual((item['busy'], item['attention'], item['tasks'][0]['label'], item['tasks'][0]['detail']), (False, True, 'Экспорт не получился', 'Нет места на диске'))
        done = self.export('completed', 2, 'a1')
        item = self.own()
        self.assertEqual((item['busy'], item['attention'], len(item['tasks'])), (False, False, 1))
        self.assertEqual({key: item['tasks'][0][key] for key in ('label', 'state', 'url', 'export')}, {'label': 'Видео готово', 'state': 'done', 'url': '/api/assets/a1?download=1', 'export': done})
        self.export('cancelled', 1)
        self.export('failed', .5, cancel_requested=1)
        self.assertEqual(self.own()['tasks'][0]['export'], done)          # a cancelled one hides nothing
        self.export('running', 0, progress=41.6, stage='Сборка видео и звука')
        item = self.own()
        self.assertEqual((item['busy'], item['tasks'][0]['percent'], item['tasks'][0]['detail']), (True, 42, 'Сборка видео и звука'))

    def test_queued_analysis_is_work(self):
        with self.service.db.transaction() as connection:
            self.service.insert_generation(connection, self.project, 'analysis', {'project': {}})
        item = self.own()
        self.assertTrue(item['busy'])
        self.assertEqual(item['tasks'][0]['label'], 'Анализ сценария')

    def test_waiting_queue_row_does_not_spin(self):
        self.app.flow_queue.entries = [{'id': 'a', 'project_id': self.project, 'state': 'waiting'}]
        item = self.own()
        self.assertFalse(item['busy'])
        self.assertEqual(item['tasks'][0]['state'], 'wait')


if __name__ == '__main__':
    unittest.main()
