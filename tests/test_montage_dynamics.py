"""Moving joins, accents, montage sounds, the Dynamics setting and infographics."""
import copy
import math
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from imagegen import montage_dynamics as dynamics
from imagegen import montage_infographics as graphics
from imagegen import montage_motion as motion
from imagegen import montage_sounds as sounds
from imagegen.components import cpu_render
from imagegen.domain import DomainError
from imagegen.editing import normalize
from imagegen.gpu_pixels import cuda


def picture(a, b, c, size=(320, 180)):
    x, y = np.meshgrid(np.arange(size[0]), np.arange(size[1]))
    return Image.fromarray(np.stack(((x * a + y) % 256, (y * b + 40) % 256, (x + y * c) % 256), -1).astype(np.uint8))


def still(name, length=4000, **extra):
    return {'edit_clip_id': name, 'trim_in_ms': 0, 'trim_out_ms': length, 'media_type': 'image', **extra}


class MotionPixelTests(unittest.TestCase):
    def test_every_join_starts_and_ends_on_the_exact_pictures_and_matches_the_cpu(self):
        for size in ((320, 180), (180, 320)):
            first, second = picture(2, 1, 1, size), picture(1, 2, 3, size)
            for name, kind in motion.JOINS.items():
                with self.subTest(name=name, size=size):
                    for progress, exact in ((0 if name != 'slide' else None, first), (1, second)):
                        if progress is not None:
                            shown = cuda().asnumpy(motion.apply_motion(first, second, kind=kind, progress=progress))
                            np.testing.assert_array_equal(shown, np.asarray(exact))
                    for progress in (.1, .3, .5, .7, .9):
                        gpu = cuda().asnumpy(motion.apply_motion(first, second, kind=kind, progress=progress, index=33))
                        cpu = np.asarray(motion.reference(first, second, kind, 33, progress, 1., 0., 0., 0.))
                        difference = np.abs(gpu.astype(int) - cpu)
                        self.assertLessEqual(difference.max(), 2)
                        self.assertLess(difference.mean(), .3)

    def test_camera_pass_matches_the_cpu_inside_and_outside_the_picture(self):
        frame = picture(1, 2, 1)
        for values in ({'zoom': 1.16}, {'zoom': 1.05, 'move_x': .015, 'move_y': -.01}, {'flash': .8},
                       {'zoom': 1.01, 'move_x': .05}):
            with self.subTest(values=values):
                gpu = cuda().asnumpy(motion.apply_motion(frame, **values))
                token = cpu_render.set(True)
                try:
                    cpu = np.asarray(motion.apply_motion(frame, **values))
                finally:
                    cpu_render.reset(token)
                self.assertLessEqual(np.abs(gpu.astype(int) - cpu).max(), 1)

    def test_shake_never_shows_the_edge_of_the_picture(self):
        rows = [{'kind': 'shake', 'clip_id': 'a', 'strength': 100, 'start_ms': 0, 'end_ms': 460}]
        for time in range(0, 460, 7):
            zoom, x, y, _ = motion.camera(rows, time)
            self.assertLessEqual(max(abs(x), abs(y)), (1 - 1 / zoom) / 2 + 1e-9)


class MotionTimingTests(unittest.TestCase):
    def test_moving_joins_overlap_like_a_dissolve_in_both_timing_modes(self):
        base = {'clips': [still('a'), still('b')], 'transitions': [{'left': 'a', 'right': 'b', 'duration_ms': 400}]}
        for mode in (None, 'voice_fit'):
            document = {**copy.deepcopy(base), 'timing_mode': mode}
            document['transitions'][0]['kind'] = 'dissolve'
            expected = normalize(document)
            for kind in motion.JOINS:
                document['transitions'][0]['kind'] = kind
                got = normalize(document)
                self.assertEqual([(c['start_ms'], c['end_ms']) for c in got['clips']],
                                 [(c['start_ms'], c['end_ms']) for c in expected['clips']])
                arriving = got['clips'][1]
                self.assertEqual(motion.join(arriving, arriving['start_ms'] + 200), (motion.JOINS[kind], .5))
                self.assertIsNone(motion.join(arriving, arriving['start_ms'] + 400))

    def test_accents_follow_their_clip_and_disappear_with_it(self):
        rows = motion.validate_accents([
            {'id': '1', 'clip_id': 'b', 'offset_ms': 500, 'kind': 'punch', 'strength': 70, 'sound': 'hit', 'extra': 1},
            {'id': '2', 'clip_id': 'gone', 'offset_ms': 0, 'kind': 'flash'},
            {'id': '3', 'clip_id': 'a', 'offset_ms': 3990, 'kind': 'pull'}])
        self.assertNotIn('extra', rows[0])
        timeline = normalize({'clips': [still('a'), still('b')]})
        self.assertEqual([(r['id'], r['start_ms']) for r in motion.resolve_accents(rows, timeline)], [('1', 4500)])
        self.assertEqual(motion.camera([], 100), (1, 0, 0, 0))
        for bad in ({'kind': 'spin'}, {'strength': 0}, {'offset_ms': -1}, {'offset_ms': math.nan}, {'sound': 'song'},
                    {'clip_id': '../x'}):
            with self.subTest(bad=bad), self.assertRaises(DomainError):
                motion.validate_accents([{'id': '1', 'clip_id': 'b', 'offset_ms': 0, 'kind': 'punch', 'strength': 70, **bad}])

    def test_freeze_stands_still_then_catches_up_without_a_jump(self):
        rows = [{'kind': 'freeze', 'clip_id': 'a', 'strength': 70, 'start_ms': 1000, 'end_ms': 1900}]
        clip = {'edit_clip_id': 'a', 'media_type': 'video', 'muted': True}
        clock = [motion.held_time(rows, clip, t) for t in range(900, 2000, 10)]
        self.assertEqual(motion.held_time(rows, clip, 1400), 1000)
        self.assertEqual(motion.held_time(rows, clip, 1900), 1900)
        self.assertTrue(all(0 <= b - a <= 20.0001 for a, b in zip(clock, clock[1:])))
        # A clip whose own sound is heard keeps its clock.
        self.assertEqual(motion.held_time(rows, {**clip, 'muted': False}, 1200), 1200)


class SoundTests(unittest.TestCase):
    def test_sounds_are_repeatable_and_have_silent_edges(self):
        catalogue = sounds.catalogue()
        self.assertEqual(set(catalogue), set(sounds.SOUNDS))
        for name, (_, length, _) in sounds.SOUNDS.items():
            data = sounds.samples(name)
            self.assertEqual(data.shape, (2, length * 48))
            self.assertAlmostEqual(float(np.abs(data).max()), .9, places=3)
            self.assertEqual(float(np.abs(data[:, (0, -1)]).max()), 0)
            sounds.samples.cache_clear()
            np.testing.assert_array_equal(data, sounds.samples(name))

    def test_events_sit_on_the_join_and_the_word_and_obey_the_switch(self):
        document = {'clips': [still('a'), still('b')], 'sound_design': {'enabled': True, 'volume': .5},
                    'transitions': [{'left': 'a', 'right': 'b', 'kind': 'zoom', 'duration_ms': 400, 'sound': 'whoosh'}]}
        timeline = normalize(document)
        accent = [{'start_ms': 1000, 'strength': 100, 'sound': 'hit'}]
        cues = sounds.events(document, timeline, accent)
        self.assertEqual([(c['sound'], c['start_ms'], c['gain']) for c in cues],
                         [('hit', 988, .5), ('whoosh', 3600 + 200 - 300, .5)])
        document['sound_design'] = sounds.validate_design({'enabled': True, 'volume': .5, 'transitions': False})
        self.assertEqual([c['sound'] for c in sounds.events(document, timeline, accent)], ['hit'])
        self.assertNotIn('transitions', sounds.validate_design({'enabled': True, 'transitions': True}))
        document['sound_design']['enabled'] = False
        self.assertEqual(sounds.events(document, timeline, accent), [])
        del document['sound_design']
        self.assertEqual(sounds.events(document, timeline, accent), [])

    def test_mixer_is_the_same_in_any_block_size(self):
        cues = [{'sound': 'hit', 'start_ms': -5, 'gain': .5}, {'sound': 'pop', 'start_ms': 30, 'gain': 1}]
        results = []
        for size in (2000, 700, 48000):
            mixer, whole = sounds.SoundMixer(cues), np.zeros((2, 48000), dtype=np.float32)
            for start in range(0, 48000, size):
                mixer.add(whole[:, start:start + size], start)
            results.append(whole)
        np.testing.assert_allclose(results[0], results[1], atol=1e-6)
        np.testing.assert_allclose(results[0], results[2], atol=1e-6)
        self.assertGreater(np.abs(results[0]).max(), .3)

    def test_music_goes_down_for_speech_only(self):
        quiet = np.full(400, .0004)
        levels = quiet.copy()
        levels[100:150], levels[160:200] = .2, .15  # the short pause belongs to the phrase
        spans = sounds.speech_spans(levels)
        self.assertEqual(spans, [[2000, 4000]])
        self.assertEqual(sounds.speech_spans(quiet), [])
        track = {'offset_ms': 1000, 'trim_in_ms': 500, 'trim_out_ms': 9000, 'volume': 1}
        duck = sounds.Ducker(spans, track, 60)
        self.assertEqual(duck.gain(1000), 1)
        self.assertAlmostEqual(duck.gain(3500), .4)
        self.assertEqual(duck.gain(6000), 1)
        gains = [duck.gain(t) for t in range(1000, 6000, 10)]
        self.assertLess(max(abs(a - b) for a, b in zip(gains, gains[1:])), .04)


def row(name, start, quote, *, char=0, place='A', length=5000):
    result = {'clip_id': name, 'start_ms': start, 'length_ms': length, 'quote': quote, 'char_start': char,
              'char_end': char + len(quote), 'place': place, 'overlay': False}
    result['at'] = dynamics._clock(result, [], [])
    return result


class DynamicsTests(unittest.TestCase):
    def rows(self, count=60):
        texts = ('Они шли по дороге.', 'Внезапно всё исчезло!', 'и свернули к реке', 'Город спал.', 'Раздался взрыв.')
        rows, char = [], 0
        for index in range(count):
            quote = texts[index % len(texts)]
            rows.append(row(f'c{index}', index * 5000, quote, char=char, place='AB'[index // 7 % 2]))
            char += len(quote) + 1
        return rows

    def test_levels_grow_and_neighbouring_joins_differ(self):
        rows, counts = self.rows(), []
        for level in dynamics.LEVELS:
            joins = dynamics.plan_joins(rows, ' ' * 5000, level, set())
            counts.append(len(joins))
            kinds = [join['kind'] for join in joins]
            self.assertTrue(all(a != b for a, b in zip(kinds, kinds[1:])), kinds)
            self.assertNotIn('glitch', kinds)
            starts = [int(join['right'][1:]) * 5000 for join in joins]
            self.assertTrue(all(b - a >= dynamics.LEVELS[level]['gap'] for a, b in zip(starts, starts[1:])))
            # "и свернули к реке" does not end a sentence: the cut after it stays plain.
            self.assertFalse([join for join in joins if int(join['left'][1:]) % 5 == 2
                              and rows[int(join['left'][1:])]['place'] == rows[int(join['right'][1:])]['place']])
        self.assertLess(counts[0], counts[1])
        self.assertLess(counts[1], counts[2])

    def test_accents_match_the_words_and_keep_their_distance(self):
        rows = self.rows()
        for level, rule in dynamics.LEVELS.items():
            accents = dynamics.plan_accents(rows, level, [], [])
            self.assertLessEqual(len(accents), 5 * rule['accents'])
            times = [int(a['clip_id'][1:]) * 5000 + a['offset_ms'] for a in accents]
            self.assertTrue(all(b - a >= rule['space'] for a, b in zip(times, times[1:])))
            for accent in accents:
                quote = rows[int(accent['clip_id'][1:])]['quote']
                self.assertTrue('взрыв' in quote or 'Внезапно' in quote)
                self.assertEqual(accent['kind'] == 'shake', 'взрыв' in quote and level != 'calm')
            zooms = [a['kind'] for a in accents if a['kind'] in ('punch', 'pull')]
            self.assertTrue(all(a != b for a, b in zip(zooms, zooms[1:])))

    def test_manual_choices_block_automatic_ones(self):
        rows = self.rows(12)
        manual = {(a['clip_id'], b['clip_id']) for a, b in zip(rows, rows[1:])}
        self.assertEqual(dynamics.plan_joins(rows, '', 'punchy', manual), [])
        self.assertEqual(dynamics.plan_accents(rows, 'punchy', [t * 2000 for t in range(40)], []), [])
        self.assertEqual(dynamics.plan_accents([], 'punchy', [], []), [])
        self.assertEqual(dynamics.plan_joins(rows[:1], '', 'punchy', set()), [])

    def test_the_channel_decides_which_joins_and_accents_are_placed(self):
        rows, story = self.rows(), ' ' * 5000
        joins = lambda level, names: dynamics.plan_joins(rows, story, level, set(), dynamics.channel_joins(names))
        self.assertEqual(joins('punchy', {'резкая': 100}), [])
        placed = joins('lively', {'резкая': 50, 'вспышка': 40, 'растворение': 10})
        kinds = [row['kind'] for row in placed]
        self.assertEqual(set(kinds), {'burn', 'dissolve'})
        self.assertGreater(kinds.count('burn'), 2 * kinds.count('dissolve'))
        self.assertAlmostEqual(len(placed) / 59, .5, delta=.12)
        self.assertLess(len(joins('calm', {'вспышка': 50})), len(placed))
        accents = lambda moves: {row['kind'] for row in dynamics.plan_accents(rows, 'punchy', [], [], moves)}
        self.assertEqual(accents(['отъезд']), {'pull'})
        self.assertEqual(accents(['тряска']), {'shake'})
        self.assertEqual(accents(['нет']), set())
        self.assertIn('punch', accents(None))

    def test_recognised_words_beat_the_estimate(self):
        item = row('a', 10_000, 'Они долго шли, и вдруг раздался крик', char=100)
        words = [(100, 10_100), (104, 10_300), (117, 13_900), (123, 14_200)]
        exact = dynamics._clock(item, words, [w[0] for w in words])
        self.assertEqual(exact(17), 3900)
        self.assertNotAlmostEqual(item['at'](17), 3900, delta=100)
        # Timings of another recording must not throw the accent out of the clip.
        self.assertEqual(dynamics._clock(item, [(100, 90_000)], [100])(17), item['at'](17))


class MarkTests(unittest.TestCase):
    ROW = {'id': 'm', 'kind': 'route', 'look': 'blue', 'points': [{'x': .1, 'y': .8, 'label': 'А'}, {'x': .5, 'y': .2}, {'x': .9, 'y': .7}],
           'start_ms': 0, 'duration_ms': 3000}

    def test_validation(self):
        [row] = graphics.validate_graphics([self.ROW])
        self.assertEqual(row['points'][0], {'x': .1, 'y': .8, 'label': 'А'})
        for change in ({'points': self.ROW['points'][:1]}, {'points': [{'x': .5, 'y': .5}] * 2}, {'points': [None, None]}, {'look': 'night'},
                       {'points': self.ROW['points'] * 3}, {'kind': 'arrow'}):
            with self.assertRaises(graphics.DomainError):
                graphics.validate_graphics([{**self.ROW, **change}])

    def test_a_mark_leaves_with_its_picture_and_a_number_stays(self):
        timeline = {'duration_ms': 9000, 'clips': [{'edit_clip_id': 'a', 'start_ms': 0, 'base_duration_ms': 2000}]}
        rows = [{'id': kind, 'kind': kind, 'clip_id': 'a', 'offset_ms': 500, 'duration_ms': 3000} for kind in ('arrow', 'number')]
        self.assertEqual([row['end_ms'] for row in graphics.resolve(rows, timeline)], [2000, 3500])

    def test_a_mark_stands_together_with_a_number_in_the_video(self):
        from imagegen.components import cpu_render
        from PIL import ImageChops
        token = cpu_render.set(True)
        try:
            size, timeline = (1280, 720), {'clips': [], 'duration_ms': 4000}
            number = {'id': 'n', 'kind': 'number', 'look': 'night', 'title': '', 'unit': '', 'values': [{'value': 5}],
                      'start_ms': 500, 'duration_ms': 3000}
            empty, black = graphics.GraphicOverlay([], timeline, size), graphics.Image.new('RGB', size)
            self.assertIs(empty.paint(black, 2000), black)
            both, one = (graphics.GraphicOverlay(rows, timeline, size).paint(black, 2400) for rows in ([self.ROW, number], [number]))
            box = ImageChops.difference(both, one).getbbox()
            self.assertLess(box[0], 140)
            self.assertGreater(box[2], 1140)
            self.assertIsNotNone(one.getbbox())
        finally:
            cpu_render.reset(token)


class InfographicTests(unittest.TestCase):
    ITEMS = (
        {'kind': 'number', 'title': 'Рабочих на стройке', 'unit': 'человек', 'values': [{'value': 20000}]},
        {'kind': 'number', 'look': 'clear', 'unit': 'очень длинная единица измерения'[:24], 'values': [{'value': 1e12}]},
        {'kind': 'share', 'look': 'paper', 'title': 'населения', 'values': [{'value': 42.5}]},
        {'kind': 'compare', 'unit': 'м', 'values': [{'label': 'Башня', 'value': 146}, {'label': 'Стена', 'value': 0}]},
        {'kind': 'timeline', 'values': [{'label': f'{year} год', 'text': 'Событие ' * 7} for year in range(1201, 1206)]},
    )

    def test_every_kind_fits_every_frame_size_and_ends_on_the_exact_value(self):
        for item in self.ITEMS:
            for size in ((1280, 720), (1920, 1080), (1080, 1920)):
                with self.subTest(kind=item['kind'], size=size):
                    frames = graphics.strip(item, size)
                    self.assertEqual(len(frames), graphics.FRAMES)
                    self.assertEqual({frame.size for frame in frames}, {frames[0].size})
                    x, y = graphics._origin(item, *frames[0].size, size)
                    self.assertTrue(0 <= x and x + frames[0].width <= size[0] and 0 <= y and y + frames[0].height <= size[1])
                    self.assertNotEqual(frames[4].tobytes(), frames[-1].tobytes())
        self.assertEqual(graphics.spoken_number(20000), '20\u00a0000')
        self.assertEqual(graphics.spoken_number(3.5), '3,5')
        self.assertEqual(graphics.spoken_number(1453), '1453')

    def test_half_transparent_strokes_do_not_cut_the_panel(self):
        art = np.asarray(graphics.strip(self.ITEMS[2], (1280, 720))[3])
        inside = art[20:-20, 20:-20, 3]
        self.assertGreaterEqual(int(inside.min()), 240)

    def test_validation(self):
        good = {**self.ITEMS[0], 'id': 'x', 'start_ms': 0, 'duration_ms': 3000, 'sound': 'count', 'junk': 1}
        self.assertNotIn('junk', graphics.validate_graphics([good])[0])
        for bad in ({'kind': 'pie'}, {'values': []}, {'values': [{'value': -1}]}, {'values': [{'value': True}]},
                    {'kind': 'share', 'values': [{'value': 101}]}, {'kind': 'compare'}, {'duration_ms': 100},
                    {'look': 'neon'}, {'title': 'я' * 90}, {'sound': 'x'}, {'id': '../'},
                    {'kind': 'compare', 'values': [{'label': 'a', 'value': 0}, {'label': 'b', 'value': 0}]}):
            with self.subTest(bad=bad), self.assertRaises(DomainError):
                graphics.validate_graphics([{**good, **bad}])

    def test_numbers_are_read_from_figures_and_words(self):
        text = 'В городе жило 12 000 человек, сорок два процента погибли, осталось 3 миллиона рублей и 3,5 метра, а он один.'
        self.assertEqual({n for n, _, _ in graphics.numbers(text)}, {12000, 42, 3, 3000000, 3.5})
        self.assertEqual(graphics.local(text)['values'], [{'value': 42}])
        self.assertIsNone(graphics.local('Их было 42 человека.'))

    def test_invented_figures_and_words_are_dropped(self):
        def check(kind, values, text, **extra):
            return graphics.ground(graphics._Item(id=1, kind=kind, values=values, **extra), text, 'Раньше башня была ниже: 93 метра.')
        text = 'Теперь новая башня поднялась на 146 метров.'
        found = check('compare', [{'label': 'Раньше', 'value': 93}, {'label': 'Теперь', 'value': 146}], text, unit='м')
        self.assertEqual([v['value'] for v in found['values']], [93, 146])
        self.assertIsNone(check('compare', [{'label': 'Раньше', 'value': 93}, {'label': 'Теперь', 'value': 150}], text))
        self.assertIsNone(check('compare', [{'label': 'Эйфелева', 'value': 93}, {'label': 'Теперь', 'value': 146}], text))
        self.assertIsNone(check('timeline', [{'label': '1453'}, {'label': '1204'}], text))
        self.assertEqual(check('number', [{'value': 146}], text, unit='м', title='Высота небоскрёба')['title'], '')

    def test_suggestions_work_without_a_key_and_skip_occupied_moments(self):
        rows = [row('a', 0, 'Погибло 42 процента населения.'), row('b', 5000, 'Город опустел.'),
                row('c', 30_000, 'Лишь 10 процентов жителей вернулись.')]

        class Editing:
            document = {'clips': [], 'titles': []}

            def get(self, _):
                return {'document': self.document, 'timeline': {'clips': [], 'duration_ms': 40_000}, 'revision': 3}

        class Service:
            editing = Editing()

            def settings(self):
                return {}
        with patch.object(dynamics, 'fragments', lambda *_: copy.copy(rows)), patch.dict('os.environ', {'DEEPSEEK_API_KEY': ''}):
            result = graphics.suggest(Service(), 'p')
            self.assertFalse(result['by_meaning'])
            self.assertEqual([(s['kind'], s['title'], s['clip_id']) for s in result['suggestions']],
                             [('share', 'Населения', 'a'), ('share', 'Жителей вернулись', 'c')])
            self.assertEqual(len(graphics.validate_graphics(result['suggestions'])), 2)
            Editing.document = {'clips': [], 'titles': [{'id': 't', 'kind': 'measurement', 'text': '42', 'subtitle': '',
                                                         'start_ms': 500, 'duration_ms': 3000}]}
            self.assertEqual([s['clip_id'] for s in graphics.suggest(Service(), 'p')['suggestions']], ['c'])

    def test_ai_answers_are_checked_cached_and_a_failure_falls_back(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from imagegen.material_search import ai_stock
        rows = [{'clip_id': 'a', 'quote': 'Теперь башня поднялась на 146 метров.', 'before': 'Раньше было 93 метра.'},
                {'clip_id': 'b', 'quote': 'Прошло 20 лет.', 'before': ''}]
        answer = {'items': [
            {'id': 1, 'kind': 'compare', 'unit': 'м', 'values': [{'label': 'Раньше', 'value': 93}, {'label': 'Теперь', 'value': 146}]},
            {'id': 2, 'kind': 'number', 'title': 'Прошло', 'unit': 'лет', 'values': [{'value': 30}]},
            {'id': 9, 'kind': 'number', 'unit': 'лет', 'values': [{'value': 20}]}]}
        calls = []

        def ask(_sdk, _system, payload, schema, max_tokens):
            calls.append(payload)
            return schema.model_validate(answer), {}
        with tempfile.TemporaryDirectory() as root:
            service = SimpleNamespace(root=Path(root))
            with patch.object(ai_stock, 'api_key', lambda _: 'test'), \
                    patch.object(ai_stock, 'make_sdk', lambda _: SimpleNamespace(close=lambda: None)), \
                    patch.object(ai_stock, 'ask_json', ask):
                found = graphics._ask(service, rows)
                self.assertEqual(found, graphics._ask(service, rows))
            self.assertEqual(len(calls), 1)
            self.assertEqual(list(found), ['a'])
            self.assertEqual([v['value'] for v in found['a'][0]['values']], [93, 146])

            def broken(*_, **__):
                raise RuntimeError('no network')
            rows[0]['before'] = ''
            with patch.object(ai_stock, 'api_key', lambda _: 'test'), \
                    patch.object(ai_stock, 'make_sdk', lambda _: SimpleNamespace(close=lambda: None)), \
                    patch.object(ai_stock, 'ask_json', broken):
                self.assertIsNone(graphics._ask(service, rows))


class ExportTests(unittest.TestCase):
    """A real MP4: the picture and the sound of every new feature reach the file."""

    def setUp(self):
        from tests.test_montage import MontageTests, wav
        self.case = MontageTests()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.service, self.pid, self.doc, self.wav = self.case.service, self.case.pid, self.case.doc, wav
        for index, color in enumerate(((190, 40, 30), (30, 60, 190), (40, 160, 60))):
            clip = self.doc['clips'][index]
            path = self.service.root / f'{index}.png'
            Image.new('RGB', (320, 180), color).save(path)
            with self.service.db.transaction() as conn:
                conn.execute("INSERT INTO generations(id,project_id,purpose,state,snapshot,seed,asset_id,created_at) "
                             "VALUES(?,?,'edit_image','succeeded','{}',0,?,'2026')", (f'g{index}', self.pid, f'a{index}'))
                conn.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)',
                             (f'a{index}', self.pid, f'g{index}', path.name, 'x', 320, 180, 1))
            clip.update(media_type='image', source_image_asset_id=f'a{index}', source_video_asset_id=None,
                        trim_in_ms=0, trim_out_ms=2000, muted=True, source_kind='footage', source_scene_revision=0)
            clip.pop('scene_id', None)

    def export(self, cpu=False):
        import av
        from imagegen.export_worker import render
        document = self.service.editing.validate(self.pid, self.doc)
        output = self.service.root / 'dynamic.mp4'
        with patch('imagegen.components.installed_profile', lambda *_: {'export': 'cpu' if cpu else 'cuda'}):
            render(self.service, document, output, lambda *_: None, lambda: False, size=(320, 180))
        with av.open(str(output)) as media:
            frames = [frame.to_ndarray(format='rgb24').astype(int) for frame in media.decode(video=0)]
        with av.open(str(output)) as media:
            sound = [frame.to_ndarray() for frame in media.decode(audio=0)] if media.streams.audio else []
        return frames, np.concatenate(sound, axis=1) if sound else None

    def dynamic(self):
        ids = [clip['edit_clip_id'] for clip in self.doc['clips']]
        self.doc['transitions'] = [
            {'left': ids[0], 'right': ids[1], 'kind': 'slide', 'duration_ms': 500, 'sound': 'sweep'},
            {'left': ids[1], 'right': ids[2], 'kind': 'burn', 'duration_ms': 500, 'sound': 'burn'}]
        self.doc['accents'] = [{'id': 'x', 'clip_id': ids[0], 'offset_ms': 500, 'kind': 'flash', 'strength': 100, 'sound': 'hit'}]
        self.doc['infographics'] = [{'id': 'n', 'kind': 'number', 'look': 'paper', 'title': 'Высота', 'unit': 'м',
                                     'values': [{'value': 146}], 'start_ms': 3700, 'duration_ms': 1700}]
        self.doc['sound_design'] = {'enabled': True, 'volume': .8}

    def test_joins_accents_infographics_and_sounds_are_in_the_file(self):
        self.dynamic()
        for cpu in (False, True):
            with self.subTest(cpu=cpu):
                frames, sound = self.export(cpu)
                self.assertEqual(len(frames), 24 * 5)
                red, blue = frames[6][90, 20], frames[60][90, 20]
                self.assertGreater(red[0] - red[2], 100)
                self.assertGreater(blue[2] - blue[0], 100)
                self.assertGreater(frames[12].min(), 190, 'the flash lifts the whole picture')
                # The next picture slides in from the right: both are visible at once.
                sliding = frames[38]
                self.assertGreater(sliding[90, 5, 0], sliding[90, 5, 2])
                self.assertGreater(sliding[90, 314, 2], sliding[90, 314, 0])
                self.assertGreater(frames[110][30:70, 200:300].mean(), frames[80][30:70, 200:300].mean() + 60)
                loud = lambda a, b: float(np.abs(sound[:, int(a * 48000):int(b * 48000)]).max())
                self.assertLess(loud(.1, .4), .01)
                self.assertGreater(loud(.5, .6), .3)
                self.assertGreater(loud(1.65, 1.85), .1)

    def test_music_is_lower_only_while_the_voice_speaks(self):
        import base64
        import io
        import wave
        tone = np.sin(np.arange(48000 * 5) * 2 * np.pi * 440 / 48000)
        parts = {'voice': np.where((np.arange(len(tone)) > 96000) & (np.arange(len(tone)) < 144000), tone, 0), 'music': tone}
        ids = {}
        for role, samples in parts.items():
            buffer = io.BytesIO()
            with wave.open(buffer, 'wb') as out:
                out.setnchannels(1), out.setsampwidth(2), out.setframerate(48000)
                out.writeframes((samples * 12000).astype('<i2').tobytes())
            ids[role] = self.service.editing.audio(self.pid, {'filename': role + '.wav',
                                                              'data': base64.b64encode(buffer.getvalue()).decode()})['asset_id']
        # The voice track is silent in the mix, so only the music level is measured.
        self.doc['audio_tracks'] = [{'role': role, 'asset_id': ids[role], 'trim_in_ms': 0, 'trim_out_ms': 5000, 'offset_ms': 0,
                                     'volume': volume, 'fade_in_ms': 0, 'fade_out_ms': 0, 'enabled': True}
                                    for role, volume in (('voice', .25), ('music', .5))]
        levels = []
        for ducking in (0, 60):
            self.doc['music_ducking'] = ducking
            _, sound = self.export()
            levels.append([float(np.sqrt(np.mean(sound[:, int(a * 48000):int((a + .2) * 48000)] ** 2))) for a in (.8, 2.4, 4.2)])
        (before, _, after), (quiet_before, spoken, quiet_after) = levels
        self.assertAlmostEqual(quiet_before / before, 1, delta=.03)
        self.assertAlmostEqual(quiet_after / after, 1, delta=.03)
        self.assertLess(spoken, levels[0][1] * .75)

    def test_server_suggests_for_a_saved_montage_and_refuses_an_old_one(self):
        self.case.save()
        app = self.case.app
        base = f'/api/projects/{self.pid}/edit/'
        found = app.dispatch('POST', base + 'dynamics', {'level': 'punchy', 'expected_revision': 1})
        self.assertEqual(found['revision'], 1)
        self.assertTrue(all(row['automatic'] for row in found['transitions'] + found['accents']))
        for data in ({'level': 'punchy', 'expected_revision': 7}, {'level': 'max', 'expected_revision': 1}):
            with self.assertRaises(DomainError):
                app.dispatch('POST', base + 'dynamics', data)
        self.assertIn('whoosh', app.dispatch('GET', base + 'sounds', {}))
        self.assertTrue(app.dispatch('POST', base + 'infographics/preview',
                                     {'kind': 'share', 'values': [{'value': 5}]})['sheet'].startswith('data:image/png'))


if __name__ == '__main__':
    unittest.main()
