import json
import threading
import unittest
from unittest.mock import Mock, patch

from imagegen.material_search.documentary import collect, metadata_relevance, plan_slots


def commons_image(source_id, title, *, original_date='', license_status='recorded_license'):
    return {
        'provider': 'commons', 'external_id': source_id, 'canonical_source_id': f'commons:photo:{source_id}',
        'media_type': 'photo', 'title': title, 'description': title, 'license_name': 'Public domain',
        'rights_status': license_status, 'provider_metadata': {'original_date': original_date},
    }


class DocumentaryInsertsTests(unittest.TestCase):
    def test_scene_intents_are_timed_and_existing_edits_are_protected(self):
        quotes = [
            'Помпеи располагались у подножия Везувия.',
            'Тогда Помпеи выглядели так на сохранившихся архивных снимках.',
            'Сегодня Помпеи видны с той же улицы.',
            'Под землёй вулкан имеет несколько слоёв.',
            'Здесь хорошо видна каменная кладка.',
        ]
        starts = [0, 10_000, 14_000, 25_000, 38_000]
        segments = [{
            'segment_key': str(i), 'origin_clip_ids': [str(i)], 'start_ms': start, 'end_ms': start + 4000,
            'quote': quote,
        } for i, (start, quote) in enumerate(zip(starts, quotes))]
        clips = {str(i): {'source_kind': 'scene'} for i in range(len(quotes))}
        clips['4']['footage_overlay'] = {'enabled': False}
        intents = plan_slots(segments, {}, ['Помпеи'], clips, place='Помпеи / Pompeii')
        self.assertEqual([slot['action'] for slot in intents.values()], ['map', 'archive', 'modern', 'diagram'])
        self.assertEqual(intents['0']['subject_entities'], ['Помпеи', 'Pompeii'])
        self.assertEqual(intents['3']['generated_queries'], ['volcano cross section diagram'])

    def test_metadata_verifies_place_type_date_license_and_source_deduplication(self):
        map_req = {'id': 'm', 'action': 'map', 'subject_entities': ['Pompeii'], 'start_ms': 0,
                   'generated_queries': ['Pompeii map']}
        archive_req = {'id': 'a', 'action': 'archive', 'subject_entities': ['Pompeii'], 'period': '1910'}
        self.assertEqual(metadata_relevance(commons_image('x','Imaginary Pompeii map'), map_req), 0)
        self.assertEqual(metadata_relevance(commons_image('x','Rome map'), map_req), 0)
        self.assertEqual(metadata_relevance(commons_image('x','Pompeii street photograph'), map_req), 0)
        self.assertEqual(metadata_relevance(commons_image('x','Pompeii map', license_status='unknown'), map_req), 0)
        self.assertEqual(metadata_relevance(commons_image('x','Pompeii historic photograph', original_date='2022-01-01'), archive_req), 0)
        self.assertGreater(metadata_relevance(commons_image('x','Pompeii historic photograph 1911'), archive_req), 0)

        provider = Mock()
        provider.search.return_value = {'items': [
            commons_image('same', 'Pompeii map'), commons_image('same', 'Pompeii map'),
            commons_image('other', 'Pompeii map'), commons_image('wrong', 'Roman street photograph'),
        ]}
        results, calls, failures = collect(provider, [map_req, {**map_req, 'id': 'later', 'start_ms': 20_000}],
                                          threading.Event(), Mock(), {'commons:photo:other'})
        self.assertEqual(calls, 1)
        self.assertFalse(failures)
        self.assertEqual([row['external_id'] for row in results['m']], ['same'])
        self.assertNotIn('later', results)

    def test_city_search_infers_qualified_name_and_rejects_other_cities(self):
        from imagegen.material_search.pixabay_scenario import combined_queries, combined_relevance

        quotes = [
            'Под улицами небольшого американского города загорелась земля.',
            'Город назывался Централия. На карте он выглядел как обычный город.',
            'Рабочие показывали образец антрацита.',
            'Опасность была не в заброшенном здании.',
        ]
        segments = [{'segment_key':str(i), 'origin_clip_ids':[str(i)], 'start_ms':i*15000,
                     'end_ms':i*15000+4000, 'quote':quote} for i, quote in enumerate(quotes)]
        clips = {str(i):{'source_kind':'scene'} for i in range(len(quotes))}
        project = {'title':quotes[0], 'story':' '.join(quotes)}
        automatic = plan_slots(segments, {}, ['Пенсильвания', 'Чикаго'], clips,
                               project=project, include_illustrations=True)
        self.assertEqual(list(automatic), ['0','1','2'])
        self.assertEqual(automatic['0']['location'], 'Централия')
        self.assertEqual(automatic['0']['action'], 'incident')
        self.assertIn('Centralia Pennsylvania map', combined_queries(list(automatic.values())))
        self.assertNotIn('city', combined_queries(list(automatic.values())))

        matched = commons_image('real', 'Fire under Centralia, Pennsylvania in December 2006.jpg')
        incorrect = (
            commons_image('other', 'House fire in Centralia, Washington'),
            commons_image('city', 'New York City skyline'),
            commons_image('wrong-format', 'Map of Centralia, Columbia County, Pennsylvania'),
        )
        for item in incorrect:
            self.assertEqual(combined_relevance(item, automatic['0']), 0, item['title'])
        self.assertGreater(combined_relevance(matched, automatic['0']), .8)
        self.assertEqual(combined_relevance(matched, automatic['1']), 0)
        self.assertGreater(combined_relevance(incorrect[2], automatic['1']), .8)
        self.assertEqual(combined_relevance(commons_image('wrong','Pile of documents'), automatic['2']), 0)
        self.assertGreater(combined_relevance(commons_image('coal','Anthracite coal sample'), automatic['2']), .6)
        banner = commons_image('banner','Centralia, Pennsylvania page banner.jpg')
        banner['description'] = 'Burning coal seam near the town.'
        self.assertEqual(combined_relevance(banner, automatic['2']), 0)

    def test_rejects_conflicting_period_and_medium_in_an_exact_location(self):
        place = {'subject_entities':['Centralia'], 'location':'Централия'}
        current_street = {**place, 'action':'modern', 'quote':'Сегодня видны пустые улицы.'}
        wrong_street = commons_image('trench','Failed coal fire interception trench, Centralia, Pennsylvania',
                                    original_date='2010-01-01')
        wrong_street['description'] = 'Mine trench near the old highway'
        self.assertEqual(metadata_relevance(wrong_street, current_street), 0)

        archive = {**place, 'action':'archive', 'quote':'Рядом с шахтами строились дома.'}
        deserted = commons_image('road','Abandoned street, Centralia, Pennsylvania',original_date='1999-01-01')
        self.assertEqual(metadata_relevance(deserted, archive), 0)
        historic = commons_image('old','Centralia, Pennsylvania 1971.jpg')
        historic['description'] = 'Aerial photograph of the inhabited town before it was abandoned.'
        self.assertGreater(metadata_relevance(historic, archive), .8)

        diagram = {'action':'diagram', 'subject_entities':['coal mine']}
        photograph = commons_image('wood','Burned wood in coal fire interception trench')
        photograph['description'] = 'View of the cross-section exposed below the old coal mine.'
        self.assertEqual(metadata_relevance(photograph, diagram), 0)
        self.assertGreater(metadata_relevance(commons_image('diagram','Coal mine cross-section diagram'), diagram), .6)

    def test_residential_scene_search_and_original_verification_use_the_same_contract(self):
        from imagegen.material_search.documentary import verification_requirement

        quotes = ['Магазин и церковь, дорога и соседский дом были',
                  'Сегодня в бывших жилых кварталах можно увидеть улицы, не ведущие к прежним домам.']
        rows = [{'segment_key':str(i),'start_ms':i*10000,'end_ms':i*10000+4000,
                 'origin_clip_ids':[str(i)],'quote':quote} for i,quote in enumerate(quotes)]
        plan = plan_slots(rows, {}, ['Централия'], {str(i):{'source_kind':'scene'} for i in range(2)},
                          project={'world':'Город Централия', 'story':' '.join(quotes)})
        early, late = plan['0'], plan['1']
        self.assertEqual(early['action'], 'archive_settlement')
        self.assertEqual(late['action'], 'residential_remains')
        late['subject_entities_json'] = json.dumps(late['subject_entities'])
        highway = commons_image('highway','Centralia, Pennsylvania graffiti highway',original_date='2019-01-01')
        panorama = commons_image('skyline','Centralia Skyline.jpg',original_date='2010-01-01')
        panorama['description'] = 'Centralia, Pennsylvania as seen from South Street.'
        avenue = commons_image('avenue','Abandoned avenue in Centralia, Pennsylvania',original_date='2016-08-10')
        self.assertEqual(metadata_relevance(highway,early),0)
        self.assertEqual(metadata_relevance(highway,late),0)
        self.assertEqual(metadata_relevance(panorama,late),0)
        self.assertGreater(metadata_relevance(avenue,late),.8)
        verified = verification_requirement(late, source=avenue)
        self.assertNotIn('subject_entities_json',verified)
        self.assertEqual(verified['subject_entities'],[])
        self.assertIn('Пустая жилая улица',verified['quote'])
        self.assertEqual(verification_requirement(late,source=panorama)['subject_entities'],late['subject_entities'])

    def test_unqualified_city_search_cannot_accept_an_unrelated_skyline(self):
        from imagegen.material_search.pixabay_scenario import combined_queries, combined_relevance

        req = {'quote':'Улицы города выглядели пустыми.'}
        self.assertNotIn('city', combined_queries([req]))
        self.assertEqual(combined_relevance(commons_image('wrong','City skyline New York'), req), 0)

    def test_svg_maps_enter_only_as_raster_previews_in_documentary_search(self):
        from tests.test_material_search_core import TestMaterialSearchCore

        fixture = TestMaterialSearchCore()
        fixture.setUp()
        self.addCleanup(fixture.conn.close)
        provider = fixture.service.providers['commons']
        preview = 'https://upload.wikimedia.org/wikipedia/commons/thumb/1/12/Plan.svg/1600px-Plan.svg.png'
        info = {
            'url': 'https://upload.wikimedia.org/wikipedia/commons/1/12/Plan.svg',
            'thumburl': preview, 'mime': 'image/svg+xml', 'width': 2400, 'height': 1600,
            'thumbwidth': 1600, 'thumbheight': 1067,
            'extmetadata': {'LicenseShortName': {'value': 'CC BY 4.0'}},
        }
        response = {'query': {'pages': [
            {'pageid': 1, 'title': 'File:Plan of Pompeii.svg', 'imageinfo': [info]},
            {'pageid': 2, 'title': 'File:Other map.svg',
             'imageinfo': [{**info, 'thumburl': 'https://elsewhere.invalid/plan.png'}]},
        ]}}
        with patch('imagegen.material_search.providers.commons.urllib.request.build_opener') as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
            self.assertFalse(provider.search('Pompeii map')['items'])
            result = provider.search('Pompeii map', filters={'include_rendered_svg': True})
        self.assertEqual(len(result['items']), 1)
        self.assertEqual(result['items'][0]['download_url'], preview)
        self.assertEqual((result['items'][0]['width'], result['items'][0]['height']), (1600, 1067))
        self.assertEqual(provider.resolve('1').license_name, 'CC BY 4.0')

    def test_discovery_and_application_use_existing_montage_pipeline(self):
        from tests.test_material_search_core import TestMaterialSearchCore

        fixture = TestMaterialSearchCore()
        fixture.setUp()
        self.addCleanup(fixture.conn.close)
        fixture.conn.row_factory = lambda cursor, row: {d[0]: row[i] for i, d in enumerate(cursor.description)}
        ms = fixture.service
        pid = 'proj_123'
        quote = 'Помпеи располагались на склоне. Здесь уместна карта.'
        base = {'edit_clip_id': 'clip_1', 'trim_in_ms': 0, 'trim_out_ms': 4000, 'playback_rate': 1,
                'source_kind': 'scene', 'source_image_asset_id': 'scene-asset', 'prompt': quote}
        fixture.montage_doc = {'revision': 3, 'clips': [base],
                               'narration_clips': [{'id': 'clip_1', 'text': quote}]}
        fixture.mock_service.media_matching.compute_voice_hash.return_value = 'voice-1'
        provider = ms.jobs.providers['commons'] = Mock()
        provider.capabilities.return_value = {'supports_batch': True}
        provider.search.return_value = {'items': [commons_image('map', 'Pompeii map')]}
        ms.jobs._verify_candidate_visual = Mock(return_value={'semantic_status': 'matched'})

        with patch('imagegen.material_search.jobs.threading.Thread'), \
             patch('imagegen.material_search.planner.logical_segments', return_value=[
                 {'replace_clip_ids': ['clip_1'], 'narration_origin_clip_id': 'clip_1', 'quote': quote,
                  'start_ms': 0, 'end_ms': 4000, 'duration_ms': 4000}]):
            result = ms.start_auto_search(pid, documentary_place='Помпеи / Pompeii')
        job_id, plan_id = result['job']['id'], result['plan']['plan_id']
        self.assertTrue(result['plan']['options']['documentary_insert'])
        self.assertIsNone(ms.latest_auto_search(pid)['job'])
        self.assertEqual(ms.latest_auto_search(pid, documentary=True)['job']['id'], job_id)
        req_rows = fixture.mock_db.all('SELECT * FROM material_search_requirements WHERE plan_id=?', (plan_id,))
        self.assertEqual(req_rows[0]['action'], 'map')
        with patch('imagegen.material_search.pixabay_scenario.used_sources', return_value=set()):
            ms.jobs._run_job(pid, job_id, plan_id, ['commons'], req_rows, threading.Event())
        status = ms.get_job(pid, job_id)
        self.assertEqual(status['state'], 'completed', status.get('error_message'))
        fixture.mock_service.editing.save.assert_not_called()
        provider.import_selected.assert_not_called()
        candidates = ms.get_job_candidates(pid, job_id)
        self.assertEqual(len(candidates), 1)

        media = {'id': 'imported', 'original_name': 'source map', 'media_type': 'photo',
                 'file_path': 'map.png', 'width': 1600, 'height': 900, 'sha256': 'abc'}
        provider.import_selected.return_value = {'item': media}
        fixture.mock_service.media_library.get_item.return_value = media
        fixture.mock_service.asset.return_value = {**media, 'project_id': pid}
        with patch('imagegen.media_segment_placement.logical_segments',
                   return_value=[{'replace_clip_ids': ['clip_1'], 'start_ms': 0, 'end_ms': 4000}]), \
             patch('imagegen.media_single_use.used_in_project', return_value=set()):
            applied = ms.apply_candidate_to_segment(pid, candidates[0]['id'], expected_revision=3)
        overlay = applied['document']['clips'][0]['footage_overlay']
        self.assertEqual(overlay['camera_motion']['preset'], 'gentle_push_in')
        self.assertEqual(applied['document']['clips'][0]['source_image_asset_id'], 'scene-asset')
        self.assertEqual(overlay['trim_out_ms'], 4000)
        self.assertIn('топографический план', ms.jobs._verify_candidate_visual.call_args.args[1]['quote'])

    def test_review_searches_both_and_confirmed_material_skips_visual_review(self):
        from tests.test_material_search_core import TestMaterialSearchCore

        fixture = TestMaterialSearchCore()
        fixture.setUp()
        self.addCleanup(fixture.conn.close)
        fixture.conn.row_factory = lambda cursor, row: {d[0]: row[i] for i, d in enumerate(cursor.description)}
        ms, service = fixture.service, fixture.mock_service
        service.material_search = ms
        pid = 'proj_123'
        quotes = {'first': 'Подводная лодка проекта 941 вышла в море.',
                  'second': 'Подводная лодка проекта 955 «Борей» вышла в море.'}
        service.project.return_value = {'id':pid,'title':'Подводная лодка проекта 941 «Акула»','story':' '.join(quotes.values())}
        clips = [{'edit_clip_id':cid, 'trim_in_ms':0, 'trim_out_ms':4000, 'source_kind':'scene',
                  'source_image_asset_id':f'asset-{cid}', 'prompt':quote}
                 for cid,quote in quotes.items()]
        import hashlib

        story = ' '.join(quotes.values())
        audio = {'asset_id':'voice','trim_in_ms':0,'trim_out_ms':8000}
        cues = []
        for index,clip in enumerate(clips):
            quote = quotes[clip['edit_clip_id']]
            start = story.index(quote)
            clip['voice_source_binding'] = {'quote':quote,'start':start,'end':start+len(quote)}
            cues.append({'clip_id':clip['edit_clip_id'],'quote':quote,'start_ms':index*4000,'end_ms':(index+1)*4000})
        fixture.montage_doc = {'revision':3,'clips':clips,'timing_mode':'voice_fit',
                               'audio_tracks':[{'role':'voice'}],
                               'voice_fit':{'cues':cues,'audio_binding':audio,
                                            'story_sha256':hashlib.sha256(story.encode()).hexdigest()}}
        prior_get = service.editing.get.side_effect
        service.editing.get.side_effect = lambda project: {
            **prior_get(project),'timeline':{'clips':[{'edit_clip_id':cue['clip_id'],'base_end_ms':cue['end_ms']} for cue in cues]}}
        segments = [{'replace_clip_ids':[cid], 'quote':quote, 'start_ms':i*4000, 'end_ms':(i+1)*4000,
                     'duration_ms':4000} for i,(cid,quote) in enumerate(quotes.items())]
        service.media_matching.compute_voice_hash.return_value = 'voice-hash'
        for name in ('commons','pixabay'):
            provider = ms.jobs.providers[name] = ms.providers[name] = Mock()
            provider.capabilities.return_value = {'supports_batch':True,'auth_configured':True}
            provider.search.return_value = {'ok':True,'items':[]}
        ms.jobs.providers['commons'].search.side_effect = lambda **opts: {
            'items':[commons_image('archived', 'Project 941 Typhoon submarine')] if 'Typhoon' in opts['query'] else []}
        video = {**commons_image('stock', 'Project 955 Borei submarine'), 'provider':'pixabay',
                 'media_type':'video', 'duration_ms':5000, 'canonical_source_id':'pixabay:video:stock'}
        ms.jobs.providers['pixabay'].search.side_effect = lambda **opts: {
            'items':[video] if 'Borei' in opts['query'] and opts['filters']['media_type']=='video' else []}
        items = {'archived':{'id':'archive-media','original_name':'Archive','media_type':'photo','sha256':'archive-hash',
                             'width':1280,'height':720,'file_path':'fixture-archived.jpg'},
                 'stock':{'id':'stock-media','original_name':'Stock','media_type':'video','sha256':'stock-hash',
                          'width':1280,'height':720,'file_path':'fixture-stock.mp4','duration_ms':5000}}
        for provider in (ms.providers['commons'],ms.providers['pixabay']):
            provider.import_selected.side_effect = lambda _pid,key,_kind: {'item':items[key]}
        service.media_library.get_item.side_effect = lambda _,item_id: next(x for x in items.values() if x['id']==item_id)
        ms.jobs._verify_candidate_visual = Mock(side_effect=lambda item,_: {
            'semantic_status':'rejected' if item['external_id']=='stock-media' else 'matched',
            'reason':'Другой тип судна'})
        original_save = service.editing.save.side_effect
        def save(project, payload, **kwargs):
            kwargs['guard']()
            result = original_save(project,payload,**kwargs)
            fixture.montage_doc = {**result['document'],'revision':result['revision']}
            return result
        service.editing.save.side_effect = save

        with patch('imagegen.material_search.jobs.threading.Thread'), patch(
                'imagegen.material_search.planner.logical_segments',return_value=segments), patch(
                'imagegen.montage_voice_fit.audio_binding',return_value=audio), patch(
                'imagegen.material_search.ai_stock.api_key',return_value=''):
            result = ms.start_auto_search(pid,review_candidates=True)
        job,plan = result['job'],result['plan']
        self.assertEqual(set(plan['preferred_providers']),{'commons','pixabay'})
        self.assertEqual(len(plan['options']['voice_segments']),2)
        reqs = fixture.mock_db.all('SELECT * FROM material_search_requirements WHERE plan_id=?',(plan['plan_id'],))
        self.assertEqual(len(reqs),2)
        with patch('imagegen.material_search.pixabay_scenario.used_sources',return_value=set()), patch(
                'imagegen.media_segment_placement.logical_segments',return_value=segments), patch(
                'imagegen.media_single_use.used_in_project',return_value=set()):
            ms.jobs._run_job(pid,job['id'],plan['plan_id'],['commons','pixabay'],reqs,threading.Event())
            status = ms.get_job(pid,job['id'])
            self.assertEqual(status['stage'],'ready_for_review',status.get('error_message'))
            candidates = ms.get_job_candidates(pid,job['id'])
            self.assertEqual({c['provider'] for c in candidates}, {'commons','pixabay'})
            service.editing.save.assert_not_called()
            ms.jobs._verify_candidate_visual.assert_not_called()
            candidate = next(c for c in candidates if c['provider']=='pixabay')
            with fixture.mock_db.transaction() as db:
                db.execute("UPDATE material_search_candidates SET semantic_status='rejected' WHERE id=?", (candidate['id'],))
            saved = ms.apply_candidate_to_segment(pid,candidate['id'],expected_revision=3,user_confirmed=True)
            ms.jobs._verify_candidate_visual.assert_not_called()
        self.assertEqual(saved['document']['clips'][1]['source_image_asset_id'],'asset-second')
        overlay = saved['document']['clips'][1]['footage_overlay']
        self.assertEqual((overlay['overlay_start_ms'],overlay['trim_out_ms'],overlay['muted']),(4000,4000,True))
