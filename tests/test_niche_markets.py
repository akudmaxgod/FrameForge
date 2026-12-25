"""Markets of a picked channel: verdicts, self-check of the queries, resuming. No network and no keys."""
import json
import time
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from imagegen.db import now
from imagegen.domain import DomainError
from imagegen.niche_finder import markets
from imagegen.niche_finder.languages import LANGUAGES
from imagegen.niche_finder.youtube import SearchUnavailable, Video
from imagegen.niche_routes import dispatch_niches
from imagegen.server import Application

HOME = 'UC' + 'h' * 22
TITLES = {'ru': 'Почему этот город так построен', 'en': 'Why this city was built in the middle of the desert',
          'de': 'Warum wurde diese Stadt mitten in der Wüste gebaut und nicht am Fluss'}


def video(n, code='ru', views=100_000, channel=None, title=None):
    return Video(f'{code}{n:09d}', title or TITLES[code], views, 900, channel or f'UC{code}{n:020d}', f'Канал {code}{n}', 'q')


class ConcludeTest(unittest.TestCase):
    def check(self, same, near, usual, total=20, views=100_000):
        pool = [video(n, views=views) for n in range(total)]
        return markets.conclude(pool, pool[:same], pool[same:same + near], usual, [{'age': 50}, {'age': None}])[:2]

    def test_verdicts(self):
        self.assertEqual(self.check(2, 8, 80_000), ('свободно', 'много'))
        self.assertEqual(self.check(3, 7, 80_000), ('можно, но тесно', 'много'))
        self.assertEqual(self.check(1, 9, 200_000), ('свободно', 'средне'))
        self.assertEqual(self.check(1, 9, 900_000), ('мало зрителей', 'мало'))

    def test_a_niche_is_compared_with_its_own_language(self):
        def verdict(channels, home):
            pool = [video(n) for n in range(30)]
            return markets.conclude(pool, pool[:channels], pool[channels:channels + 8], 80_000, [{'age': 50}] * min(8, channels), True, home)
        self.assertEqual([verdict(n, home)[0] for n, home in ((6, 24), (9, 24), (9, 60), (3, None), (3, 5), (2, 5))],
                         ['свободно', 'можно, но тесно', 'можно, но тесно', 'можно, но тесно', 'можно, но тесно', 'свободно'])
        self.assertIn('Каналов в этой нише: 6, из них моложе полугода: 6. На языке, где ниша найдена, каналов: 24.', verdict(6, 24)[2])
        self.assertIn('(посмотрели 8 самых заметных)', verdict(9, 24)[2])

    def test_silence_is_never_called_free(self):
        for case in (self.check(0, 0, 80_000, total=0), self.check(1, 3, 80_000), self.check(2, 8, 0)):
            self.assertEqual(case[0], 'не удалось проверить')

    def test_one_lucky_video_does_not_move_the_level(self):
        self.assertEqual(markets.level([video(0, views=9_000_000), *(video(n, views=1000) for n in range(1, 9))]), 1000)
        self.assertEqual(markets.level([]), 0)

    def test_queries_must_be_in_their_language(self):
        self.assertEqual(markets.clean_queries(['«warum  Stadt»', 'почему город', 'warum Stadt'], 'de'), ['warum Stadt'])
        self.assertEqual(markets.clean_queries(['почему город', 'why city'], 'ru'), ['почему город'])


class MarketsTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        app = Application(temporary.name)
        self.service, self.jobs = app.service, app.niche_jobs
        row = {'Канал': 'Город сверху', 'Тип': 'взлетел', 'Ссылка на канал': 'https://www.youtube.com/channel/' + HOME,
               '_Хиты': [{'Название': TITLES['ru'], 'Просмотры': 90_000, 'Ссылка на видео': 'https://www.youtube.com/watch?v=aaaaaaaaaaa'}]}
        with self.service.db.transaction() as conn:
            self.jobs.catalog.remember(conn, [row], 'ru', now())
        self.asked, self.searched, self.same, self.near = [], [], 2, 10
        self.answers = {}
        for target, stub in (('imagegen.material_search.ai_stock.api_key', lambda *a: 'secret'),
                             ('imagegen.material_search.ai_stock.make_sdk', lambda *a: SimpleNamespace(with_options=lambda **k: None)),
                             ('imagegen.material_search.ai_stock.ask_json', self.ask),
                             ('imagegen.niche_finder.markets.search', self.search),
                             ('imagegen.niche_finder.markets.restore_titles', lambda titles, language: {}),
                             ('imagegen.niche_finder.markets.web_enrich', self.enrich)):
            patcher = patch(target, side_effect=stub)
            patcher.start()
            self.addCleanup(patcher.stop)

    def enrich(self, channel, max_age=None):
        self.assertEqual(max_age, 0)     # the first page only
        channel.subs, channel.joined = 500, (datetime.now(timezone.utc) - timedelta(days=40)).date().isoformat()
        return channel

    def search(self, query, period, count, popular):
        self.searched.append(query)
        code = query.split()[0] if query.split()[0] in LANGUAGES else next(c for c in LANGUAGES if query in LANGUAGES[c].seeds)
        if query in self.answers:
            if self.answers[query] is None:
                raise SearchUnavailable()
            return self.answers[query]
        found = [video(n, code) for n in range(20)]
        return [video(99, code, 500_000, HOME), *found] if code == 'ru' else found

    def ask(self, sdk, system, payload, schema, max_tokens):
        self.asked.append(payload)
        if 'languages' in payload:
            lines = {code: [f'{code} {"второй" if code == "ru" else "second"} {n}' if 'wrong' in payload else
                            f'{code} {"запрос" if code == "ru" else "query"} {n}' for n in range(4)] for code in payload['languages']}
            reply = {'idea': 'Почему города устроены именно так', 'queries': lines}
        else:
            numbers = list(map(int, payload['videos']))
            reply = {'same': numbers[:self.same], 'near': numbers[self.same:self.same + self.near]}
        return schema.model_validate(reply), {'cost_usd': .001}

    def finish(self, data):
        job = dispatch_niches(self.jobs, 'POST', '/api/niches/markets', {'channel': HOME, **data})['job_id']
        for _ in range(800):
            state = self.jobs.status(job)
            if state['state'] in ('done', 'error', 'cancelled'):
                return state
            time.sleep(.01)
        self.fail('the check has not finished')

    def shown(self):
        return dispatch_niches(self.jobs, 'GET', '/api/niches/markets/' + HOME, None)

    def test_languages_are_checked_and_kept_with_their_proofs(self):
        self.assertEqual((self.shown()['home'], self.shown()['languages']), ('ru', {}))
        state = self.finish({'languages': ['en', 'de']})
        self.assertEqual((state['state'], state['keywords'], state['options']['languages']), ('done', ['Город сверху'], ['ru', 'en', 'de']))
        shown = self.shown()
        self.assertEqual(shown['idea'], 'Почему города устроены именно так')
        self.assertEqual(set(shown['languages']), {'ru', 'en', 'de'})
        self.assertEqual(set(shown['measured']), {'ru', 'en', 'de'})
        german = shown['languages']['de']
        self.assertEqual((german['verdict'], german['demand'], german['channels']), ('свободно', 'много', 2))
        self.assertIn('моложе полугода: 2', german['why'])
        self.assertNotIn('..', german['why'])
        self.assertEqual([item['subs'] for item in german['neighbours']], [500, 500])
        self.assertTrue(german['videos'] and german['queries'])
        home = shown['languages']['ru']
        self.assertTrue(home['home_ok'])
        self.assertEqual(home['channels'], 1)             # the channel is not its own neighbour
        self.assertNotIn('home_ok', german)
        self.assertNotIn('secret', json.dumps([state, shown]))

    def test_a_found_niche_is_checked_like_a_channel(self):
        found = {'name': ' Анатомия  человека', 'language': 'ru', 'queries': ['анатомия'], 'videos': [TITLES['ru'], TITLES['ru'], '']}
        def opened(**more):
            return dispatch_niches(self.jobs, 'POST', '/api/niches/markets/niche', {**found, **more})
        shown = opened()
        self.assertEqual((shown['niche'], shown['name'], shown['home'], shown['languages']), (True, 'Анатомия человека', 'ru', {}))
        def search(query, period, count, popular):
            code = query.split()[0]
            if code not in LANGUAGES:
                return self.search(query, period, count, popular)
            return [video(n, code) for n in range(20)]
        judge = self.ask
        def ask(sdk, system, payload, *rest, **more):
            self.assertIn('ниш', system)
            self.same = 12 if 'videos' in payload and 'Канал ru' in payload['videos'][0] else 4
            return judge(sdk, system, payload, *rest, **more)
        with patch('imagegen.niche_finder.markets.search', side_effect=search), patch('imagegen.material_search.ai_stock.ask_json', side_effect=ask):
            state = self.finish({'channel': shown['channel'], 'languages': ['de', 'ru']})
        self.assertEqual((state['state'], state['keywords']), ('done', ['Анатомия человека']))
        self.assertEqual(state['activity']['summary']['free'], ['de'])
        self.assertEqual(self.asked[0]['niche'], {'name': 'Анатомия человека', 'queries': ['анатомия'], 'videos': [TITLES['ru']]})
        again = opened(name='анатомия человека')
        self.assertEqual(again['channel'], shown['channel'])
        self.assertEqual({code: (item['verdict'], item['channels']) for code, item in again['languages'].items()},
                         {'ru': ('можно, но тесно', 12), 'de': ('свободно', 4)})
        self.assertIn('каналов: 12', again['languages']['de']['why'])
        self.assertEqual(len(again['queries']['de']), 4)
        self.assertNotEqual(opened(language='de')['channel'], shown['channel'])
        for wrong in ({'name': ''}, {'name': 5}, {'language': 'xx'}, {'videos': 'нет'}, {'queries': [1]}):
            with self.assertRaises(DomainError):
                opened(**wrong)
        with self.assertRaisesRegex(DomainError, 'Ниша не найдена'):
            self.jobs.markets.show('niche-' + '0' * 16)

    def test_the_next_check_goes_on_with_the_same_idea(self):
        self.finish({'languages': ['en']})
        self.asked.clear()
        self.searched.clear()
        state = self.finish({'languages': ['de']})
        self.assertEqual(state['options']['languages'], ['de'])         # home is proven already
        self.assertEqual(self.asked[0]['idea'], 'Почему города устроены именно так')
        self.assertEqual(list(self.asked[0]['languages']), ['de'])
        self.assertEqual(set(self.shown()['languages']), {'ru', 'en', 'de'})
        self.searched.clear()
        self.finish({'languages': ['de']})
        self.assertEqual(self.searched, [f'de query {n}' for n in range(4)])     # neither new queries nor a new measure

    def test_another_idea_drops_the_old_conclusions(self):
        self.finish({'languages': ['en']})
        state = self.finish({'languages': ['de'], 'idea': 'Как строили крепости'})
        self.assertEqual(state['options']['languages'], ['ru', 'de'])
        self.assertEqual((self.shown()['idea'], set(self.shown()['languages'])), ('Как строили крепости', {'ru', 'de'}))

    def test_bad_queries_are_rewritten_once(self):
        self.same, self.near = 0, 1
        self.finish({'languages': ['ru']})
        russian = self.shown()['languages']['ru']
        self.assertTrue(russian['rewritten'])
        self.assertEqual(sum('wrong' in payload for payload in self.asked), 1)
        self.assertEqual((russian['verdict'], len(russian['queries'])), ('не удалось проверить', 8))

    def test_home_without_the_format_is_a_warning(self):
        self.same, self.near = 0, 12
        self.answers = {f'ru запрос {n}': [video(k) for k in range(20)] for n in range(4)}
        self.finish({'languages': ['ru']})
        self.assertFalse(self.shown()['languages']['ru']['home_ok'])

    def test_silent_youtube_stops_but_keeps_what_is_ready(self):
        self.answers = {f'{code} query {n}': None for code in ('en', 'de') for n in range(4)}
        state = self.finish({'languages': ['ru', 'en', 'de', 'es']})
        self.assertEqual(state['state'], 'error')
        self.assertIn('Готовые языки сохранены', state['message'])
        languages = self.shown()['languages']
        self.assertEqual((languages['ru']['verdict'], languages['en']['verdict']), ('свободно', 'не удалось проверить'))
        self.assertNotIn('es', languages)

    def test_money_limit(self):
        with patch.object(markets, 'MAX_COST_USD', .002):
            state = self.finish({'languages': ['ru', 'en']})
        self.assertIn('Кончился предел $0.002', state['message'])
        self.assertEqual(set(self.shown()['languages']), {'ru'})

    def test_choice_is_checked(self):
        for wrong, message in (({'languages': []}, 'язык'), ({'languages': ['xx']}, 'язык'), ({'idea': 'я' * 301}, 'короче'),
                               ({'channel': 'UC' + 'z' * 22}, 'не найден'), ({'channel': '../data'}, 'не найден')):
            with self.assertRaisesRegex(DomainError, message):
                self.jobs.check_markets({'channel': HOME, 'languages': ['ru'], **wrong})
        with patch('imagegen.material_search.ai_stock.api_key', return_value=''):
            with self.assertRaisesRegex(DomainError, 'ключ DeepSeek'):
                self.jobs.check_markets({'channel': HOME, 'languages': ['ru']})


if __name__ == '__main__':
    unittest.main()
