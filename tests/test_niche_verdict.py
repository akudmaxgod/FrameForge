import unittest
from datetime import date, timedelta
from unittest.mock import patch

from imagegen.niche_finder.niche_finder import Channel, Rules, Video, analyze, stems
from imagegen.niche_finder.verdict import Topic, assess

NICHE = 'Медицина СССР'


def channel(name, age, views, subs=5000):
    return Channel(id=name, name=name, subs=subs, joined=(date.today() - timedelta(days=age)).isoformat(),
                   data_source='api', uploads=[{'id': f'{name}-{i}', 'title': f'Больница {i}', 'views': v,
                                                'duration': 900} for i, v in enumerate(views)])


def verdict(channels, accept=lambda title: True):
    topic = Topic(lambda niche, titles: ([accept(t) for t in titles], .001), stems, lambda: None)
    videos = [Video(c.uploads[0]['id'], c.uploads[0]['title'], c.uploads[0]['views'], 900, c.id, c.name, NICHE)
              for c in channels]
    topic.learn(NICHE, ((u['id'], u['title']) for c in channels for u in c.uploads))
    return assess(NICHE, videos, {c.id: c for c in channels}, topic, Rules(), len(videos))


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
        topic = Topic(broken, stems, lambda: None)
        topic.learn(NICHE, [('a', 'Как работала медицина в СССР'), ('b', 'Плов в СССР')])
        self.assertTrue(topic.has(NICHE, 'a'))
        self.assertTrue(topic.rejected(NICHE, 'b'))
        self.assertIn(NICHE, topic.by_words)

    def test_ai_spending_is_capped_per_search(self):
        calls = []

        def judge(niche, titles):
            calls.append(len(titles))
            return [True] * len(titles), .015
        topic = Topic(judge, stems, lambda: None)
        topic.learn(NICHE, [(str(i), 'Больница') for i in range(1000)])
        topic.learn(NICHE, [(str(i), 'Больница') for i in range(1000)])
        self.assertEqual(calls, [100, 100])
        self.assertIn(NICHE, topic.by_words)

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


if __name__ == '__main__':
    unittest.main()
