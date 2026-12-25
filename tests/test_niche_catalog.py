"""The catalogue of channels: filling, descriptions, the star. No network and no keys."""
import io
import json
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from PIL import Image

from imagegen.db import dump, now, uid
from imagegen.domain import DomainError
from imagegen.niche_finder import formats
from imagegen.niche_finder.catalog import Catalog
from imagegen.niche_finder.jobs import NicheJobs
from imagegen.niche_routes import dispatch_niches
from imagegen.server import Application

KEYS = 'imagegen.niche_finder.catalog.Catalog._keys'


def jpeg(size=(480, 360), color='#aa5500'):
    with io.BytesIO() as stream:
        Image.new('RGB', size, color).save(stream, format='JPEG')
        return stream.getvalue()


def channel(letter, **more):
    return {'Канал': 'Канал ' + letter, 'Тип': 'взлетел', 'Почему взлетел': 'хиты', 'Подписчики': 900, 'Возраст, дн.': 40,
            'Просмотров всего': 500_000, 'Роликов-хитов': 5, 'Ниши': 'рим', '_Запросы': ['рим'], 'Хитов по теме': 2,
            'Ссылка на канал': 'https://www.youtube.com/channel/UC' + letter * 22,
            '_Хиты': [{'Название': 'Как жил Рим', 'Просмотры': 90_000,
                       'Ссылка на видео': 'https://www.youtube.com/watch?v=' + letter * 11}], **more}


class CatalogTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        app = Application(temporary.name)
        self.service, self.jobs = app.service, app.niche_jobs
        self.catalog = self.jobs.catalog

    def remember(self, *rows, language='ru', stamp=None):
        with self.service.db.transaction() as conn:
            self.catalog.remember(conn, list(rows), language, stamp or now())

    def shown(self):
        return {row['_id'][2]: row for row in self.catalog.list()['channels']}

    def test_search_fills_the_catalogue_and_a_repeat_keeps_the_descriptions(self):
        self.remember(channel('a', Формат='сравнения', Тема='история', **{'О канале': 'О Риме'}), channel('b'),
                      channel('c', Тип=''), {'Канал': 'Без адреса', 'Тип': 'взлетел'})
        self.assertEqual(set(self.shown()), {'a', 'b'})      # an ordinary newcomer and a row without a channel are left out
        self.remember(channel('a', Подписчики=2000, _Запросы=['греция'], **{'Роликов-хитов': 1}))
        row = self.shown()['a']
        self.assertEqual((row['Подписчики'], row['_Формат'], row['_Тема'], row['_О канале']),
                         (2000, 'сравнения', 'история', 'О Риме'))
        self.assertEqual(row['_Запросы'], ['греция', 'рим'])
        self.assertFalse(row['_Стабильно'])
        self.assertNotIn('Ниши', row)
        self.assertNotIn('Хитов по теме', row)

    def test_age_grows_after_the_search(self):
        self.remember(channel('a'), channel('b', **{'Возраст, дн.': None}),
                      stamp=(datetime.now(timezone.utc) - timedelta(days=30)).isoformat())
        rows = self.shown()
        self.assertIn(rows['a']['Возраст, дн.'], (69, 70, 71))
        self.assertIsNone(rows['b']['Возраст, дн.'])

    def test_earlier_searches_get_into_the_catalogue_once(self):
        job, stamp = uid(), now()
        with self.service.db.transaction() as conn:
            conn.execute("""INSERT INTO niche_jobs(id,state,keywords,options,created_at,updated_at)
                            VALUES(?,'done','["rome"]','{"language":"en"}',?,?)""", (job, stamp, stamp))
            conn.execute('INSERT INTO niche_results(job_id,sheets_json) VALUES(?,?)',
                         (job, dump({'Свежие растущие': [channel('a'), {'Канал': 'Старая запись'}]})))
        first = Catalog(self.service, None)
        self.assertEqual([row['_Язык'] for row in first.list()['channels']], ['en'])
        with self.service.db.transaction() as conn:
            conn.execute('DELETE FROM niche_channels')
        self.assertEqual(first.list()['channels'], [])

    def test_finished_search_adds_its_channels(self):
        self.jobs.runner = lambda *args: [('Ниши', []), ('Свежие растущие', [channel('a')]), ('Все каналы', [])]
        job = self.jobs.start({'keywords': ['рим']})['job_id']
        for _ in range(500):
            if self.jobs.status(job, results=False)['state'] in ('done', 'error'):
                break
            __import__('time').sleep(.01)
        self.assertEqual(self.jobs.status(job, results=False)['state'], 'done')
        self.assertEqual([row['Канал'] for row in dispatch_niches(self.jobs, 'GET', '/api/niches/channels', None)['channels']],
                         ['Канал a'])

    def test_star_takes_the_numbers_of_the_catalogue_without_youtube(self):
        self.remember(channel('a'))
        with patch('imagegen.niche_finder.watch.load_channels', side_effect=AssertionError('no network')):
            picked = self.jobs.watch.add({'channel': 'UC' + 'a' * 22})['channels']
        self.assertEqual([(row['Канал'], row['Подписчики']) for row in picked], [('Канал a', 900)])
        self.assertEqual(self.jobs.watch.remove({'id': 'UC' + 'a' * 22})['channels'], [])
        self.assertEqual(set(self.shown()), {'a'})

    def test_describe_needs_a_key(self):
        self.remember(channel('a'))
        with patch(KEYS, return_value=('', '')):
            self.assertEqual(self.catalog.list()['waiting'], 0)
            with self.assertRaisesRegex(DomainError, 'нужен ключ DeepSeek'):
                self.catalog.describe()

    def describe(self, label=None, look=None, covers=None, search=None):
        self.catalog.preview = covers or (lambda video: jpeg())
        with patch(KEYS, return_value=('deep-secret', 'google-secret')), \
             patch('imagegen.material_search.ai_stock.make_sdk'), \
             patch('imagegen.niche_finder.catalog.label_channels', side_effect=label or (lambda sdk, items: (
                 {n: {'format': 'сравнения', 'theme': 'история', 'about': 'О Риме'} for n in range(len(items))}, .001))), \
             patch('imagegen.niche_finder.catalog.look_at_covers', side_effect=look or (lambda key, model, pictures: {
                 n: {'presenter': n == 0, 'ai': True} for n, data in enumerate(pictures) if data})):
            return self.catalog.describe(search)

    def test_describe_fills_everything_and_does_not_ask_twice(self):
        self.remember(channel('a'), channel('b'))

        def covers(video):
            if video[0] == 'b':
                raise DomainError('Превью недоступно.', 502)
            return jpeg()
        done = self.describe(covers=covers)
        self.assertEqual((done['waiting'], done['message']), (0, 'Описания дополнены.'))
        rows = self.shown()
        self.assertEqual(rows['a']['_Формат'], 'сравнения')
        self.assertTrue(rows['a']['_Обложки']['ai'])
        self.assertIsNone(rows['b']['_Обложки'])             # its cover is gone: nothing is claimed about it
        again = self.describe(label=AssertionError('paid twice'), look=AssertionError('paid twice'))
        self.assertEqual(again['message'], 'Все каналы уже описаны.')

    def test_channels_of_one_search_are_described_first(self):
        with self.service.db.transaction() as conn:
            self.catalog.remember(conn, [channel('a')], 'ru', now(), 'first')
            self.catalog.remember(conn, [channel('b')], 'ru', now(), 'second')
        done = self.describe(search='first')
        self.assertEqual((done['waiting'], done['message']), (1, 'Описания дополнены.'))
        rows = self.shown()
        self.assertEqual((rows['a']['_Формат'], rows['b']['_Формат']), ('сравнения', ''))
        with self.assertRaises(DomainError):
            self.describe(search=['first'])

    def test_a_connection_lost_in_the_middle_is_repeated_and_then_the_open_pages_are_used(self):
        from imagegen.niche_finder import youtube
        lost, good = MagicMock(), MagicMock()
        lost.__enter__.return_value.read.side_effect = TimeoutError('read')
        good.__enter__.return_value.read.return_value = b'{"items": []}'
        with patch.object(youtube.time, 'sleep'), patch.object(youtube.urllib.request, 'urlopen', side_effect=[lost, good]):
            self.assertEqual(youtube.YouTubeAPI('k').get('videos'), {'items': []})
        with patch.object(youtube.time, 'sleep'), patch.object(youtube.urllib.request, 'urlopen', side_effect=[lost] * 3), \
                self.assertRaises(RuntimeError):            # the searches catch it and go on without the API
            youtube.YouTubeAPI('k').get('videos')

    def test_one_service_may_fail_and_the_key_is_never_shown(self):
        self.remember(channel('a'))
        failure = HTTPError('https://google/?key=google-secret', 429, 'google-secret', {}, None)
        done = self.describe(look=failure)
        self.assertIn('кончился лимит запросов', done['message'])
        self.assertEqual((self.shown()['a']['_Формат'], self.shown()['a']['_Обложки']), ('сравнения', None))
        self.assertNotIn('secret', json.dumps(done, ensure_ascii=False))
        self.remember(channel('b'))
        with self.assertRaises(DomainError) as refused:
            self.describe(label=ValueError('deep-secret'), look=failure)
        self.assertNotIn('secret', str(refused.exception))


class FormatsTest(unittest.TestCase):
    def test_unknown_labels_become_other(self):
        answer = formats._Labels.model_validate({'channels': {
            '0': {'format': ' Сравнения ', 'theme': 'Космос', 'about': 'О  звёздах'}, '1': {'format': 'лучший', 'theme': ''},
            '7': {'format': 'сравнения'}}})
        with patch('imagegen.material_search.ai_stock.ask_json', return_value=(answer, {'cost_usd': .001})):
            labels, cost = formats.label_channels(None, [{'name': 'а', 'videos': []}, {'name': 'б', 'videos': []}])
        self.assertEqual(labels, {0: {'format': 'сравнения', 'theme': 'космос', 'about': 'О звёздах'},
                                  1: {'format': 'другое', 'theme': 'другое', 'about': ''}})
        self.assertEqual(cost, .001)

    def test_sheet_of_covers(self):
        sheet = formats.cover_sheet([jpeg(), None, b'broken'] + [jpeg(color='#0055aa')] * 5)
        with Image.open(io.BytesIO(sheet)) as image:
            self.assertEqual(image.size, (6 * 320, 2 * 180))
            self.assertGreater(image.getpixel((200, 100))[0], 140)     # the first cover is in its place
            self.assertLess(max(image.getpixel((520, 100))), 60)       # the missing one stays empty
        self.assertIsNone(formats.cover_sheet([None, b'broken']))

    def test_google_gets_one_picture_and_the_key_in_the_header(self):
        seen = {}

        def answer(request, timeout):
            seen.update(url=request.full_url, key=request.get_header('X-goog-api-key'), body=json.loads(request.data))
            text = json.dumps({'presenter': [0], 'ai': [2, 99]})
            return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'text': text}]}}]}).encode())
        with patch('imagegen.niche_finder.formats.urlopen', side_effect=answer):
            found = formats.look_at_covers('secret', 'gemini-test', [jpeg(), None, jpeg()])
        self.assertEqual(found, {0: {'presenter': True, 'ai': False}, 2: {'presenter': False, 'ai': True}})
        self.assertEqual(seen['key'], 'secret')
        self.assertNotIn('secret', seen['url'])
        self.assertEqual(len(seen['body']['contents'][0]['parts']), 2)

    def test_the_search_describes_only_new_channels(self):
        from imagegen.niche_finder.niche_finder import analyze
        from imagegen.niche_finder.youtube import Video
        from imagegen.niche_finder.jobs import NUMBERS
        today = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

        def enrich(channel):
            channel.subs, channel.first_upload = 20_000, (datetime.now(timezone.utc) - timedelta(days=40)).date().isoformat()
            channel.uploads = [{'id': f'{channel.id[2]}{n:010d}', 'title': f'Быт древнего Рима {n}', 'views': 50_000,
                                'duration': 900, 'published': today} for n in range(4)]
            return channel
        asked = []

        def labels(items):
            asked.append([item['name'] for item in items])
            return {0: {'format': 'сравнения', 'theme': 'история', 'about': 'О Риме'}}, .001
        scout = SimpleNamespace(described={'UC' + 'a' * 22}, labels=labels, sellers=lambda items: ([], 0), groups=lambda *a: ([], 0))
        videos = [Video(letter * 11, 'Быт древнего Рима', 50_000, 900, 'UC' + letter * 22, 'Канал ' + letter, 'рим') for letter in 'ab']
        options = {name: value[0] for name, value in NUMBERS.items()} | {
            'expand': 0, 'period': 'month', 'allow_ukrainian': False, 'no_api': True, 'language': 'ru'}
        log = []
        with patch('imagegen.niche_finder.niche_finder.search', return_value=videos), \
             patch('imagegen.niche_finder.niche_finder.restore_titles', return_value={}), \
             patch('imagegen.niche_finder.niche_finder.web_enrich', side_effect=enrich):
            sheets = dict(analyze(['рим'], options, '', lambda value, text, **steps: log.append(text), lambda: None, scout=scout))
        self.assertEqual(asked, [['Канал b']])
        self.assertEqual({row['Канал']: row['Формат'] for row in sheets['Свежие растущие']}, {'Канал a': '', 'Канал b': 'сравнения'})
        self.assertIn('Проверка темы через DeepSeek: $0.0010', log)



class ExploreTest(unittest.TestCase):
    CHOICE = {'formats': ['сравнения'], 'themes': [''], 'languages': ['ru', 'en'], 'max_age': 180}
    LINES = {'ru': ['что больше', 'сравнение размеров'], 'en': ['size comparison', 'which is bigger']}

    def setUp(self):
        temporary = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        app = Application(temporary.name)
        self.service, self.jobs = app.service, app.niche_jobs
        self.asked, self.loaded = [], []
        for target, stub in (('search', self.search), ('restore_titles', lambda titles, language: {}),
                             ('web_enrich', self.enrich), ('make_scout', lambda *a: None)):
            patcher = patch('imagegen.niche_finder.explore.' + target, side_effect=stub)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.seed()

    def seed(self, theme=''):
        with self.service.db.transaction() as conn:
            for code, lines in self.LINES.items():
                conn.execute('INSERT INTO niche_seeds VALUES(?,?,?,?,?)', ('сравнения', theme, code, dump(lines), now()))

    def search(self, query, period, count, popular=True):
        from imagegen.niche_finder.youtube import Video
        self.asked.append((query, period, popular))
        russian = query in self.LINES['ru']
        title = 'Что больше: сравнение городов' if russian else 'The biggest cities of the ancient world compared'
        make = lambda letter, views, title=title: Video(letter * 11, title, views, 900, 'UC' + letter * 22, 'Канал ' + letter, query)
        young, old = ('a', 'b') if russian else ('c', 'd')
        return [make(young, 50_000), make(old, 90_000), make('e', 300),
                make('f', 70_000, 'The biggest cities of the ancient world' if russian else 'Что больше: сравнение городов')]

    def enrich(self, channel, max_age=None):
        self.loaded.append((channel.id[2], max_age))
        age = 900 if channel.id[2] in 'bd' else 40
        channel.subs, channel.joined = 700, (datetime.now(timezone.utc) - timedelta(days=age)).date().isoformat()
        title = 'Что больше: сравнение городов' if channel.language == 'ru' else 'The biggest cities of the ancient world'
        channel.uploads = [{'id': f'{channel.id[2]}{n:010d}', 'title': title, 'views': 50_000, 'duration': 900, 'published': None}
                           for n in range(4)]
        channel.data_source = 'web'
        return channel

    def finish(self, job):
        for _ in range(500):
            state = self.jobs.status(job)
            if state['state'] in ('done', 'error', 'cancelled'):
                return state
            __import__('time').sleep(.01)
        self.fail('the search has not finished')

    def test_channels_of_every_language_get_into_the_catalogue(self):
        job = dispatch_niches(self.jobs, 'POST', '/api/niches/explore', dict(self.CHOICE))['job_id']
        state = self.finish(job)
        self.assertEqual((state['state'], state['keywords']), ('done', ['Сравнения']))
        rows = {row['_id'][2]: row for row in self.jobs.catalog.list()['channels']}
        self.assertEqual({key: row['_Язык'] for key, row in rows.items()}, {'a': 'ru', 'c': 'en'})   # b, d are old, f is foreign
        self.assertEqual(rows['a']['_Запросы'], self.LINES['ru'])
        self.assertEqual(rows['a']['_Поиски'], [job])
        self.assertEqual({letter for letter, _ in self.loaded}, set('abcd'))                         # e has no views
        self.assertEqual({age for _, age in self.loaded}, {180})
        self.assertIn(('что больше', 'year', False), self.asked)        # the month gave too few channels
        self.assertEqual(self.jobs.history()[0]['summary']['fresh'], 2)
        again = self.finish(self.jobs.repeat(job)['job_id'])
        self.assertEqual(again['state'], 'done')
        self.assertEqual(len(self.jobs.catalog.list()['channels']), 2)

    def test_stopping_keeps_the_finished_languages(self):
        original = self.jobs.catalog.remember

        def stop(conn, rows, code, *rest):
            original(conn, rows, code, *rest)
            for event in self.jobs.active.values():
                event.set()
        with patch.object(self.jobs.catalog, 'remember', side_effect=stop):
            state = self.finish(self.jobs.explore(dict(self.CHOICE))['job_id'])
        self.assertEqual(state['state'], 'cancelled')
        self.assertEqual([row['_Язык'] for row in self.jobs.catalog.list()['channels']], ['ru'])

    def test_choice_is_checked_before_the_start(self):
        for wrong, message in (({'formats': []}, 'формат'), ({'themes': ['бред']}, 'тему'), ({'languages': ['xx']}, 'язык'),
                               ({'max_age': 7}, 'возраст'), ({'formats': ['сравнения', 'объяснение'], 'themes': ['история', 'космос']}, 'до 6')):
            with self.assertRaisesRegex(DomainError, message):
                self.jobs.explore({**self.CHOICE, 'languages': ['ru', 'en'], **wrong})
        with patch('imagegen.material_search.ai_stock.api_key', return_value=''):
            with self.assertRaisesRegex(DomainError, 'пишет DeepSeek'):
                self.jobs.explore({**self.CHOICE, 'themes': ['космос']})
        self.assertFalse(self.jobs.active)

    def test_queries_are_written_once_and_replaced_on_request(self):
        calls = []

        def write(sdk, combos):
            calls.append(combos)
            return {combo: self.LINES[combo[2]] for combo in combos}, .001
        choice = {**self.CHOICE, 'themes': ['космос']}
        with patch('imagegen.material_search.ai_stock.api_key', return_value='secret'), \
             patch('imagegen.material_search.ai_stock.make_sdk'), \
             patch('imagegen.niche_finder.explore.write_seeds', side_effect=write):
            for extra in ({}, {}, {'fresh': True}):
                state = self.finish(self.jobs.explore({**choice, **extra})['job_id'])
                self.assertEqual(state['state'], 'done')
        self.assertEqual(calls, [[('сравнения', 'космос', 'ru'), ('сравнения', 'космос', 'en')]] * 2)
        self.assertNotIn('fresh', state['options'])
        self.assertTrue(any(entry['message'].startswith('ИИ за этот подбор: $0.0010') for entry in state['activity']['log']))

    def test_failed_writer_is_explained_without_the_key(self):
        with patch('imagegen.material_search.ai_stock.api_key', return_value='secret'), \
             patch('imagegen.material_search.ai_stock.make_sdk'), \
             patch('imagegen.niche_finder.explore.write_seeds', side_effect=ValueError('secret')):
            state = self.finish(self.jobs.explore({**self.CHOICE, 'themes': ['космос']})['job_id'])
        self.assertEqual(state['state'], 'error')
        self.assertIn('Придумать запросы не удалось', state['message'])
        self.assertNotIn('secret', json.dumps(state))

    def test_answer_of_the_writer_is_checked(self):
        from imagegen.niche_finder import explore
        combos = [('сравнения', '', 'ru'), ('сравнения', '', 'en'), ('сравнения', 'космос', 'en')]
        answer = explore._Seeds.model_validate({'queries': {
            '0': ['«что  больше»', 'size comparison', 'что больше', 'сравнение планет'], '1': ['size comparison', 'размеры'],
            '2': ['planets by size', 'stars by size', 'a', 'b', 'c'], '9': ['x', 'y']}})
        with patch('imagegen.material_search.ai_stock.ask_json', return_value=(answer, {'cost_usd': .002})) as ask:
            ready, cost = explore.write_seeds(None, combos)
        self.assertEqual(ready, {combos[0]: ['что больше', 'сравнение планет'],
                                 combos[2]: ['planets by size', 'stars by size', 'a', 'b']})
        self.assertEqual(cost, .002)
        self.assertEqual(ask.call_args.args[2]['tasks'][0], {'format': 'сравнения', 'theme': 'любая', 'language': 'русский'})

    def test_old_channel_costs_one_page(self):
        from imagegen.niche_finder import youtube

        def about(channel):
            channel.joined = '2015-01-01'
        with patch.object(youtube, 'web_about', side_effect=about), patch.object(youtube, 'pause'), \
             patch.object(youtube, 'web_uploads') as uploads:
            self.assertEqual(youtube.web_enrich(youtube.Channel(id='x'), 180).error, '')
            uploads.assert_not_called()
            youtube.web_enrich(youtube.Channel(id='x'))
            uploads.assert_called_once()


if __name__ == '__main__':
    unittest.main()
