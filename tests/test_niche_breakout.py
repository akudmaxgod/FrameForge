import unittest
from datetime import date, timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch

from imagegen.niche_finder import niche_finder, watch, youtube
from imagegen.niche_finder.breakout import find_breakout, trend, usual_views, views_per_day
from imagegen.niche_finder.niche_finder import Rules, analyze, channel_stats
from imagegen.niche_finder.youtube import Channel, SearchUnavailable, Video, YouTubeAPI, api_enrich_all
from imagegen.niche_finder.watch import WatchList, add_growth, page_of
from imagegen.server import Application

UC = 'UC' + 'a' * 22


def day(ago):
    return (date.today() - timedelta(days=ago)).isoformat()


def channel(age, videos, subs=400, name='Канал'):
    """videos: (days ago, views) or (days ago, views, seconds)."""
    return Channel(id=UC, name=name, subs=subs, joined=day(age), data_source='api', total_views=sum(v[1] for v in videos),
                   video_count=len(videos), uploads=[
                       {'id': f'video-{n:05}', 'title': f'Очередь {n}', 'views': v[1], 'published': day(v[0]) + 'T10:00:00Z',
                        'duration': v[2] if len(v) > 2 else 900} for n, v in enumerate(videos)])


class BreakoutTest(unittest.TestCase):
    def test_views_reveal_a_breakout_before_subscribers_do(self):
        rising = channel(19, [(4, 69_000), (6, 20_000), (8, 19_000), (10, 3_000)], subs=750)
        kind, reason = find_breakout(rising, Rules())
        self.assertEqual(kind, 'взлетел')
        self.assertIn('роликов от 10 тыс. просмотров: 3 из 4, каналу 19 дн.', reason)
        self.assertEqual(views_per_day(rising, Rules()), round(111_000 / 19))

    def test_single_hit_is_an_early_signal_and_quiet_channel_is_not(self):
        self.assertEqual(find_breakout(channel(10, [(5, 231_000), (6, 600), (7, 500)]), Rules())[0], 'первый выстрел')
        self.assertIsNone(find_breakout(channel(40, [(5, 900), (6, 600), (7, 500)]), Rules()))

    def test_subscribers_rule_still_works(self):
        self.assertEqual(find_breakout(channel(40, [(5, 11_000)]), Rules(), '40 дн., 12K подп.'),
                         ('взлетел', '40 дн., 12K подп.'))

    def test_shorts_do_not_make_a_breakout(self):
        shorts = channel(30, [(n + 3, 500_000, 40) for n in range(6)], subs=50_000)
        self.assertTrue(niche_finder.is_fresh(shorts, Rules()))
        self.assertIsNone(find_breakout(shorts, Rules(), niche_finder.is_fresh(shorts, Rules())))

    def test_rare_luck_and_old_success_are_not_a_breakout(self):
        rare = channel(350, [(5 + n, 12_000) for n in range(3)] + [(8 + n % 80, 200) for n in range(45)])
        kind, reason = find_breakout(rare, Rules())
        self.assertEqual(kind, 'первый выстрел')
        self.assertIn('удачных роликов 3 из 48', reason)
        self.assertIsNone(find_breakout(channel(350, [(200 + n, 50_000) for n in range(9)] + [(9, 100)]), Rules()))

    def test_old_channel_that_came_back_to_life(self):
        old = [(100 + n, 800) for n in range(10)]
        revived = channel(2000, [(5 + n * 5, 40_000) for n in range(6)] + old)
        kind, reason = find_breakout(revived, Rules())
        self.assertEqual(kind, 'ожил')
        self.assertIn('старый канал', reason)
        steady = channel(2000, [(5 + n * 5, 40_000) for n in range(6)] + [(100 + n, 45_000) for n in range(10)])
        self.assertIsNone(find_breakout(steady, Rules()))
        one = channel(2000, [(5, 900_000)] + [(10 + n * 5, 700) for n in range(5)] + old)
        self.assertIsNone(find_breakout(one, Rules()))

    def test_channel_without_age_is_not_called_new(self):
        unknown = channel(30, [(5, 50_000)] * 4)
        unknown.joined = None
        self.assertIsNone(find_breakout(unknown, Rules()))

    def test_no_dates_means_no_speed_for_an_old_channel(self):
        old = channel(2000, [(5, 50_000)] * 4)
        for upload in old.uploads:
            upload['published'] = None
        self.assertIsNone(views_per_day(old, Rules()))

    def test_trend_accounts_for_the_age_of_videos(self):
        falling = [(4 + n, 1_000) for n in range(5)] + [(30 + n, 90_000) for n in range(5)]
        self.assertEqual(trend(channel(60, falling)), 'остывает')
        # Videos of the last days have not collected their views yet: the same level is not a fall.
        self.assertEqual(trend(channel(60, [(3, 5_200)] * 5 + [(40 + n, 10_000) for n in range(5)])), 'держится')
        self.assertIsNone(trend(channel(60, [(5, 100)] * 4)))

    def test_usual_level_ignores_the_hit_shorts_and_new_videos(self):
        item = channel(60, [(1, 5), (2, 7), (10, 60_000), (12, 2_000), (14, 3_000), (16, 4_000), (18, 900_000, 30)])
        self.assertEqual(usual_views(item, 'video-00002'), 3_000)
        self.assertEqual(item.median_recent, 2500)
        hits = channel_stats(item, Rules())['outliers']
        self.assertEqual([(u['id'], u['x']) for u in hits], [('video-00002', 20.0)])

    def test_multiplier_stays_sane_on_a_tiny_channel(self):
        tiny = channel(60, [(10, 54_000), (12, 140), (14, 142), (16, 150)])
        self.assertEqual(channel_stats(tiny, Rules())['outliers'][0]['x'], 108.0)
        few = channel(9, [(4, 54_000), (5, 140)])
        self.assertIsNone(channel_stats(few, Rules())['outliers'][0]['x'])


OPTIONS = dict(period='month', per_query=5, expand=0, min_duration=10, max_age=120, young_days=365, min_subs=10_000,
               hit_max_age=180, workers=2, history_pages=1, allow_ukrainian=False, no_api=True)


class SearchTest(unittest.TestCase):
    def test_translated_titles_are_restored(self):
        found = [Video('a' * 11, 'Doctors in the USSR', 9_000, 900, 'c1', 'Врачи', 'Медицина СССР'),
                 Video('b' * 11, 'How to cook', 9_000, 900, 'c2', 'Food', 'Медицина СССР')]

        def enrich(item):
            item.joined, item.data_source = day(30), 'web'
            return item
        with patch.object(niche_finder, 'search', return_value=found), \
             patch.object(niche_finder, 'web_enrich', side_effect=enrich), \
             patch.object(youtube, 'original_title',
                          side_effect={'a' * 11: 'Врачи в СССР', 'b' * 11: 'How to cook'}.get):
            sheets = dict(analyze(['Медицина СССР'], OPTIONS, '', lambda *a, **k: None, lambda: None,
                                  judge=lambda niche, titles: ([True] * len(titles), 0)))
        self.assertEqual([row['Название'] for row in sheets['Видео']], ['Врачи в СССР'])

    def test_hits_of_newcomers_lead_to_more_channels(self):
        asked = []

        def enrich(item):
            item.joined, item.data_source, item.subs = day(30), 'web', 100
            item.uploads = [{'id': f'{item.id}-hit'.ljust(11, '0'), 'title': 'Очередь за сапогами', 'views': 80_000,
                             'duration': 900, 'published': None}]
            return item

        def by_title(title, keyword, period, n=20, language=None):
            asked.append(title)
            return [Video('z' * 11, 'Очередь за мебелью', 500, 900, 'c2', 'Второй', keyword)] if 'сапог' in title else []
        with patch.object(niche_finder, 'search', return_value=[
                Video('a' * 11, 'Очередь', 700, 900, 'c1', 'Первый', 'очереди')]), \
             patch.object(niche_finder, 'web_enrich', side_effect=enrich), \
             patch.object(niche_finder, 'search_title', side_effect=by_title):
            sheets = dict(analyze(['очереди'], {**OPTIONS, 'expand': 3}, '', lambda *a, **k: None, lambda: None,
                                  judge=lambda niche, titles: ([True] * len(titles), 0)))
        self.assertEqual(asked, ['Очередь', 'Очередь за сапогами'])
        self.assertEqual({row['Канал'] for row in sheets['Все каналы']}, {'Первый', 'Второй'})
        self.assertEqual(sheets['Ниши'][0]['Роликов по теме'], '2 из 2')
        self.assertEqual({row['Тип'] for row in sheets['Свежие растущие']}, {'первый выстрел'})
        self.assertEqual(sheets['Свежие растущие'][0]['_Хиты'][0]['Просмотры'], 80_000)

    def test_shorts_do_not_push_long_videos_out_of_the_api_sample(self):
        api = YouTubeAPI('test')
        asked = []

        def playlist(pid, pages):
            asked.append(pid)
            return ([('long-video1', day(5))], True) if pid.startswith('UULF') else (
                [(f'short{n:06}', day(1)) for n in range(60)], True)
        info = {UC: {'snippet': {'title': 'К', 'publishedAt': day(90)}, 'statistics': {'subscriberCount': '5'},
                     'contentDetails': {'relatedPlaylists': {'uploads': 'UU' + 'a' * 22}}}}
        item = Channel(id=UC)
        with patch.object(api, 'channels', return_value=info), patch.object(api, 'playlist', side_effect=playlist), \
             patch.object(api, 'videos', side_effect=lambda ids: {i: {'snippet': {'title': 'Т'}} for i in ids}):
            api_enrich_all(api, [item], 1, 4)
        self.assertEqual(asked, ['UU' + 'a' * 22, 'UULF' + 'a' * 22])
        self.assertEqual([u['id'] for u in item.uploads], ['long-video1'])


    def run_channels(self, uploads_of, judge=lambda niche, titles: (['очередь' in t.lower() for t in titles], 0)):
        def enrich(item):
            item.joined, item.data_source, item.subs = day(30), 'web', 100
            item.uploads = [{'id': f'{item.id}-{n}'.ljust(11, '0'), 'title': t, 'views': 80_000, 'duration': 900,
                             'published': None} for n, t in enumerate(uploads_of[item.id])]
            return item
        log = []
        with patch.object(niche_finder, 'search', return_value=[
                Video(f'{c}-find'.ljust(11, '0'), 'Очередь', 700, 900, c, c, 'очереди') for c in uploads_of]), \
             patch.object(youtube, 'original_title', return_value=None), \
             patch.object(niche_finder, 'web_enrich', side_effect=enrich):
            return dict(analyze(['очереди'], OPTIONS, '', lambda v, m, **k: log.append(m), lambda: None, judge=judge)), log

    def test_breakout_on_another_topic_is_marked_and_not_counted(self):
        sheets, _ = self.run_channels({'cook': ['Борщ'] * 4, 'mixed': ['Борщ', 'Борщ', 'Борщ', 'Очередь за хлебом']})
        first, second = sheets['Свежие растущие']
        self.assertEqual((first['Канал'], first['Хитов по теме'], first['_Запросы']), ('mixed', 1, ['очереди']))
        self.assertEqual(first['_Хиты'][0]['Название'], 'Очередь за хлебом')
        self.assertEqual((second['Канал'], second['Хитов по теме'], second['_Запросы']), ('cook', 0, []))
        self.assertEqual(sheets['Ниши'][0]['Свежих растущих'], 1)

    def test_topic_is_unknown_without_ai(self):
        sheets, _ = self.run_channels({'cook': ['Борщ'] * 4}, judge=None)
        self.assertIsNone(sheets['Свежие растущие'][0]['Хитов по теме'])

    def test_foreign_channel_is_left_out(self):
        sheets, log = self.run_channels({'en': ['Queue for bread'] * 4, 'ru': ['Очередь'] * 4})
        self.assertEqual([row['Канал'] for row in sheets['Все каналы']], ['ru'])
        self.assertIn('Пропущены каналы на другом языке: 1', log)

    def test_silence_of_youtube_is_not_a_bad_niche(self):
        with patch.object(niche_finder, 'search', side_effect=SearchUnavailable), self.assertRaises(SearchUnavailable):
            analyze(['а', 'б'], OPTIONS, '', lambda *a, **k: None, lambda: None)
        found = [Video('a' * 11, 'Очередь', 700, 900, 'c1', 'К', 'б')]

        def half(keyword, period, count):
            if keyword == 'а':
                raise SearchUnavailable
            return found

        def lost(item):
            item.error, item.data_source = 'HTTPError', 'web'
            return item
        with patch.object(niche_finder, 'search', side_effect=half), \
             patch.object(niche_finder, 'web_enrich', side_effect=lost):
            rows = {row['Ниша (запрос)']: row for row in dict(analyze(
                ['б', 'а'], OPTIONS, '', lambda *a, **k: None, lambda: None,
                judge=lambda niche, titles: ([True] * len(titles), 0)))['Ниши']}
        self.assertIn('YouTube не ответил на этот запрос', rows['а']['Почему'])
        self.assertIn('YouTube не отдал данные каналов: 1 из 1', rows['б']['Почему'])

    def test_failed_request_differs_from_an_empty_answer(self):
        class Reader:
            fail = False

            def __init__(self, options):
                self.log = options['logger']

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def extract_info(self, url, download):
                if self.fail:
                    self.log.error('no connection')
                return {'entries': [None] if self.fail else []}
        with patch('yt_dlp.YoutubeDL', Reader):
            self.assertEqual(youtube._search_url('u', 5, 'к', 'поиск'), [])
            Reader.fail = True
            with self.assertRaises(SearchUnavailable):
                youtube._search_url('u', 5, 'к', 'поиск')


class WatchTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.service = Application(temporary.name).service
        self.watch = WatchList(self.service)

    def test_links(self):
        base = 'https://www.youtube.com/'
        self.assertEqual(page_of('@имя'), base + '@%D0%B8%D0%BC%D1%8F/videos')
        self.assertEqual(page_of('youtube.com/@name?si=1'), base + '@name/videos')
        self.assertEqual(page_of('https://youtu.be/dQw4w9WgXcQ?t=1'), base + 'watch?v=dQw4w9WgXcQ')
        self.assertEqual(page_of(base + 'watch?v=dQw4w9WgXcQ&t=3'), base + 'watch?v=dQw4w9WgXcQ')
        self.assertEqual(page_of(UC), base + 'channel/' + UC)
        for bad in ('https://example.com/@name', 'http://127.0.0.1:8765/api', 'file:///c:/x', 'просто текст', base):
            self.assertIsNone(page_of(bad), bad)

    def test_growth_is_measured_from_the_earlier_record(self):
        with self.service.db.transaction() as conn:
            conn.execute('INSERT INTO niche_channel_days VALUES(?,?,?,?)', (UC, day(10), 100, 1000))
            conn.execute('INSERT INTO niche_channel_days VALUES(?,?,?,?)', (UC, day(90), 1, 1))
            row = {'Ссылка на канал': 'https://www.youtube.com/channel/' + UC, 'Подписчики': 600, 'Просмотров всего': 51_000}
            add_growth(conn, [row, {'Ссылка на канал': ''}])
            again = {**row}
            add_growth(conn, [again])
        self.assertEqual((row['Подписчиков в день'], row['Просмотров в день'], row['Рост за, дн.']), (50.0, 5000, 10))
        self.assertEqual(again['Подписчиков в день'], 50.0)

    def test_follow_refresh_and_remove(self):
        item = channel(19, [(4, 69_000), (6, 20_000), (8, 19_000)])
        with patch.object(watch, 'load_channels', return_value=([item], [])) as load:
            listed = self.watch.add({'channel': UC})
            self.assertEqual((listed['channels'][0]['Канал'], listed['channels'][0]['Тип'], listed['stale']),
                             ('Канал', 'взлетел', False))
            self.assertEqual(listed['channels'][0]['Лучший за 14 дней'], 'Очередь 0')
            self.watch.add({'channel': UC})
            self.assertEqual(load.call_count, 1)
            self.assertIn('1 из 1', self.watch.refresh()['message'])
        self.assertEqual(self.watch.remove({'id': UC})['channels'], [])

    def test_closed_channel_does_not_keep_the_list_outdated(self):
        other = 'UC' + 'b' * 22
        item, gone = channel(19, [(4, 69_000)]), channel(19, [(4, 100)], name='Закрытый')
        gone.id = other
        with patch.object(watch, 'load_channels', side_effect=[([item], []), ([gone], []), ([], [UC, other]), ([item], [other])]):
            self.watch.add({'channel': UC})
            self.watch.add({'channel': other})
            with self.service.db.transaction() as conn:
                conn.execute("UPDATE niche_watch SET updated_at='2026-01-01T00:00:00+00:00'")
            self.assertTrue(self.watch.refresh()['stale'])      # nothing has loaded at all: the network, try again
            listed = self.watch.refresh()
        self.assertFalse(listed['stale'])
        self.assertEqual({c['Канал']: c['Сейчас'] for c in listed['channels']}, {'Канал': None, 'Закрытый': 'недоступен'})

    def test_channel_without_data_is_not_kept(self):
        with patch.object(watch, 'load_channels', return_value=([], [UC])), self.assertRaises(Exception):
            self.watch.add({'channel': UC})
        self.assertEqual(self.watch.list()['channels'], [])


if __name__ == '__main__':
    unittest.main()
