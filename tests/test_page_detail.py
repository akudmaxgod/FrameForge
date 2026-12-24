"""The web page reads a big project after every new frame, so it must stay light."""
import json
import tempfile
import unittest

from imagegen.server import Application
from imagegen.service import PAGE_SNAPSHOT_KEYS
from tests.test_app import analysis, png


class PageDetailTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.app = Application(temporary.name)
        self.service = self.app.service
        project = self.service.create_project({'title': 'Page', 'story': 'Event 0. Event 1.', 'style': 'realism'})
        self.pid = project['id']
        self.service.import_analysis(self.pid, analysis(2, characters=False), 1)
        scene = self.service.detail(self.pid)['scenes'][0]
        result = self.service.upload_scene_image(scene['id'], png())
        with self.service.db.transaction() as connection:
            row = connection.execute('SELECT snapshot FROM generations WHERE id=?', (result['generation_id'],)).fetchone()
            snapshot = {**json.loads(row['snapshot']), 'expected_people': 1, 'source_contract': {'text': 'x' * 20000},
                        'identity_review': {'status': 'needs_review', 'reason': 'r'},
                        'pending_analysis': {'scenes': [{'beat': 'y' * 500}] * 3}}
            connection.execute('UPDATE generations SET snapshot=? WHERE id=?', (json.dumps(snapshot), result['generation_id']))

    def read(self, client):
        return self.app.dispatch('GET', f'/api/projects/{self.pid}', None, client=client)

    def test_page_gets_only_the_shown_fields_and_everyone_else_the_whole_project(self):
        page, full = self.read('mirage-page'), self.read(None)
        shown = page['generations'][0]['snapshot']
        self.assertLessEqual(set(shown), {*PAGE_SNAPSHOT_KEYS, 'profile', 'pending_analysis'})
        self.assertEqual((shown['expected_people'], shown['identity_review']['status'], len(shown['pending_analysis']['scenes'])),
                         (1, 'needs_review', 3))
        self.assertEqual(set(shown['profile']), {'text_backend'})
        self.assertIn('source_contract', full['generations'][0]['snapshot'])
        self.assertLess(len(json.dumps(page)), len(json.dumps(full)) - 20000)
        # Everything else the page shows is untouched.
        for key in ('scenes', 'characters', 'preflight', 'batches', 'analysis_metadata', 'version'):
            self.assertEqual(page[key], full[key])


if __name__ == '__main__':
    unittest.main()
