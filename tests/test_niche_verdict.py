import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from imagegen.niche_finder.languages import RUSSIAN
from imagegen.niche_finder.niche_finder import Rules, analyze, write_xlsx
from imagegen.niche_finder.youtube import Channel, Video
from imagegen.niche_finder.verdict import Topic, assess

NICHE = 'Медицина СССР'

stems = RUSSIAN.stems


def channel(name, age, views, subs=5000):
    return Channel(id=name, name=name, subs=subs, joined=(date.today() - timedelta(days=age)).isoformat(),
                   data_source='api', uploads=[{'id': f'{name}-{i}', 'title': f'Больница {i}', 'views': v,
                                                'duration': 900} for i, v in enumerate(views)])


def verdict(channels, accept=lambda title: True, sellers=frozenset()):
    topic = Topic(lambda niche, titles: ([accept(t) for t in titles], .001), RUSSIAN.about, lambda: None)
    videos = [Video(c.uploads[0]['id'], c.uploads[0]['title'], c.uploads[0]['views'], 900, c.id, c.name, NICHE)
              for c in channels]
    topic.learn(NICHE, ((u['id'], u['title']) for c in channels for u in c.uploads))
    return assess(NICHE, videos, {c.id: c for c in channels}, topic, Rules(), len(videos), sellers)


HITS, LUCK, QUIET = [90_000, 50_000, 20_000], [900_000, 300, 200], [400, 300, 200]


def field(newcomers, old=(HITS, HITS, QUIET, QUIET), old_subs=5000):
    return ([channel(f'new{i}', 60, v) for i, v in enumerate(newcomers)]
            + [channel(f'old{i}', 2000, v, old_subs) for i, v in enumerate(old)])


class VerdictTest(unittest.TestCase):
    def test_take_needs_two_newcomers_with_repeated_success(self):
        result = verdict(field([HITS, HITS, QUIET, QUIET]))
        self.assertEqual(result['Вердикт'], 'БРАТЬ')
        self.assertEqual(result['Новички с регулярным успехом'], '2 из 4')
        self.assertEqual(result['На кого смотреть'], 'new0, new1')

    def test_single_lucky_videos_are_not_enough(self):
        self.assertEqual(verdict(field([LUCK, LUCK, QUIET, QUIET]))['Вердикт'], 'смотреть')
        self.assertEqual(verdict(field([QUIET] * 5))['Вердикт'], 'нет')

    def test_success_on_another_topic_does_not_count(self):
        channels = field([HITS, HITS, QUIET, QUIET])
        for item in channels[:2]:
            for upload in item.uploads[1:]:
                upload['title'] = 'Детектив'
        self.assertEqual(verdict(channels, lambda t: t != 'Детектив')['Вердикт'], 'смотреть')

    def test_giants_and_thin_evidence(self):
        self.assertEqual(verdict(field([HITS, HITS, QUIET, QUIET], old_subs=2_000_000))['Вердикт'], 'нет')
        self.assertEqual(verdict(field([HITS, QUIET], old=(QUIET,)))['Вердикт'], 'мало данных')

    def test_temporary_topic_is_only_worth_watching(self):
        self.assertEqual(verdict(field([HITS, HITS, QUIET, QUIET], old=[QUIET] * 4))['Вердикт'], 'смотреть')

    def test_ai_failure_falls_back_to_query_words(self):
        def broken(niche, titles):
            raise RuntimeError('offline')
        topic = Topic(broken, RUSSIAN.about, lambda: None)
        topic.learn(NICHE, [('a', 'Как работала медицина в СССР'), ('b', 'Плов в СССР')])
        self.assertTrue(topic.has(NICHE, 'a'))
        self.assertTrue(topic.rejected(NICHE, 'b'))
        self.assertIn(NICHE, topic.by_words)

    def test_ai_spending_is_capped_per_search(self):
        calls = []

        def judge(niche, titles):
            calls.append(len(titles))
            return [True] * len(titles), .015
        topic = Topic(judge, RUSSIAN.about, lambda: None)
        topic.learn(NICHE, [(str(i), 'Больница') for i in range(1000)])
        topic.learn(NICHE, [(str(i), 'Больница') for i in range(1000)])
        self.assertEqual(calls, [100])
        self.assertIn(NICHE, topic.by_words)

    def test_money_is_shared_by_topics_and_left_for_micro_niches(self):
        checked = {}

        def judge(niche, titles):
            checked[niche] = checked.get(niche, 0) + len(titles)
            return [True] * len(titles), 7e-6 * len(titles)
        queries = [f'тема {n}' for n in range(22)]
        topic = Topic(judge, RUSSIAN.about, lambda: None, queries)
        for stage in ('search', 'hits'):
            for query in queries:
                topic.learn(query, [(f'{stage}{i}', f'Больница {i}') for i in range(200)], stage)
        self.assertGreaterEqual(min(checked.values()), 90)
        self.assertLess(max(checked.values()), 110)
        self.assertLess(topic.cost, .0151)
        self.assertEqual(topic.paid(lambda: ('группы', .001)), 'группы')
        few = Topic(judge, RUSSIAN.about, lambda: None, queries[:2])
        for query in queries[:2]:
            few.learn(query, [(str(i), 'Больница') for i in range(400)])
        self.assertFalse(few.guessed)

    def test_dead_ai_service_is_not_asked_forever(self):
        calls = []

        def broken(niche, titles):
            calls.append(1)
            raise RuntimeError('offline')
        topic = Topic(broken, RUSSIAN.about, lambda: None)
        topic.learn(NICHE, [(str(i), 'Больница') for i in range(900)])
        self.assertEqual(len(calls), 3)

    def test_two_lucky_channels_among_sixty_are_not_a_niche(self):
        result = verdict(field([HITS, HITS] + [QUIET] * 58))
        self.assertEqual(result['Вердикт'], 'смотреть')
        self.assertIn('только 2 из 60', result['Почему'])

    def test_success_of_the_past_is_not_current(self):
        def dated(ago):
            channels = field([HITS] * 4)
            for item in channels[:4]:
                item.joined = (date.today() - timedelta(days=360)).isoformat()
                for upload in item.uploads:
                    upload['published'] = f'{date.today() - timedelta(days=ago)}T10:00:00Z'
            # The search itself has found quiet new videos of the same channels.
            topic = Topic(lambda niche, titles: ([True] * len(titles), 0), RUSSIAN.about, lambda: None)
            videos = [Video(f'{c.id}-new', 'Больница', 200 if c.id.startswith('new') else 50_000, 900, c.id, c.name, NICHE)
                      for c in channels]
            topic.learn(NICHE, [(u['id'], u['title']) for c in channels for u in c.uploads])
            return assess(NICHE, videos, {c.id: c for c in channels}, topic, Rules(), len(videos))
        self.assertEqual(dated(20)['Вердикт'], 'БРАТЬ')
        self.assertEqual(dated(120)['Вердикт'], 'смотреть')
        self.assertIn('тема остывает', dated(120)['Почему'])
        self.assertEqual(dated(300)['Вердикт'], 'нет')

    def test_channels_found_by_hits_do_not_raise_the_usual_level(self):
        channels = field([QUIET] * 5 + [HITS] * 6)
        topic = Topic(lambda niche, titles: ([True] * len(titles), 0), RUSSIAN.about, lambda: None)
        videos = [Video(c.uploads[0]['id'], 'Больница', c.uploads[0]['views'], 900, c.id, c.name, NICHE,
                        'расширение' if c.uploads[0]['views'] > 1000 else 'поиск') for c in channels]
        topic.learn(NICHE, [(u['id'], u['title']) for c in channels for u in c.uploads])
        result = assess(NICHE, videos, {c.id: c for c in channels}, topic, Rules(), len(videos))
        self.assertEqual(result['Обычный новичок, просмотров'], 400)

    def test_off_topic_search_results_are_dropped_everywhere(self):
        videos = [Video('good0000000', 'Советская больница', 50_000, 900, 'c1', 'Врачи', NICHE),
                  Video('bad00000000', 'Детектив: заключение', 1_300_000, 900, 'c2', 'Кино', NICHE)]
        seen = []

        def enrich(item):
            seen.append(item.id)
            return item
        options = dict(period='month', per_query=5, expand=0, min_duration=10, max_age=120, young_days=365,
                       min_subs=10_000, hit_max_age=180, workers=1, history_pages=1, allow_ukrainian=False, no_api=True)
        with patch('imagegen.niche_finder.niche_finder.search', return_value=videos), \
             patch('imagegen.niche_finder.niche_finder.web_enrich', side_effect=enrich):
            sheets = dict(analyze([NICHE], options, '', lambda *a, **k: None, lambda: None,
                                  judge=lambda niche, titles: (['больница' in t for t in titles], 0)))
        self.assertEqual(seen, ['c1'])
        self.assertEqual([row['Название'] for row in sheets['Видео']], ['Советская больница'])
        self.assertEqual(sheets['Ниши'][0]['Роликов по теме'], '1 из 2')
    def test_one_viral_giant_does_not_close_the_niche(self):
        channels = field([HITS, HITS, QUIET, QUIET])
        channels += [channel('viral', 3000, [2_200_000], 1_500_000), channel('giant', 3000, [900], 2_000_000)]
        result = verdict(channels)
        self.assertEqual(result['Вердикт'], 'БРАТЬ')
        self.assertIn('есть миллионники: 2', result['Риски'])

    def test_many_independent_winners_count_without_repeats(self):
        self.assertEqual(verdict(field([LUCK] * 4 + [QUIET] * 4))['Вердикт'], 'БРАТЬ')

    def test_sellers_are_not_an_example(self):
        channels = field([HITS, HITS, QUIET, QUIET, QUIET, QUIET])
        result = verdict(channels, sellers={'new0'})
        self.assertEqual(result['На кого смотреть'], 'new1')
        self.assertIn('что-то продают: new0', result['Риски'])

    def test_evidence_season_and_first_hit(self):
        channels = field([HITS, HITS, QUIET, QUIET])
        for item in channels[:2]:
            item.video_count = 3
            for number, upload in enumerate(item.uploads):
                upload['title'] = f'Новогодний стол {number}'
                upload['published'] = f'{date.today() - timedelta(days=5 - number)}T10:00:00Z'
        result = verdict(channels)
        self.assertIn('сезонность: 6 из 6', result['Риски'])
        self.assertEqual(result['Первый хит на ролике №'], 1)
        self.assertEqual(result['Хитов новичков за 30 дней'], 6)
        self.assertEqual([e['Канал'] for e in result['_Доказательства'][:2]], ['new0', 'new1'])


class FakeScout:
    def __init__(self, query='быт колхозов'):
        self.query = query

    def groups(self, queries, videos):
        numbers = [n for n, v in videos.items() if 'колхоз' in v['title'].lower()]
        return [{'name': 'Быт колхозов', 'query': self.query, 'hook': 'Узнавание', 'videos': numbers + [999],
                 'ideas': ['Как жили доярки']}], .001

    def sellers(self, channels):
        return [], .0001


class MicroNicheTest(unittest.TestCase):
    OPTIONS = dict(period='month', per_query=5, expand=0, min_duration=10, max_age=120, young_days=365,
                   min_subs=10_000, hit_max_age=180, workers=2, history_pages=1, allow_ukrainian=False, no_api=True)

    def run_search(self, scout, judge=None, neighbours=3):
        def make(cid, title, views):
            return Video(f'{cid}-search'.ljust(11, '0')[:11], title, views, 900, cid, cid, '')
        first = [make(f'n{i}', 'Очередь за колбасой', 500) for i in range(8)]
        second = [make(f'x{i}', 'Колхоз: трудодни', 700) for i in range(6)]

        def search(query, period, count):
            found = second if query == 'быт колхозов' else first
            return [Video(v.id, v.title, v.views, v.duration, v.channel_id, v.channel, query) for v in found]

        def enrich(item):
            item.joined = (date.today() - timedelta(days=40)).isoformat()
            item.data_source, item.subs = 'web', 100
            rising = item.id in [f'n{i}' for i in range(neighbours)]
            item.uploads = [{'id': f'{item.id}-kolhoz{k}'.ljust(11, '0')[:11] if not rising else f'{item.id}kolhoz-{k:02}'[:11],
                             'title': f'Как жили в колхозе {k}', 'views': 40_000 if rising else 100,
                             'duration': 900, 'published': None} for k in range(3)]
            return item
        judge = judge or (lambda niche, titles: (
            [('колхоз' in t.lower()) == ('колхоз' in niche.lower()) for t in titles], .0001))
        with patch('imagegen.niche_finder.niche_finder.search', side_effect=search), \
             patch('imagegen.niche_finder.niche_finder.web_enrich', side_effect=enrich):
            return dict(analyze(['дефицит ссср'], self.OPTIONS, '', lambda *a, **k: None, lambda: None,
                                judge=judge, scout=scout))

    def test_growing_neighbour_is_found_checked_and_linked(self):
        sheets = self.run_search(FakeScout())
        micro = sheets['Микрониши'][0]
        self.assertEqual((micro['Микрониша'], micro['Вердикт']), ('Быт колхозов', 'смотреть'))
        self.assertEqual(micro['Новички с регулярным успехом'], '3 из 9')
        self.assertEqual(micro['Обычный новичок, просмотров'], 700)     # only channels met in the search
        self.assertEqual(micro['_Рядом'], ['дефицит ссср'])
        self.assertEqual(sheets['Ниши'][0]['Вердикт'], 'нет')            # the neighbour's hits are not its own
        self.assertEqual(sheets['Ниши'][0]['Рядом растёт'], 'Быт колхозов')
        self.assertIn('Быт колхозов', {row['Ниша'] for row in sheets['Видео']})
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'niches.xlsx'
            write_xlsx(path, list(sheets.items()))
            self.assertTrue(path.stat().st_size)

    def test_unconfirmed_micro_niche_is_dropped(self):
        sheets = self.run_search(FakeScout(), judge=lambda niche, titles: (['колхоз' not in t.lower() for t in titles], 0))
        self.assertEqual(sheets['Микрониши'], [])
        self.assertEqual({row['Ниша'] for row in sheets['Видео']}, {'дефицит ссср'})
        self.assertTrue(all(row['Ниши'] for row in sheets['Все каналы']))

    def test_one_channel_or_a_repeated_query_is_not_a_micro_niche(self):
        self.assertEqual(self.run_search(FakeScout(), neighbours=1)['Микрониши'], [])
        self.assertEqual(self.run_search(FakeScout('дефицит в СССР'))['Микрониши'], [])

    def test_scout_failure_keeps_the_report(self):
        class Broken:
            def groups(self, *args):
                raise RuntimeError('offline')
            sellers = groups
        sheets = self.run_search(Broken())
        self.assertEqual((len(sheets['Ниши']), sheets['Микрониши']), (1, []))


if __name__ == '__main__':
    unittest.main()
