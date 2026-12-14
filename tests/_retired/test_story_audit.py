import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from imagegen.db import uid, dump, now
from imagegen.domain import DomainError
from imagegen.service import Service
from imagegen.story_audit import audit_chunk, audit_results, regenerate_audit, ensure_skull_reference, _parse_audit
from imagegen.forgotten_cities.prompts import build_prompt_packet
from imagegen.forgotten_cities.grounding import enforce_source_constraints
from tests import test_reference_casting_flow as casting
from tests.helpers import png


class StoryAuditTests(unittest.TestCase):
    setUp = casting.ReferenceCastingFlowTests.setUp
    post = casting.ReferenceCastingFlowTests.post
    cast = casting.ReferenceCastingFlowTests.cast
    finish = casting.ReferenceCastingFlowTests.finish

    def ready(self):
        scene = self.service.detail(self.pid)['scenes'][0]
        data = png()
        Path(self.tmp.name, 'ready.png').write_bytes(data)
        asset_id = uid()
        with self.service.db.transaction() as conn:
            gid = self.service.insert_generation(conn, self.pid, 'scene', {}, scene_id=scene['id'], scene_revision=1)
            conn.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)', (asset_id,self.pid,gid,'ready.png','digest',1024,576,len(data)))
            conn.execute("UPDATE generations SET state='succeeded',asset_id=? WHERE id=?", (asset_id,gid))
            conn.execute('UPDATE scenes SET active_generation_id=? WHERE id=?', (gid,scene['id']))
        return scene['id']

    def reviewer(self, sid, status='meaning'):
        return SimpleNamespace(request=Mock(return_value={'frames':[{'scene_id':sid,'status':status,
            'observed':'Пустой город','reason':'Нужен вид действующего города.',
            'corrected_prompt':'Eye-level view of a maintained ancient city, complete adobe houses.' if status in ('meaning','variety') else ''}]}))











    def test_audit_does_not_replace_inhabited_city_with_empty_ruins(self):
        quote='Для жителей здесь готовят, хранят вещи и работают.'
        project=self.service.project(self.pid);project['story']=quote
        scene=self.service.detail(self.pid)['scenes'][0]
        scene['data'].update(source_quote=quote,source_start=0,audit_source_quote=quote,
            audit_visual_direction='Empty eroded ruins, no people.',audit_required_artifacts=[])
        contract=self.service._ground_forgotten_scene(scene,project)['data']['forgotten_cities_prompt_contract']
        self.assertEqual(contract['city_population'],'inhabited')
        self.assertIn('inhabited ancient city',contract['visual_direction'])
        self.assertNotIn('Empty eroded ruins',contract['visual_direction'])
