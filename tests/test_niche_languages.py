import re
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from imagegen.domain import DomainError
from imagegen.material_search import ai_stock
from imagegen.niche_finder import niche_finder, queries, translation, youtube
from imagegen.niche_finder.jobs import NicheJobs
from imagegen.niche_finder.languages import LANGUAGES, RUSSIAN, detect
from imagegen.niche_finder.microniches import GROUPS_SYSTEM, Scout
from imagegen.niche_finder.niche_finder import analyze, is_foreign
from imagegen.niche_finder.verdict import season
from imagegen.niche_finder.youtube import Channel, Video, restore_titles
from imagegen.server import Application

OPTIONS = dict(period='month', per_query=5, expand=0, min_duration=10, max_age=120, young_days=365, min_subs=10_000,
               hit_max_age=180, workers=2, history_pages=1, allow_ukrainian=False, no_api=True)
TITLES = {
    'ru': ('Как жили в древнем Риме', 'ТАЙНА Титаника'),
    'en': ('Why the Romans Left Britain', 'What Happened to the Lost Colony?'),
    'de': ('Warum die Römer Britannien verließen', 'WAS GESCHAH MIT DEM SCHIFF?'),
    'es': ('Por qué los romanos abandonaron Britania', '¿Qué pasó con la colonia perdida?'),
    'pl': ('Dlaczego Rzymianie opuścili Brytanię', 'Co się stało ze statkiem?'),
    'pt': ('Por que os romanos deixaram a Bretanha', 'O que aconteceu com o navio?'),
    'fr': ('Pourquoi les Romains ont quitté la Bretagne', 'Que s’est-il passé dans cette ville ?'),
    'tr': ('Romalılar Britanya’yı Neden Terk Etti?', 'Gemiye ne oldu?'),
    'it': ('Perché i Romani lasciarono la Britannia', 'Che cosa è successo alla nave?'),
}


def upload(title, n=0, **more):
    return {'id': f'v{n}'.ljust(11, '0'), 'title': title, 'views': 80_000, 'duration': 900, 'published': None, **more}


class DetectTest(unittest.TestCase):
    def test_every_language_knows_its_own_titles_only(self):
        self.assertEqual(set(TITLES), set(LANGUAGES))
        for code, titles in TITLES.items():
            for title in titles:
                self.assertEqual(detect(title), code, title)
                self.assertEqual([c for c, language in LANGUAGES.items() if language.owns(title)], [code], title)

    def test_a_title_without_signs_is_not_guessed(self):
        for title in ('', 'SKOPJE 3D', 'Titanic | Olympic', '2026'):
            self.assertIsNone(detect(title), title)
        self.assertEqual(detect('ローマ帝国の歴史'), 'other')

    def test_a_neighbour_language_is_not_taken_for_ours(self):
        for title in ('Vad hände med skeppet som försvann', 'Mi történt a hajóval, amely eltűnt?',
                      'Ce s-a întâmplat cu nava care a dispărut', 'Wat gebeurde er met het verdwenen schip',
                      'रोमन साम्राज्य का इतिहास'):
            self.assertNotIn(detect(title), LANGUAGES, title)
            self.assertFalse(any(language.owns(title) for language in LANGUAGES.values()), title)

    def test_a_short_or_common_topic_does_not_accept_everything(self):
        for code, query, right, wrong in (
                ('ru', 'НЛО', 'НЛО над СССР', 'Как жили в деревне'), ('ru', 'ЦРУ', 'Тайны ЦРУ', 'Тайны океана'),
                ('ru', 'Рим', 'Рим: последние дни', 'Как построить дом'), ('ru', '1917', 'Россия, 1917 год', 'Космос'),
                ('en', 'lost cities', 'The Lost Cities of Africa', 'How to Cook Rice'),
                ('en', 'UFO', 'UFO over Texas', 'Why Rome Fell'),
                ('de', 'geheimnis', 'Das Geheimnis der Pyramiden', 'Warum das Schiff sank')):
            language = LANGUAGES[code]
            for rule in (language.about, language.shares):
                self.assertTrue(rule(query, right), (query, right))
                self.assertFalse(rule(query, wrong), (query, wrong))

    def test_russian_rule_is_the_old_one(self):
        self.assertTrue(RUSSIAN.owns('Titanic: правда'))
        self.assertFalse(RUSSIAN.owns('Історія Києва'))
        self.assertTrue(RUSSIAN.owns('Історія Києва', allow_ukrainian=True))
        self.assertEqual(RUSSIAN.stems('Как жили учёные в СССР'), {'жили', 'учёны', 'ссср'})
        self.assertEqual(LANGUAGES['de'].stems('Warum die größten Schiffe'), {'größt', 'schif'})

    def test_every_language_is_complete(self):
        for code, language in LANGUAGES.items():
            self.assertGreaterEqual(len(language.seeds), 10, code)
            self.assertTrue(all('{s}' in template for template in language.suggest), code)
            self.assertEqual(bool(re.search('[а-я]', ' '.join(language.seeds + language.suggest))), code == 'ru')

    def test_the_screen_offers_the_same_languages(self):
        text = (Path(__file__).parents[1] / 'imagegen/static/niche-finder.mjs').read_text(encoding='utf-8')
        block = text.split('const languages={')[1].split('};')[0]
        shown = {code: (name, where) for code, name, where in re.findall(r"(\w\w):\['([^']+)','([^']+)'\]", block)}
        self.assertEqual(shown, {code: (language.name, language.where) for code, language in LANGUAGES.items()})


class ForeignSearchTest(unittest.TestCase):
    def search(self, code, found, titles=None, uploads=(), **options):
        """found: [(channel, title)]; titles: {video id: original}; returns shown titles and the asked ids."""
        asked = []

        def original(video):
            asked.append(video)
            return (titles or {}).get(video)

        def enrich(item):
            item.joined, item.data_source, item.subs = '2026-12-01', 'web', 100
            item.uploads = [dict(u) for u in uploads]
            return item
        videos = [Video(f'v{n}'.ljust(11, '0'), title, 9_000, 900, channel, channel, 'Schiffe')
                  for n, (channel, title) in enumerate(found)]
        with patch.object(niche_finder, 'search', return_value=videos), \
             patch.object(niche_finder, 'web_enrich', side_effect=enrich), \
             patch.object(youtube, 'original_title', side_effect=original):
            sheets = dict(analyze(['Schiffe'], {**OPTIONS, 'language': code, **options}, '', lambda *a, **k: None,
                                  lambda: None, judge=lambda niche, names: ([True] * len(names), 0)))
        return {row['Название'] for row in sheets['Видео']}, asked

    def test_translation_is_undone_and_other_languages_are_left_out(self):
        shown, asked = self.search('de', [('a', 'Why the ship sank'), ('b', 'Why the ship was lost'),
                                          ('c', 'Warum das Schiff sank'), ('d', 'Почему утонул корабль')],
                                   {'v0000000000': 'Warum das Schiff unterging', 'v1000000000': None})
        self.assertEqual(shown, {'Warum das Schiff unterging', 'Warum das Schiff sank'})
        self.assertEqual(sorted(asked), ['v0000000000', 'v1000000000'])

    def test_english_search_drops_translated_foreign_videos(self):
        shown, _ = self.search('en', [('a', 'Why the ship sank'), ('b', 'Why the ship was lost')],
                               {'v0000000000': 'Why the ship sank', 'v1000000000': 'Por qué se hundió el barco'})
        self.assertEqual(shown, {'Why the ship sank'})

    def test_a_short_title_needs_support(self):
        shown, _ = self.search('de', [('a', 'Titanic | Olympic'), ('b', 'Bismarck 1941'), ('b', 'Was geschah mit dem Wrack'),
                                      ('c', 'Schiffe 3D')])
        self.assertEqual(shown, {'Bismarck 1941', 'Was geschah mit dem Wrack', 'Schiffe 3D'})

    def test_words_of_the_query_do_not_let_a_neighbour_language_in(self):
        spanish = LANGUAGES['es']
        self.assertTrue(spanish.possible('Imperio Romano 3D'))
        for title in ('Impero Romano: è la fine', 'IMPÉRIO ROMANO, IMPERADOR: quase nenhum', 'Римская империя', '帝国'):
            self.assertFalse(spanish.possible(title), title)

    def test_foreign_channel_is_told_by_its_hits(self):
        german = LANGUAGES['de']
        channel = lambda *items: Channel(id='c', uploads=[upload(t, n, **more) for n, (t, more) in enumerate(items)])
        self.assertTrue(is_foreign(channel(('Why the ship sank', {}), ('What they found', {}), ('Das Schiff', {})), german))
        self.assertFalse(is_foreign(channel(('Titanic 3D', {}), ('Warum das Schiff sank', {})), german))
        self.assertFalse(is_foreign(channel(('Titanic 3D', {})), german))
        # The language named by the author is stronger than the title.
        self.assertFalse(is_foreign(channel(('Why the ship sank', {'language': 'de-DE'})), german))
        self.assertTrue(is_foreign(channel(('How Rich People Save', {'language': 'pl'})), LANGUAGES['en']))
        self.assertTrue(is_foreign(channel(*[('Why Rome Fell', {'language': 'hi'})] * 3), LANGUAGES['en']))
        self.assertFalse(is_foreign(channel(('Why the ship sank', {'language': 'zxx'})), LANGUAGES['en']))

    def test_watched_channel_gets_the_authors_titles_in_any_language(self):
        with patch.object(youtube, 'original_title', side_effect={'a': 'Warum das Schiff sank', 'b': 'Почему'}.get):
            self.assertEqual(restore_titles({'a': 'Why the ship sank', 'b': 'Why'}),
                             {'a': 'Warum das Schiff sank', 'b': 'Почему'})
            self.assertEqual(restore_titles({'a': 'Why the ship sank', 'b': 'Why'}, RUSSIAN), {'b': 'Почему'})

    def test_holidays_of_other_languages_are_seasons(self):
        self.assertEqual(season(['Weihnachten im Krieg', 'Weihnachtsmarkt', 'Das Schiff']), ('Рождество', 2))
        self.assertIsNone(season(['La natalité en France', 'Easterlin paradox', 'Natalie']))

    def test_scout_is_told_the_language(self):
        self.assertEqual(Scout(None).groups_system, GROUPS_SYSTEM)
        system = Scout(None, LANGUAGES['de']).groups_system
        self.assertNotIn('русскоязычного', system)
        self.assertIn('query и ideas пиши на немецком', system)


class QueriesTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.jobs = NicheJobs(Application(temporary.name).service, runner=lambda *a: [])

    def test_suggestions_are_asked_in_the_language(self):
        asked = []

        def one(query, language):
            asked.append((query, language.code))
            return ['schiffe bauen', 'Schiffe', 'корабли', 'why ships sink']
        with patch.object(queries, '_suggest_one', side_effect=one):
            found = queries.suggest_queries('schiffe', deep=False, language=LANGUAGES['de'])
        self.assertEqual([query for query, _ in found], ['schiffe bauen'])
        self.assertIn(('warum schiffe', 'de'), asked)

    def test_russian_queries_are_not_sent_to_a_foreign_search(self):
        with self.assertRaisesRegex(DomainError, 'Перевести запросы'):
            self.jobs.start({'keywords': ['корабли'], 'language': 'de'})
        with self.assertRaisesRegex(DomainError, 'язык'):
            self.jobs.start({'keywords': ['schiffe'], 'language': 'xx'})
        job = self.jobs.start({'keywords': [], 'language': 'de'})['job_id']
        status = self.jobs.status(job, results=False)
        self.assertEqual((status['options']['language'], status['keywords']), ('de', list(LANGUAGES['de'].seeds)))

    def test_translation_keeps_ready_queries_and_hides_errors(self):
        request = {'keywords': ['корабли', 'titanic'], 'language': 'de'}
        with patch('imagegen.niche_finder.jobs.translate_queries', return_value=['schiffe']) as ask:
            self.assertEqual(self.jobs.translate(request), {'keywords': ['schiffe', 'titanic']})
            self.assertEqual(ask.call_args.args[1:], (['корабли'], LANGUAGES['de']))
            self.assertEqual(self.jobs.translate({**request, 'language': 'ru'}), {'keywords': ['корабли', 'titanic']})
            self.assertEqual(ask.call_count, 1)
        with patch('imagegen.niche_finder.jobs.translate_queries', return_value=None), \
             self.assertRaisesRegex(DomainError, 'ключ DeepSeek'):
            self.jobs.translate(request)
        for code, words in ((401, 'не принял ключ'), (402, 'закончились деньги'), (429, 'подождать'), (503, 'перегружен'),
                            (None, 'непонятный ответ')):
            error = RuntimeError('sk-secret')
            error.status_code = code
            with patch('imagegen.niche_finder.jobs.translate_queries', side_effect=error), \
                 self.assertRaisesRegex(DomainError, words) as failed:
                self.jobs.translate(request)
            self.assertNotIn('secret', str(failed.exception))
        self.assertIn('проверьте интернет', translation.reason(TimeoutError('sk-secret')))

    def test_bad_translation_is_refused(self):
        for reply in (['schiffe'], ['schiffe', 'корабль'], ['schiffe', ' ']):
            with patch.object(ai_stock, 'api_key', return_value='k'), patch.object(ai_stock, 'make_sdk'), \
                 patch.object(ai_stock, 'ask_json', return_value=(SimpleNamespace(queries=reply), {})), \
                 self.assertRaises(ValueError):
                translation.translate_queries(None, ['корабли', 'порт'], LANGUAGES['de'])

    def test_russian_topic_is_translated_before_suggestions(self):
        with patch('imagegen.niche_finder.jobs.translate_queries', return_value=['schiffe']), \
             patch('imagegen.niche_finder.jobs.suggest_queries', return_value=[('schiffe bauen', 30)]) as suggest:
            reply = self.jobs.suggest({'seed': 'корабли', 'language': 'de'})
        self.assertEqual(reply, {'suggestions': [{'query': 'schiffe bauen', 'group': 'top'}], 'seed': 'schiffe'})
        self.assertEqual(suggest.call_args.args, ('schiffe',))

    def test_a_broken_batch_of_titles_does_not_lose_the_others(self):
        titles = [f'Schiff {n}' for n in range(translation.BATCH + 2)]

        def ask(sdk, system, data, schema, **options):
            if len(data['titles']) == translation.BATCH:
                raise RuntimeError('no answer')
            return SimpleNamespace(titles={0: ' Корабль  50 ', 1: 'Ship 51', 9: 'Лишний'}), {}
        with patch.object(ai_stock, 'api_key', return_value='k'), patch.object(ai_stock, 'make_sdk'):
            with patch.object(ai_stock, 'ask_json', side_effect=ask):
                self.assertEqual(translation.translate_titles(None, titles, LANGUAGES['de']), {'Schiff 50': 'Корабль 50'})
            with patch.object(ai_stock, 'ask_json', side_effect=RuntimeError('no answer')), self.assertRaises(RuntimeError):
                translation.translate_titles(None, titles, LANGUAGES['de'])
        with patch.object(ai_stock, 'api_key', return_value=''):
            self.assertIsNone(translation.translate_titles(None, titles, LANGUAGES['de']))

    def finished(self, language):
        rows = [{'Название': title, 'Ссылка на видео': 'https://www.youtube.com/watch?v=abcdefghijk'}
                for title in ('Das Schiff', 'Der Hafen')]
        self.jobs.runner = lambda *a: [('Выстрелившие видео', rows)]
        job = self.jobs.start({'keywords': ['schiffe'], 'language': language})['job_id']
        for _ in range(200):
            if self.jobs.status(job, results=False)['state'] == 'done':
                return job
            time.sleep(.02)
        self.fail('the search has not finished')

    def test_titles_are_translated_once_and_kept_with_the_search(self):
        job = self.finished('de')
        target = 'imagegen.niche_finder.jobs.translate_titles'
        with patch(target, return_value=None), self.assertRaisesRegex(DomainError, 'ключ DeepSeek'):
            self.jobs.translate_titles(job)
        with patch(target, return_value={'Das Schiff': 'Корабль'}):
            self.assertEqual(self.jobs.translate_titles(job), {'titles': {'Das Schiff': 'Корабль'}})
        with patch(target, return_value={'Der Hafen': 'Порт'}) as ask:
            both = {'titles': {'Das Schiff': 'Корабль', 'Der Hafen': 'Порт'}}
            self.assertEqual(self.jobs.translate_titles(job), both)
            self.assertEqual(ask.call_args.args[1], ['Der Hafen'])
            self.assertEqual(self.jobs.translate_titles(job), both)
            self.assertEqual(ask.call_count, 1)
        self.assertEqual(self.jobs.status(job)['activity']['titles'], both['titles'])
        with self.assertRaisesRegex(DomainError, 'Переводить нечего'):
            self.jobs.translate_titles(self.finished('ru'))

    def test_history_counts_breakouts_as_the_screen_does(self):
        rows = [{'Тип': 'взлетел', 'Возраст, дн.': 50}, {'Тип': 'взлетел', 'Возраст, дн.': 121},
                {'Тип': 'ожил', 'Возраст, дн.': 2000}, {'Тип': 'взлетел', 'Возраст, дн.': None}]
        self.assertEqual(NicheJobs._summary({'Свежие растущие': rows}, {'max_age': 120})['fresh'], 3)
        self.assertEqual(NicheJobs._summary({'Свежие растущие': rows}, {'max_age': 200})['fresh'], 4)


if __name__ == '__main__':
    unittest.main()
