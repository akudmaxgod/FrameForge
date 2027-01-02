"""A picture the user uploads for a frame is always accepted and chosen."""
import io
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from imagegen.domain import DomainError
from imagegen.old_look import drawn_before
from imagegen.service import Service
from tests.helpers import project_with_rendered_scene


def picture(size=(1280, 720), colour=(200, 40, 90), mode='RGB', kind='PNG'):
    buffer = io.BytesIO()
    Image.new(mode, size, colour).save(buffer, format=kind)
    return buffer.getvalue()


class OwnFrameTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix='ff_own_frame_')
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.service = Service(Path(self.directory))
        self.pid, self.ids, _ = project_with_rendered_scene(self.service, 2)

    def active(self, scene_id):
        return self.service.scene(scene_id)['active_generation_id']

    def test_own_picture_replaces_the_chosen_one(self):
        before = self.active(self.ids[0])
        result = self.service.upload_own_frame(self.ids[0], picture())
        self.assertNotEqual(before, result['generation_id'])
        self.assertEqual(self.active(self.ids[0]), result['generation_id'])
        row = self.service.db.one('SELECT snapshot,state FROM generations WHERE id=?', (result['generation_id'],))
        self.assertEqual(row['state'], 'succeeded')
        self.assertTrue(json.loads(row['snapshot'])['own_frame'])
        with self.service.db.transaction() as connection:
            self.assertFalse(drawn_before(connection, self.ids[0]))

    def test_same_picture_fits_two_frames_and_repeats(self):
        for scene_id in (self.ids[0], self.ids[1], self.ids[0]):
            result = self.service.upload_own_frame(scene_id, picture())
            self.assertEqual(self.active(scene_id), result['generation_id'])

    def test_no_check_and_no_broken_prompt_can_refuse_it(self):
        with patch.object(self.service, 'scene_snapshot', side_effect=DomainError('no prompt')), \
             patch.object(self.service, 'validate_scene_source_image', side_effect=DomainError('rejected')):
            result = self.service.upload_own_frame(self.ids[0], picture())
        self.assertEqual(self.active(self.ids[0]), result['generation_id'])
        self.service.detail(self.pid)

    def test_waiting_queue_entry_is_closed(self):
        self.queue(self.ids[1])
        self.service.upload_own_frame(self.ids[1], picture())
        self.assertFalse(self.service.db.all(
            "SELECT id FROM generations WHERE scene_id=? AND state='queued'", (self.ids[1],)))

    def queue(self, scene_id):
        with self.service.db.transaction() as connection:
            connection.execute("UPDATE generations SET state='queued', asset_id=NULL WHERE scene_id=?", (scene_id,))

    def test_any_shape_and_format_is_kept_unstretched(self):
        for size, mode, colour, kind in (((600, 1200), 'RGB', (250, 0, 0), 'JPEG'), ((3000, 500), 'RGB', (250, 0, 0), 'PNG'),
                                         ((40, 40), 'RGBA', (250, 0, 0, 255), 'PNG'), ((800, 450), 'L', 90, 'WEBP')):
            with self.subTest(size=size, kind=kind):
                with Image.open(io.BytesIO(self.service._own_frame_pixels(picture(size, colour, mode, kind)))) as image:
                    self.assertEqual(image.size, (1024, 576))
                    if size == (600, 1200):
                        self.assertGreater(image.getpixel((512, 288))[0], 240)
                        self.assertLess(image.getpixel((20, 288))[0], 200)

    def archive(self):
        self.assertTrue(self.service.export_check(self.pid)['ok'])
        return zipfile.ZipFile(io.BytesIO(self.service.export(self.pid)))

    def test_project_with_own_frames_is_downloaded(self):
        result = self.service.upload_own_frame(self.ids[0], picture())
        with patch.object(self.service, 'scene_snapshot', side_effect=DomainError('no prompt')):
            self.service.upload_own_frame(self.ids[1], picture())
        with self.archive() as archive:
            names = archive.namelist()
            self.assertEqual(len([name for name in names if name.endswith('.png') and '/' not in name]), 3)
            note = json.loads(archive.read(f"metadata/{result['generation_id']}.json"))
        self.assertEqual(note['source'], 'own_frame')
        self.assertNotIn('profile', note['snapshot'])

    def test_lost_service_note_does_not_stop_the_download(self):
        for path in (self.service.root / 'metadata').glob('*.json'):
            path.unlink()
        with self.archive() as archive:
            self.assertIn('manifest.json', archive.namelist())

    def test_lost_picture_is_told_before_the_download(self):
        asset = self.service.db.one('SELECT a.path FROM assets a JOIN generations g ON g.asset_id=a.id WHERE g.id=?',
                                    (self.active(self.ids[1]),))
        (self.service.root / asset['path']).unlink()
        with self.assertRaisesRegex(DomainError, 'Сцена 2'):
            self.service.export_check(self.pid)

    def test_only_an_unreadable_file_is_refused(self):
        before = self.active(self.ids[0])
        with self.assertRaises(DomainError):
            self.service.upload_own_frame(self.ids[0], b'not a picture')
        self.assertEqual(self.active(self.ids[0]), before)


if __name__ == '__main__':
    unittest.main()
