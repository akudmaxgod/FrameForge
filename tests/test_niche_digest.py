import unittest
from datetime import date, timedelta
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from imagegen.db import dump, now
from imagegen.niche_finder import digest, outlook, watch
from imagegen.niche_finder.languages import RUSSIAN
from imagegen.niche_finder.niche_finder import Rules
from imagegen.niche_finder.outlook import Outlook, compare, reserve, sides
from imagegen.niche_finder.verdict import Topic
from imagegen.niche_finder.watch import WatchList
from imagegen.niche_finder.youtube import Channel, Video
from imagegen.server import Application
from imagegen.style_study.count import ai_share
from imagegen.style_study.pilot import ai_time

UC = 'UC' + 'a' * 22


def day(ago):
    return (date.today() - timedelta(days=ago)).isoformat()


def upload(n, ago, views, title='Ролик', rough=False, **more):
    return {'id': f'v{n}-'.ljust(11, '0'), 'title': title, 'views': views, 'duration': 900,
            'published': None if rough else day(ago), 'about': day(ago) if rough else None, **more}


def channel(*uploads, identity=UC, **more):
    return Channel(id=identity, name='Канал', subs=500, joined=day(200), data_source='api', uploads=list(uploads), **more)


OLD = [upload(90 + n, 20 + n, 10_000) for n in range(5)]


class WeekTest(unittest.TestCase):
    def test_a_video_is_judged_by_what_it_is_on_the_way_to(self):
        self.assertEqual(digest.judge(30_000, 6, 10_000)[0], digest.HIT)
        self.assertEqual(digest.judge(5_200, 3, 10_000), (digest.USUAL, 1.0))      # half of a month's views by the third day
        self.assertEqual(digest.judge(100, 1, 10_000), (digest.EARLY, None))
        self.assertEqual(digest.judge(25_000, 1, 10_000), (digest.HIT, 2.5))       # early, but there is nothing to wait for
        self.assertEqual(digest.judge(1_000, 6, 10_000)[0], digest.MISS)
        self.assertEqual(digest.judge(900, 6, None), (digest.UNKNOWN, None))
        self.assertNotEqual(digest.judge(999, 1, 100)[0], digest.HIT)

    def test_only_the_last_seven_days_count_and_rough_dates_are_enough(self):
        for rough in (False, True):
            item = channel(upload(1, 1, 50_000, rough=rough), upload(2, 7, 50_000, rough=rough),
                           upload(3, 0, 0, rough=rough, duration=0), upload(4, 2, 9_000, rough=rough, duration=40), *OLD)
            self.assertEqual([(v['Дата'], v['Итог'], v['Раз к обычному']) for v in digest.week_videos(item)],
                             [(day(1), digest.HIT, 5.0)])
        self.assertIsNone(digest.week_videos(channel({**upload(1, 1, 5), 'published': None})))

    def test_digest_sorts_groups_and_names_the_silent(self):
        def video(title, verdict, views=1000, ago=1):
            return {'Название': title, 'Итог': verdict, 'Просмотры': views, 'Раз к обычному': 1, 'Дата': day(ago), 'Ссылка на видео': ''}
        rows = [{'_id': 'a', 'Канал': 'А', '_Неделя': [video('Почему утонул Титаник ночью', digest.MISS), video('Старое', digest.HIT, ago=8)]},
                {'_id': 'b', 'Канал': 'Б', '_Неделя': [video('Титаник: как утонул лайнер', digest.HIT), video('Рецепт пирога', digest.EARLY)]},
                {'_id': 'c', 'Канал': 'В', '_Неделя': []}, {'_id': 'd', 'Канал': 'Г'},
                {'_id': 'e', 'Канал': 'Д', '_Неделя': [], 'Сейчас': 'недоступен'}]
        found = digest.week(rows)
        self.assertEqual([v['Итог'] for v in found['videos']], [digest.HIT, digest.EARLY, digest.MISS])
        self.assertEqual((found['quiet'], found['unknown']), (['В'], ['Г']))
        self.assertEqual([{v['Канал'] for v in group} for group in found['shared']], [{'А', 'Б'}])


class WatchedWeekTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.service = Application(temporary.name).service
        self.watch = WatchList(self.service)

    def keep(self, identity, theme='космос', **row):
        with self.service.db.transaction() as conn:
            conn.execute('INSERT INTO niche_channels(channel_id,language,row_json,format,theme,about,covers_json,found_at,updated_at) '
                         "VALUES(?,'ru',?,'объяснение',?,'',NULL,?,?)",
                         (identity, dump({'Канал': identity[-1], 'Тип': 'взлетел', **row}), theme, now(), now()))

    def test_the_week_comes_with_the_list_and_titles_are_the_authors_own(self):
        item = channel(upload(1, 1, 50_000, 'Why the ship sank', rough=True), *OLD)
        item.data_source = 'web'
        with patch.object(watch, 'load_channels', return_value=([item], [])), \
             patch.object(watch, 'restore_titles', return_value={'v1-00000000': 'Почему утонул корабль'}) as ask:
            listed = self.watch.add({'channel': UC})
        self.assertEqual(ask.call_args.args[0], {'v1-00000000': 'Why the ship sank'})
        self.assertEqual([v['Название'] for v in listed['week']['videos']], ['Почему утонул корабль'])
        self.assertFalse(listed['stale'])

    def test_a_channel_starred_in_the_catalogue_asks_for_its_week(self):
        self.keep(UC)
        with self.service.db.transaction() as conn:
            conn.execute('INSERT INTO niche_watch(channel_id,added_at,updated_at,row_json) VALUES(?,?,?,?)', (UC, now(), now(), dump({'Канал': 'А'})))
        listed = self.watch.list()
        self.assertEqual((listed['stale'], listed['week']['unknown']), (True, ['А']))
        with patch.object(watch, 'load_channels', return_value=([channel(*OLD)], [])):
            self.assertFalse(self.watch.refresh()['stale'])

    def test_similar_channels_come_from_the_catalogue(self):
        other = lambda letter: 'UC' + letter * 22
        self.keep(UC, _Запросы=['черные дыры'])
        self.keep(other('b'))
        self.keep(other('c'), 'еда', _Запросы=['черные дыры'])
        self.keep(other('d'), 'еда')
        self.keep(other('e'), _Запросы=['черные дыры'], **{'Продаёт товары': 'похоже, да'})
        self.keep(other('f'), _Запросы=['черные дыры'], **{'Просм./день с запуска': 5})
        found = digest.similar(self.service.db, {UC})
        self.assertEqual([row['Канал'] for row in found][0], 'f')
        self.assertEqual({row['Канал'] for row in found}, {'b', 'c', 'f'})
        self.assertEqual(digest.similar(self.service.db, set()), [])


class OutlookTest(unittest.TestCase):
    NICHE = 'космос'

    def field(self):
        strong = [channel(*[upload(10 * c + n, 10, 40_000, f'Космос {c}{n}?') for n in range(3)], identity=f's{c}') for c in range(2)]
        weak = [channel(upload(100 + c, 20, 200, 'Космос'), identity=f'w{c}') for c in range(4)]
        weak[3].uploads[0]['published'] = day(1)       # has not had its chance yet
        everyone = {c.id: c for c in strong + weak}
        videos = [Video(u['id'], u['title'], u['views'], 600, c.id, c.name, self.NICHE) for c in everyone.values() for u in c.uploads[:1]]
        topic = Topic(None, RUSSIAN.about, lambda: None)
        topic.learn(self.NICHE, ((u['id'], u['title']) for c in everyone.values() for u in c.uploads))
        return videos, everyone, topic

    def test_sides_and_numbers(self):
        videos, everyone, topic = self.field()
        strong, weak = sides(self.NICHE, videos, everyone, topic, Rules())
        self.assertEqual((len(strong), {c.id for c, _ in weak}), (6, {'w0', 'w1', 'w2'}))
        both = compare(strong, weak)
        self.assertEqual((both['strong']['С вопросом, %'], both['weak']['С вопросом, %']), (100, 0))
        self.assertEqual(len(both['examples']), 3)
        self.assertIsNone(compare(strong, weak[:2]))
        self.assertEqual((reserve(2), reserve(26)), ('2 — меньше чем на месяц', '26 — примерно на 6 мес.'))

    def test_answer_of_ai_is_checked(self):
        videos, everyone, topic = self.field()
        look = lambda name: sides(name, videos, everyone, topic, Rules())
        reply = Outlook(life='Вечная', why='Интерес не зависит от времени.', difference=['Вопрос в названии', ' '],
                        themes=[{'name': 'Дыры', 'videos': [0, 1, 99]}, {'name': 'Повтор', 'videos': [0]}, {'name': 'Марс', 'videos': [2]}])
        asked = []
        scout = SimpleNamespace(outlook=lambda *data: asked.append(data) or (reply, .001))
        row, refused = {'Вердикт': 'БРАТЬ'}, {'Вердикт': 'нет'}
        outlook.outlook(scout, topic, [(self.NICHE, row), (self.NICHE, refused)], look)
        self.assertEqual((row['Срок жизни'], [t['name'] for t in row['_Темы']], len(asked)), ('вечная', ['Дыры', 'Марс'], 1))
        self.assertEqual(row['_Сравнение']['points'], ['Вопрос в названии'])
        self.assertNotIn('Срок жизни', refused)
        self.assertIn('_Сравнение', refused)       # numbers cost nothing

    def test_without_ai_or_with_a_strange_answer_nothing_is_invented(self):
        videos, everyone, topic = self.field()
        look = lambda name: sides(name, videos, everyone, topic, Rules())
        broken = SimpleNamespace(outlook=lambda *data: 1 / 0)
        strange = SimpleNamespace(outlook=lambda *data: (Outlook(life='навсегда'), 0))
        for scout in (None, broken, strange):
            row = {'Вердикт': 'БРАТЬ'}
            outlook.outlook(scout, topic, [(self.NICHE, row)], look)
            self.assertEqual(set(row), {'Вердикт', '_Сравнение'})


class ShareOfAiTest(unittest.TestCase):
    def test_frames_of_a_studied_channel(self):
        frames = lambda *values: [{'frames': [{'base': 'фото', 'ai': value} for value in values] + [None, {'base': 'пусто', 'ai': True}]}]
        self.assertEqual(ai_share(frames(True, False, False, None)), 33)
        self.assertIsNone(ai_share(frames(True, None, None)))
        self.assertIsNone(ai_share([{'frames': [{'base': 'фото'}]}]))       # a study made before

    def test_time_of_our_own_video(self):
        clip = lambda **more: {'trim_in_ms': 0, 'trim_out_ms': 4000, 'source_kind': 'scene', **more}
        self.assertEqual(ai_time({'clips': [clip(), clip(source_kind='footage'), clip(footage_overlay={'asset_id': 'x'}),
                                            clip(playback_rate=2, trim_out_ms=8000), clip(excluded=True)]}), 50)
        self.assertIsNone(ai_time({}))


if __name__ == '__main__':
    unittest.main()
