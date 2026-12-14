"""Animation of a finished still must depend on the saved image, not on the image prompt.

Regression for: a scene whose still-prompt exceeds the Flow limit (ready_for_flow=False)
used to be dropped from animation_jobs even though its image was already rendered.
Runs on a plain project (no channel profile)."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from imagegen.service import Service
from tests.helpers import project_with_rendered_scene


class AnimationSourceReadyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix='ff_anim_ready_')
        self.service = Service(Path(self.temp_dir))
        self.addCleanup(shutil.rmtree, self.temp_dir, True)

    def _prompts_marked_not_ready(self):
        original = Service.project_prompts

        def wrapper(service, *args, **kwargs):
            result = original(service, *args, **kwargs)
            for scene in result.get('scenes', []):
                scene['ready_for_flow'] = False
                scene['flow_error'] = 'Условия кадра не помещаются в предел Flow после упаковки без обрезки.'
            return result
        return patch.object(Service, 'project_prompts', wrapper)

    def test_finished_still_is_animated_even_if_image_prompt_is_over_limit(self):
        pid, ids, _ = project_with_rendered_scene(self.service, 1)
        self.service.select_scene_animation_engine(ids[0], 'omni_flash')
        with self._prompts_marked_not_ready():
            self.service.start_animation_generation(pid, scene_ids=[ids[0]])
            jobs = self.service.animation_jobs(pid)['jobs']
        self.assertEqual([j['scene_id'] for j in jobs], [ids[0]])
        self.assertEqual(jobs[0]['engine'], 'omni_flash')
        self.assertTrue(jobs[0]['source_image_asset_id'])

    def test_scene_without_saved_image_is_not_animated(self):
        pid, ids, _ = project_with_rendered_scene(self.service, 1)
        self.service.select_scene_animation_engine(ids[0], 'omni_flash')
        with self.service.db.transaction() as conn:
            conn.execute('UPDATE scenes SET active_generation_id=NULL WHERE id=?', (ids[0],))
        self.service.start_animation_generation(pid, scene_ids=[ids[0]])
        self.assertEqual(self.service.animation_jobs(pid)['jobs'], [])


if __name__ == '__main__':
    unittest.main()
