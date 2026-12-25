"""The study of a channel's style: scenes, shares, places, honest abilities, stored decisions. No network and no keys."""
import io
import json
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from PIL import Image

from imagegen.animation import smart_ken_burns_motion
from imagegen.db import now
from imagegen.domain import DomainError
from imagegen.niche_routes import dispatch_niches
from imagegen.server import Application
from imagegen.style_study.abilities import ability
from imagegen.style_study import abilities, count, frames, moves, pilot, profile, review, story, study

CHANNEL = 'UC' + 's' * 22
VIDEOS = ['aaaaaaaaaaa', 'bbbbbbbbbbb', 'ccccccccccc']


def frame(base, *over):
    return {'base': base, 'over': list(over), 'size': 'крупно', 'background': 'белый'}


def film(n, answers):
    return {'id': VIDEOS[n], 'title': 'Ролик', 'times': [5. * i for i in range(len(answers))], 'frames': answers,
            'duration': 5 * len(answers), 'scenes': len(answers)}


class CountTest(unittest.TestCase):
    def test_shares_places_and_defaults(self):
        found = count.techniques([
            film(0, [frame('карта', 'субтитры')] * 2 + [frame('фото')] + [frame('карта')] * 5 + [None, frame(count.EMPTY)]),
            film(1, [frame('фото')] * 8 + [frame('ведущий')])])
        by = {item['name']: item for item in found}
        self.assertEqual(by['фото']['share'], 53)                      # 9 of 17: unknown and empty frames do not count
        self.assertEqual((by['карта']['share'], by['карта']['videos']), (41, 1))
        self.assertEqual(by['карта']['places'][0], {'video': VIDEOS[0], 'frame': 5, 'time': 15., 'length': 5})
        self.assertTrue(by['фото']['take'])
        self.assertFalse(by['ведущий']['take'])                        # Mirage cannot do it: off until the user decides
        self.assertEqual([item['kind'] for item in found], ['base'] * 3 + ['over'])

    def test_an_accident_is_not_a_technique(self):
        many = [frame('фото')] * 60
        self.assertEqual([t['name'] for t in count.techniques([film(0, many + [frame('график')])])], ['фото'])
        self.assertIn('график', [t['name'] for t in count.techniques([film(0, many + [frame('график')]), film(1, many + [frame('график')])])])

    def test_agreement(self):
        self.assertEqual(count.agreement({0: frame('фото'), 1: frame('карта')}, {0: frame('фото'), 1: frame('схема')}), 50)
        self.assertIsNone(count.agreement({}, {}))        # Google has not answered: nothing to compare

    def test_every_technique_says_what_to_do(self):
        for table in abilities.KINDS.values():
            for name, (about, status, how) in table.items():
                self.assertIn(status, (abilities.YES, abilities.PARTLY, abilities.NO), name)
                self.assertTrue(about and how, name)
        self.assertEqual(abilities.ability('base', 'что-то новое')['status'], abilities.PARTLY)


class FramesTest(unittest.TestCase):
    def test_neighbours_of_one_picture_are_one_scene(self):
        red, almost, blue = (Image.new('RGB', frames.SIZE, colour) for colour in ('#aa2020', '#ac2222', '#2020aa'))
        self.assertEqual(frames.scenes([red, almost, blue, blue, red]), [[0, 1], [2, 3], [4]])
        self.assertEqual(frames.palette([red, red, blue], 2)[0], '#aa2020')

    def test_frames_are_cut_from_the_sheets_once(self):
        sheet = Image.new('RGB', (960, 540))
        for n in range(9):
            sheet.paste((n * 25, 0, 0), (n % 3 * 320, n // 3 * 180, n % 3 * 320 + 320, n // 3 * 180 + 180))
        info = {'title': 'Т', 'duration': 60, 'chapters': None}
        board = {'rows': 3, 'columns': 3, 'width': 320, 'height': 180, 'fps': .2, 'fragments': [{'url': 'x'}, {'url': 'y'}]}
        with TemporaryDirectory() as root, patch.object(frames, 'describe_video', return_value=(info, board)) as asked, \
                patch.object(frames, '_sheet', return_value=sheet):
            from pathlib import Path
            for _ in range(2):
                result = frames.load(VIDEOS[0], Path(root))
            self.assertEqual(asked.call_count, 1)
            self.assertEqual(result['times'], [5. * n for n in range(12)])       # the blank tail of the last sheet is dropped
            self.assertAlmostEqual(frames.pictures(Path(root), VIDEOS[0], 12)[10].getpixel((9, 9))[0], 25, delta=4)

    def test_only_youtube_pictures_are_opened(self):
        for url in ('http://i.ytimg.com/a', 'https://example.com/a', 'file:///c:/a'):
            with self.assertRaises(frames.NoFrames):
                frames._sheet(url)


class CloseLookTest(unittest.TestCase):
    def test_pieces_do_not_overlap_and_prefer_a_change_of_chapter(self):
        self.assertEqual(moves.pieces(600, []), [0, 290, 450])
        self.assertEqual(moves.pieces(600, [[0, 'а'], [250, 'б'], [500, 'в']]), [0, 240, 450])
        self.assertEqual(moves.pieces(25, []), [0])
        for duration in range(31, 200):
            starts = moves.pieces(duration, [])
            self.assertTrue(all(start + moves.PIECE <= duration for start in starts))

    def test_clock_of_the_piece_or_of_the_whole_video(self):
        for shift in (0, 100):
            answer = moves._Piece.model_validate({'shots': [{'at': shift, 'join': 'сдвиг', 'move': 'наезд'}, {'at': shift + 5, 'join': 'сдвиг', 'move': 'полёт'},
                                                            {'at': shift + 3, 'join': 'сдвиг'}, {'at': 900}], 'titles': ' а  б '})
            with patch('imagegen.style_study.look.ask_google', return_value=(answer, .001)):
                shots, titles, _ = moves.watch('k', 'm', VIDEOS[0], 100, 120)
            self.assertEqual(shots, [{'time': 100, 'join': '', 'move': 'наезд'}, {'time': 105, 'join': 'сдвиг', 'move': ''}])
            self.assertEqual(titles, 'а б')

    def test_speech_and_scheme(self):
        track = json.dumps({'events': [{'tStartMs': 0}, {'tStartMs': 1500, 'segs': [{'utf8': 'Привет, '}, {'utf8': 'город'}]}]}).encode()
        info = {'language': 'ru', 'automatic_captions': {'en': [], 'ru-orig': [{'ext': 'json3', 'url': 'https://www.youtube.com/api/timedtext?v=1'}]}}
        with patch.object(story, 'urlopen', return_value=io.BytesIO(track)):
            self.assertEqual(story.speech(info), [[1.5, 'Привет, город']])
        info['automatic_captions']['ru-orig'][0]['url'] = 'https://example.com/x'
        self.assertEqual(story.speech(info), [])
        self.assertEqual(story.words_per_minute([[0, 'слово ' * 100]], 60), 100)
        rows = [[0, '[Музыка]'], [1, '>> Город спал.'], [3, 'Город спал.'], [5, 'Утром [смех] пришли'], [7, 'люди.'], [60, 'Вторая глава.']]
        self.assertEqual(story.plain_text(rows, [[0, 'А'], [60, 'Б']]), 'Город спал. Утром пришли люди.\n\nВторая глава.')
        long = story.plain_text([[n, f'слово{n} ' * 12] for n in range(60)])
        self.assertTrue(all(len(part) < 750 for part in long.split('\n\n')))
        self.assertEqual(len(long.split()), 60 * 12)
        scheme = story.rules({'opening': 'вопрос', 'blocks': [{'name': 'Факт', 'what': 'называет'}], 'repeat': '', 'ending': 'вывод', 'tone': ''}, 140)
        self.assertEqual(scheme, 'Начало: вопрос\n1. Факт: называет\nКонец: вывод\nТемп речи: около 140 слов в минуту.')


class StudyTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        app = Application(temporary.name)
        self.service, self.jobs = app.service, app.niche_jobs
        hits = [{'Название': 'Х', 'Просмотры': 9, 'Ссылка на видео': 'https://www.youtube.com/watch?v=' + v} for v in VIDEOS[:2]]
        with self.service.db.transaction() as conn:
            self.jobs.catalog.remember(conn, [{'Канал': 'Город', 'Тип': 'взлетел', '_Хиты': hits,
                                               'Ссылка на канал': 'https://www.youtube.com/channel/' + CHANNEL}], 'ru', now())
        self.answers = lambda images: {n: frame('карта' if n % 2 else 'план города') for n in range(images)}
        self.asked = 0
        for item in (patch.object(study.Studies, '_key', return_value='k'), patch.object(study.frames, 'load', self.load),
                     patch.object(study, 'look', self.look), patch.object(moves, 'manner', self.manner), patch.object(moves, 'watch', self.watch),
                     patch.object(review, 'fetch', side_effect=TimeoutError('https://signed'))):
            item.start()
            self.addCleanup(item.stop)

    def load(self, video, folder, check):
        if video == VIDEOS[2]:
            raise frames.NoFrames(video)
        (folder / video).mkdir(parents=True, exist_ok=True)
        for n in range(12):
            Image.new('RGB', frames.SIZE, (n * 20, 255 - n * 20, 90)).save(folder / video / f'{n}.jpg')
        return {'id': video, 'title': 'Т', 'duration': 60, 'chapters': 0, 'times': [5. * n for n in range(12)]}

    def look(self, key, model, picture, images):
        self.asked += 1
        self.assertEqual(Image.open(io.BytesIO(picture)).format, 'JPEG')
        return self.answers(images), .001

    def manner(self, key, model, picture):
        return {'style': 'flat 2D illustration with thin outlines', 'lines': 'thin dark outlines', 'background': 'plain light', 'light': ''}, .001

    def watch(self, key, model, video, start, end):
        return [{'time': start + n * 4., 'join': 'наезд внутрь' if n else '', 'move': 'наезд'} for n in range(5)], 'всплывают', .002

    def call(self, method, path, data=None):
        return dispatch_niches(self.jobs, method, '/api/niches/' + path, data or {})

    def run_study(self, videos=VIDEOS[:2]):
        job = self.call('POST', 'style', {'channel': CHANNEL, 'videos': ['https://youtu.be/' + v for v in videos]})['job_id']
        deadline = time.monotonic() + 20
        while (state := self.jobs.status(job))['state'] not in ('done', 'error'):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.02)
        while self.jobs.active:
            time.sleep(.01)
        return state

    def test_study_keep_repeat_remove(self):
        self.assertEqual(self.call('GET', 'style/' + CHANNEL)['offered'],
                         ['https://www.youtube.com/watch?v=' + v for v in VIDEOS[:2]])
        state = self.run_study(VIDEOS)                                  # the third video gives no frames and is skipped
        self.assertEqual(state['state'], 'done', state['message'])
        self.assertEqual(self.asked, 5)                                 # two sheets for each video, the first one twice
        found = self.call('GET', 'style/' + CHANNEL)['study']
        self.assertEqual((len(found['videos']), found['agreement'], found['known'], found['cost']), (2, 100, 100, .012))
        self.assertEqual({t['name'] for t in found['techniques']}, {'карта', 'план города', 'наезд внутрь', 'наезд'})
        self.assertEqual(found['exact_pace'], 4.)
        self.assertNotIn('speech', found['videos'][0])
        self.assertTrue(self.call('GET', f'style/{CHANNEL}/{VIDEOS[0]}/3'))
        kept = self.call('POST', 'style/keep', {'channel': CHANNEL, 'kind': 'base', 'name': 'карта', 'take': False})
        self.assertFalse(next(t for t in kept['study']['techniques'] if t['name'] == 'карта')['take'])
        self.run_study()
        again = self.call('GET', 'style/' + CHANNEL)['study']['techniques']
        self.assertEqual({t['name']: t['take'] for t in again}, {'карта': False, 'план города': True, 'наезд внутрь': True, 'наезд': True})
        self.assertIsNone(self.call('POST', 'style/remove', {'channel': CHANNEL})['study'])
        with self.assertRaises(DomainError):
            self.call('GET', f'style/{CHANNEL}/{VIDEOS[0]}/3')

    def test_the_text_of_a_video_is_read_on_request_and_stays_out_of_the_study(self):
        self.run_study()
        path = f'style/{CHANNEL}/{VIDEOS[0]}/text'
        with patch.object(frames, 'describe_video', side_effect=TimeoutError('https://signed')), self.assertRaises(DomainError) as refused:
            self.call('GET', path)
        self.assertNotIn('signed', str(refused.exception))
        with patch.object(frames, 'describe_video', return_value=({}, None)), patch.object(story, 'speech', return_value=[[0, 'Город спал.'], [4, 'Все ушли.']]):
            self.assertEqual(self.call('GET', path), {'text': 'Город спал. Все ушли.', 'words': 4})
        self.assertNotIn('Город спал', json.dumps(self.call('GET', 'style/' + CHANNEL), ensure_ascii=False))
        with patch.object(frames, 'describe_video', return_value=({}, None)), self.assertRaisesRegex(DomainError, 'нет субтитров'):
            self.call('GET', f'style/{CHANNEL}/{VIDEOS[1]}/text')
        with self.assertRaises(DomainError):
            self.call('GET', f'style/{CHANNEL}/{VIDEOS[2]}/text')

    REVIEW = {'promise': 'Обещание', 'hook': 'Вопрос', 'likes': 'Голос', 'plan': ['Шаг'], 'strong': [
        {'what': 'Без доказательства', 'do': 'Делай хорошо', 'quote': 'этих слов там нет'},
        {'what': 'Начинает с вопроса', 'do': 'Начни с вопроса', 'quote': 'почему город, опустел', 'comments': [1, 1, 77]}],
        'weak': [{'what': 'Затянуто', 'do': 'Сократи середину', 'at': 303}, {'what': 'Пусто', 'do': ''}]}

    def judged(self, cost=.003, **info):
        heat = [{'start_time': n * 6., 'value': 1. if n < 2 else .8 if n == 30 else .02 if n in (49, 50, 51) else .3} for n in range(100)]
        info = {'duration': 600, 'title': 'Город', 'view_count': 1000, 'like_count': 20, 'upload_date': '20261201', 'heatmap': heat,
                'comments': [{'text': 'Отличный голос', 'like_count': 5}] * 3, **info}
        return [patch.object(review, 'fetch', return_value=info), patch('imagegen.material_search.ai_stock.api_key', return_value='x'),
                patch.object(story, 'speech', return_value=[[2, 'Почему город'], [5, 'опустел за одну ночь']]), patch.object(story, 'structure', return_value=(None, 0.)),
                patch.object(study.Studies, '_merge'), patch('imagegen.material_search.ai_stock.ask_json', return_value=(review._Review.model_validate(self.REVIEW), {'cost_usd': cost}))]

    def test_strong_and_weak_sides_have_proofs_and_reach_the_profile(self):
        self.run_study()
        self.assertEqual(self.call('GET', 'style/' + CHANNEL)['study']['reviews'], {})
        ask = {'channel': CHANNEL, 'video': VIDEOS[0]}
        with self.assertRaisesRegex(DomainError, 'ключ DeepSeek'):
            self.call('POST', 'style/review', ask)
        with self.assertRaises(DomainError):
            self.call('POST', 'style/review', {**ask, 'video': VIDEOS[2]})
        patches = self.judged()
        with patches[0], patches[1], patches[2], patches[5] as asked:
            made = self.call('POST', 'style/review', ask)['study']['reviews'][VIDEOS[0]]
        self.assertEqual([(p['what'], p['at'], p['proofs'], p['take']) for p in made['strong']],
                         [('Начинает с вопроса', 2, ['слова ролика', 'комментарии: 1 из 3'], True), ('Без доказательства', None, [], False)])
        self.assertEqual([(p['at'], p['proofs']) for p in made['weak']], [(300, ['интерес ниже'])])
        self.assertEqual((made['interest']['again'], made['interest']['least']), ([180], [300]))
        self.assertEqual((made['stats']['likes'], made['stats']['day'], asked.call_args[0][2]['again']), (20., '2026-12-01', [180]))
        self.assertNotIn('Отличный голос', json.dumps(self.call('GET', 'style/' + CHANNEL), ensure_ascii=False))     # words of viewers are not kept
        self.call('POST', 'style/keep', {'channel': CHANNEL, 'kind': 'weak', 'name': VIDEOS[0] + ':0', 'take': False})
        with self.assertRaises(DomainError):
            self.call('POST', 'style/keep', {'channel': CHANNEL, 'kind': 'weak', 'name': VIDEOS[0] + ':7', 'take': False})
        rules = self.call('POST', 'style/profile', {'channel': CHANNEL, 'name': 'Мой'})['profile']['story_rules']
        self.assertIn('Совет: Начни с вопроса', rules)
        self.assertNotIn('Сократи', rules)

        patches = self.judged()                         # a new study pays only for the video that has no review yet
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5] as asked:
            self.run_study()
        again = self.call('GET', 'style/' + CHANNEL)['study']['reviews']
        self.assertEqual((asked.call_count, set(again)), (1, set(VIDEOS[:2])))
        self.assertFalse(again[VIDEOS[0]]['weak'][0]['take'])

    def test_interest_needs_enough_data(self):
        self.assertIsNone(review.interest(None, 60))
        flat = review.interest([{'start_time': n, 'value': .5} for n in range(100)], 100)
        self.assertEqual((flat['again'], flat['least']), ([], []))
        self.assertIsNone(review.place_of('да', [[0, 'да']]))

    def test_names_of_one_thing_are_joined(self):
        reply = SimpleNamespace(same={'план города': 'карта', 'карта': 'фото', 'чужое': 'карта'})
        with patch('imagegen.material_search.ai_stock.api_key', return_value='x'), \
                patch('imagegen.material_search.ai_stock.ask_json', return_value=(reply, {'cost_usd': .001})):
            self.run_study()
        self.assertEqual([t['name'] for t in self.call('GET', 'style/' + CHANNEL)['study']['techniques'] if t['kind'] == 'base'], ['карта'])

    def test_money_limit_and_bad_answers(self):
        self.answers = lambda images: (_ for _ in ()).throw(ValueError('broken'))
        self.assertIn('не смог назвать', self.run_study()['message'])
        with patch.object(study, 'MAX_COST_USD', .012):
            self.answers = lambda images: {n: frame('карта') for n in range(images)}
            self.run_study()
            self.assertIn('предел денег', ' '.join(self.call('GET', 'style/' + CHANNEL)['study']['gaps']))
        with patch.object(study, 'MAX_COST_USD', .002):
            self.answers = lambda images: {0: frame('фото')}
            self.assertIn('Кончился предел', self.run_study()['message'])

    def test_a_failed_close_look_keeps_the_quick_study(self):
        def fail(*args):
            raise TimeoutError
        with patch.object(moves, 'watch', fail), patch.object(moves, 'manner', fail):
            self.assertEqual(self.run_study()['state'], 'done')
        found = self.call('GET', 'style/' + CHANNEL)['study']
        self.assertEqual(len(found['gaps']), 4)
        self.assertIn('нужен ключ deepseek', found['gaps'][-1].lower())
        self.assertEqual({t['kind'] for t in found['techniques']}, {'base'})
        self.assertEqual(profile.version_of(found)['style_prompt'], 'flat illustrated map graphics')

    def test_a_sheet_that_hangs_does_not_stop_the_study(self):
        look, calls = self.look, []

        def one_hangs(*args):
            calls.append(1)
            if len(calls) == 5:                     # after the first group of three
                raise TimeoutError
            return look(*args)
        with patch.object(study, 'look', one_hangs):
            self.assertEqual(self.run_study()['state'], 'done')
        self.assertIn('слишком долго', self.call('GET', 'style/' + CHANNEL)['study']['gaps'][0])
        for error, words in ((TimeoutError(), 'слишком долго'), (HTTPError('https://google', 403, 'secret', {}, None), 'проверьте ключ')):
            with patch.object(study, 'look', side_effect=error):
                state = self.run_study()
            self.assertEqual(state['state'], 'error')
            self.assertIn(words, state['message'])

    def test_a_busy_google_does_not_stop_the_look_at_frames(self):
        busy, answer = [HTTPError('https://google', 429, 'busy', {}, None)], self.look

        def once(*args):
            if busy:
                raise busy.pop()
            return answer(*args)
        with patch.object(study, 'look', once), patch.object(study, 'BUSY_WAIT', 0):
            self.assertEqual(self.run_study()['state'], 'done')
        found = self.call('GET', 'style/' + CHANNEL)['study']
        self.assertEqual((found['known'], [g for g in found['gaps'] if 'часть кадров' in g]), (100, []))

    def test_the_limit_of_the_day_is_told_and_not_waited_for(self):
        over = HTTPError('https://google', 429, 'busy', {}, io.BytesIO(b'{"quotaId": "GenerateRequestsPerDayPerProject", "key": "secret"}'))
        with patch.object(study, 'look', side_effect=over), patch.object(study.Studies, '_wait') as waited:
            state = self.run_study()
        self.assertIn('на сегодня кончился лимит', state['message'])
        self.assertNotIn('secret', json.dumps(state))
        waited.assert_not_called()

    def test_a_request_is_sent_again_only_when_it_may_help(self):
        from imagegen.style_study import look
        good = MagicMock()
        good.__enter__.return_value.read.return_value = b'ok'
        overloaded = HTTPError('https://google', 503, 'busy', {}, None)
        with patch.object(look.time, 'sleep'):
            with patch.object(look, 'urlopen', side_effect=[TimeoutError(), overloaded, good]):
                self.assertEqual(look._send(None, 1, 3), b'ok')
            for error, times in ((TimeoutError(), 3), (HTTPError('https://google', 403, 'no', {}, None), 1)):
                with patch.object(look, 'urlopen', side_effect=error) as sent, self.assertRaises(type(error)):
                    look._send(None, 1, 3)
                self.assertEqual(sent.call_count, times)

    def test_a_busy_google_is_asked_again_after_a_pause(self):
        busy, answer = [HTTPError('https://google', 429, 'busy', {}, None)], self.watch

        def watch(*args):
            if busy:
                raise busy.pop()
            return answer(*args)
        with patch.object(moves, 'watch', watch), patch.object(study, 'BUSY_WAIT', 0):
            self.assertEqual(self.run_study()['state'], 'done')
        self.assertIn('наезд', {t['name'] for t in self.call('GET', 'style/' + CHANNEL)['study']['techniques']})

    def test_profile_makes_a_project_without_describing_the_style(self):
        self.run_study()
        with self.assertRaises(DomainError):
            self.call('POST', 'style/topics', {'channel': CHANNEL, 'language': 'ru'})
        made = self.call('POST', 'style/profile', {'channel': CHANNEL, 'name': 'Мой канал'})['profile']
        self.assertEqual((made['version'], made['style_prompt']), (1, 'flat 2D illustration with thin outlines'))
        self.assertIn('раз в 4,0 с', made['animation_rules'])
        self.assertEqual(self.call('POST', 'style/profile', {'channel': CHANNEL, 'name': 'Мой канал'})['profile']['version'], 2)
        self.assertEqual(self.call('POST', 'style/remove', {'channel': CHANNEL})['profile']['id'], made['id'])   # deleting a study does not lose it
        self.run_study()                                                # a new study keeps the link to the profile
        self.assertEqual(self.call('GET', 'style/' + CHANNEL)['profile']['id'], made['id'])

        project = self.service.create_project({'title': 'Т', 'story': 'Город стоял у моря. Люди ушли.', 'mode': 'objects', 'channel_profile_id': made['id']})
        self.assertEqual(project['style'], made['style_prompt'])
        analysis = {'scenes': [{'source_quote': 'Город стоял у моря.', 'characters': []}, {'source_quote': 'Он рос.', 'characters': []},
                               {'source_quote': 'Люди ушли.', 'characters': ['Анна'], 'visible_people': 1}]}
        reply = SimpleNamespace(frames={1: 'карта', 2: 'карта', 3: 'карта'})
        with patch('imagegen.material_search.ai_stock.api_key', return_value='x'), \
                patch('imagegen.material_search.ai_stock.ask_json', return_value=(reply, {'cost_usd': .001})) as asked:
            profile.assign(self.service, project, analysis)
            profile.assign(self.service, project, analysis)
        self.assertEqual({tuple(scene['camera_presets']) for scene in analysis['scenes']}, {('gentle_push_in',)})
        self.assertEqual(smart_ken_burns_motion({**analysis['scenes'][0], 'shot': 'wide'}, 2)['preset'], 'gentle_push_in')
        self.assertEqual(asked.call_count, 1)                           # a repeated save of the storyboard is not paid again
        self.assertEqual([scene.get('technique') for scene in analysis['scenes']], ['карта', None, None])   # not twice in a row, never without a hero
        long, short = profile.directions(self.service, project, analysis['scenes'][0])
        self.assertIn('illustrated map', short)
        self.assertIn('thin dark outlines', long)
        self.assertEqual(len(profile.directions(self.service, project, analysis['scenes'][1])), 1)
        self.assertEqual(profile.directions(self.service, {**project, 'channel_profile_version_id': None}, analysis['scenes'][0]), [])
        self.assertEqual(profile.montage(self.service, project), {'joins': {'наезд внутрь': 100}, 'moves': ['наезд']})
        self.assertEqual(profile.montage(self.service, {}), {'joins': None, 'moves': None})
        self.assertEqual(json.loads(self.service.get_channel(made['id'])['active_version']['techniques'])[-1]['seconds'], 4.)

        self.assertIsNone(self.call('POST', 'style/profile-remove', {'channel': CHANNEL})['profile'])
        self.assertNotIn(made['id'], [item['id'] for item in self.service.list_channels()])
        self.assertEqual(profile.montage(self.service, project)['moves'], ['наезд'])            # ready projects keep their version
        self.assertNotEqual(self.call('POST', 'style/profile', {'channel': CHANNEL, 'name': 'Второй'})['profile']['id'], made['id'])

    def test_what_our_montage_has_is_counted_by_its_real_names(self):
        graphics = [{'kind': 'arrow'}, {'kind': 'route'}, {'kind': 'collage', 'images': [1, 2]}, {'kind': 'number'}]
        clips = [{'media_type': 'image', 'camera_motion': {'preset': 'gentle_pan_left'}}, {'media_type': 'image'}, {'media_type': 'video', 'scene_id': 's'},
                 {'media_type': 'video', 'scene_id': 'k'}, {'media_type': 'video', 'excluded': True}]
        scenes = {'s': {}, 'k': {'animation': {'source': 'ken_burns', 'ken_burns_preset': 'slow_zoom_out'}}}
        self.assertEqual(pilot._montage({'infographics': graphics, 'clips': clips, 'accents': [{'kind': 'shake'}, {'kind': 'flash'}],
                                         'transitions': [{'kind': 'whip'}, {'kind': 'cut'}]}, scenes),
                         {'over:стрелка или обводка': 1, 'base:карта': 1, 'base:коллаж': 1, 'base:сравнение рядом': 1, 'over:число': 1,
                          'move:сдвиг кадра': 1, 'move:нет': 1, 'move:движется сам кадр': 1, 'move:отъезд': 1, 'move:тряска': 1,
                          'join:сдвиг': 1, 'join:резкая': 2})
        self.assertEqual(ability('over', 'стрелка или обводка')['status'], 'умеет')

    def test_the_look_of_the_profile_reaches_the_prompt(self):
        self.run_study()
        study_now = self.service.db.one('SELECT study_json FROM style_studies')['study_json']
        refused = json.loads(study_now)
        refused['techniques'].append({**refused['techniques'][0], 'name': 'ведущий', 'take': False})
        with self.service.db.transaction() as conn:
            conn.execute('UPDATE style_studies SET study_json=?', (json.dumps(refused),))
        made = self.call('POST', 'style/profile', {'channel': CHANNEL, 'name': 'Мой'})['profile']
        project = self.service.create_project({'title': 'Т', 'story': 'Город стоял у моря.', 'channel_profile_id': made['id']})
        self.service.import_analysis(project['id'], {'characters': [], 'locations': [], 'props': [], 'scenes': [{
            'position': 1, 'beat': 'A town by the sea', 'source_quote': 'Город стоял у моря.', 'characters': [], 'locations': [], 'props': [],
            'camera_plan': 'wide shot', 'visible_people': 0, 'presence_mode': 'environment', 'technique': 'карта'}]}, 1)
        prompt = self.service._project_prompts(project['id'], include_all_scenes=True)['scenes'][0]['flow_prompt']
        self.assertIn('flat 2D illustration', prompt)
        self.assertIn('presenter talking to the camera', prompt)
        self.assertIn('illustrated map', prompt)

    def test_pilot_and_comparison(self):
        self.run_study()
        made = self.call('POST', 'style/profile', {'channel': CHANNEL, 'name': 'Мой'})['profile']
        ask = 'imagegen.material_search.ai_stock.ask_json'
        with patch('imagegen.material_search.ai_stock.api_key', return_value='x'):
            with patch(ask, return_value=(SimpleNamespace(topics=[SimpleNamespace(title='Город во льдах', idea='О городе')] * 4), {})) as asked:
                found = self.call('POST', 'style/topics', {'channel': CHANNEL, 'language': 'ru'})['topics']
                self.assertEqual(asked.call_args[0][2]['theirs'], ['Х', 'Х'])
            self.assertEqual(len(found), 3)
            with patch(ask, return_value=(SimpleNamespace(script='слово ' * 150), {})):
                text = self.call('POST', 'style/script', {'channel': CHANNEL, 'language': 'ru', **found[0]})
            self.assertEqual((text['frames'], text['profile_id']), (15, made['id']))
            with patch(ask, return_value=(SimpleNamespace(script='мало слов'), {})), self.assertRaises(DomainError):
                self.call('POST', 'style/script', {'channel': CHANNEL, 'language': 'ru', **found[0]})
        self.assertEqual(self.call('GET', f'style/{CHANNEL}/compare'), {'projects': []})
        self.service.create_project({'title': 'Проба', 'story': 'Город.', 'channel_profile_id': made['id']})
        self.assertEqual(self.call('GET', f'style/{CHANNEL}/compare')['projects'][0]['title'], 'Проба')

    def test_only_links_to_videos_are_taken(self):
        for videos in ([], ['https://example.com/watch?v=aaaaaaaaaaa'], ['https://www.youtube.com/@name'], [5], VIDEOS + VIDEOS):
            with self.assertRaises(DomainError):
                self.call('POST', 'style', {'channel': CHANNEL, 'videos': videos})
        for path in ('style/UCx', f'style/{CHANNEL}/../3', f'style/{CHANNEL}/{VIDEOS[0]}/..'):
            with self.assertRaises(DomainError):
                self.call('GET', path)


if __name__ == '__main__':
    unittest.main()
