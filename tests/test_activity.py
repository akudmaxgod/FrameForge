import time
import unittest

from imagegen.activity import snapshot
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
