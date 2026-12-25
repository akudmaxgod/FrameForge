"""Subtitles: words from the voice, grouping, clock, artwork and the job. No models, no network."""
import copy
import unittest

import numpy as np
from PIL import Image

from imagegen import montage_captions as captions
from imagegen.domain import DomainError
from imagegen.montage_titles import TitleOverlay
from imagegen.montage_voice_fit import subtitles


def spoken(text, step=.4, start=0.):
    return [{'word': ' ' + word, 'start': start + n * step, 'end': start + n * step + step * .8, 'probability': .95}
            for n, word in enumerate(text.split())]


def asr(text, **more):
    words = spoken(text, **more)
    return {'segments': [{'words': words}], 'audio_duration': words[-1]['end'] + 1}


def texts(words):
    return [word[2] for word in words]


def row(count, step=300):
    return [[n * step, n * step + 250, f'слово{n % 7}'] for n in range(count)]


def document(words, **more):
    look = {'enabled': True, 'style': 'outline', 'size': 'medium', 'place': 'bottom', 'asset_id': 'v', 'words': words, **more}
    return {'clips': [], 'captions': look, 'audio_tracks': [
        {'role': 'voice', 'asset_id': 'v', 'trim_in_ms': 0, 'trim_out_ms': 60_000, 'offset_ms': 0}]}


def timeline(doc, duration=60_000):
    return {'clips': [], 'duration_ms': duration, 'audio_tracks': doc['audio_tracks']}


class WordsTest(unittest.TestCase):
    def test_spelling_and_punctuation_come_from_the_story(self):
        story = 'Город «Помпеи» — древний, богатый. Он погиб в 79 году!'
        words = captions.words_from(asr('город помпей древний богатый он погиб в 79 году'), story)
        self.assertEqual(texts(words), ['Город', '«Помпеи» —', 'древний,', 'богатый.', 'Он', 'погиб', 'в', '79', 'году!'])
        self.assertEqual(words[2][0], 800)

    def test_a_word_written_together_stays_together(self):
        words = captions.words_from(asr('in the 20th century and or later people came'), 'In the 20th century, and/or later, people came.')
        self.assertEqual(texts(words), ['In', 'the', '20th', 'century,', 'and/or', 'later,', 'people', 'came.'])

    def test_a_story_that_was_not_read_is_ignored(self):
        words = captions.words_from(asr('Совсем другой текст, его диктор придумал сам.'), 'Wide shot of an old harbour at dawn, cinematic')
        self.assertEqual(texts(words)[:4], ['Совсем', 'другой', 'текст,', 'его'])

    def test_skipped_part_of_the_story_gets_no_time(self):
        skipped = ' '.join(f'лишнее{n}' for n in range(30))
        words = captions.words_from(asr('первая часть истории рассказана здесь вторая часть истории закончена'),
                                    f'Первая часть истории рассказана здесь. {skipped}. Вторая часть истории закончена.')
        self.assertFalse([w for w in texts(words) if 'лишнее' in w])

    def test_words_of_a_number_follow_each_other(self):
        words = captions.words_from(asr('там жило 1250 человек и они ушли'), 'Там жило тысяча двести пятьдесят человек и они ушли.')
        number = words[2:5]
        self.assertEqual(texts(number), ['тысяча', 'двести', 'пятьдесят'])
        self.assertTrue(number[0][0] < number[1][0] < number[2][0] < words[5][0])


class GroupTest(unittest.TestCase):
    def test_no_word_is_lost_and_rows_fit(self):
        for style in captions.STYLES:
            for portrait in (False, True):
                words = row(200)
                words[20][2] += '.'
                words[33][2] += ','
                cues = captions.group(words, style, portrait)
                self.assertEqual([t for cue in cues for line in cue['rows'] for t in line], texts(words))
                limit, rows, count = captions.limits(style, portrait)
                for cue, after in zip(cues, [*cues[1:], None]):
                    self.assertLessEqual(len(cue['rows']), rows)
                    self.assertLessEqual(sum(map(len, cue['rows'])), count)
                    self.assertLessEqual(max(len(' '.join(line)) for line in cue['rows']), limit * 1.3)
                    self.assertTrue(after is None or cue['end'] <= after['start'])

    def test_sentences_and_pauses_start_a_new_cue(self):
        words = [[0, 200, 'Раз.'], [300, 500, 'Два'], [600, 800, 'три'], [2500, 2700, 'четыре']]
        self.assertEqual([cue['rows'] for cue in captions.group(words, 'outline', False)], [[['Раз.']], [['Два', 'три']], [['четыре']]])

    def test_long_sentence_is_cut_evenly(self):
        cues = captions.group([[n * 300, n * 300 + 250, 'слово'] for n in range(16)], 'outline', False)   # 95 letters, 84 fit
        self.assertEqual([sum(map(len, cue['rows'])) for cue in cues], [8, 8])

    def test_clock_follows_the_voice(self):
        doc = document(row(10))
        doc['audio_tracks'][0].update(trim_in_ms=600, offset_ms=2000)
        cues = captions.resolve(doc, timeline(doc))
        self.assertEqual(cues[0]['start_ms'], 2000)              # the first words are trimmed off with the voice
        self.assertEqual(cues[0]['times'][2], 2000)
        for change in ({'asset_id': 'other'}, {'enabled': False}):
            other = copy.deepcopy(doc)
            other['audio_tracks'][0].update(change)
            self.assertEqual(captions.resolve(other, timeline(other)), [])

    def test_validation(self):
        good = document(row(3))['captions']
        self.assertEqual(captions.validate(good)['words'], row(3))
        self.assertIsNone(captions.validate(None))
        for change in ({'style': 'x'}, {'words': [[5, 1, 'а']]}, {'words': [[0, 9, '']]}, {'words': [[0, 9, 'а' * 61]]},
                       {'words': [[9, 10, 'а'], [1, 2, 'б']]}, {'words': [[0, float('nan'), 'а']]}, {'asset_id': None}):
            with self.assertRaises(DomainError):
                captions.validate({**good, **change})


class PictureTest(unittest.TestCase):
    def painted(self, frame=(1280, 720), titles=None, **look):
        from imagegen.components import cpu_render
        doc = document([[0, 900, 'Первое'], [1000, 1900, 'слово'], [2000, 2900, 'города']], **look)
        doc['export_settings'] = {'width': frame[0], 'height': frame[1]}
        clock = timeline(doc)
        token = cpu_render.set(True)
        try:
            plaques = TitleOverlay(titles, clock, frame) if titles else None
            overlay = captions.CaptionOverlay(doc, clock, frame, plaques)
            return [np.asarray(overlay.paint(Image.new('RGB', frame, '#406080'), ms)).astype(int) for ms in (100, 1100, 5000)]
        finally:
            cpu_render.reset(token)

    def box(self, image):
        ys, xs = np.nonzero(np.abs(image - image[0, 0]).max(axis=2) > 40)
        return xs.min(), ys.min(), xs.max(), ys.max()

    def test_every_look_stays_in_the_frame(self):
        for frame in ((1280, 720), (1920, 1080), (1080, 1920)):
            for style in captions.STYLES:
                for size in captions.SIZES:
                    image = self.painted(frame, style=style, size=size)[0]
                    left, top, right, bottom = self.box(image)
                    self.assertGreater(left, 0)
                    self.assertAlmostEqual(left + right, frame[0], delta=8)
                    self.assertLess(bottom, frame[1] * .96)
        first, second, silent = self.painted(style='accent')
        self.assertTrue((first != second).any())                 # another word is coloured
        self.assertEqual(silent.std(axis=(0, 1)).max(), 0)

    def test_a_plaque_lifts_the_subtitles(self):
        title = [{'id': 't', 'kind': 'place', 'text': 'Старый город', 'subtitle': 'Италия', 'start_ms': 0, 'duration_ms': 4000}]
        free, lifted = self.box(self.painted()[0]), self.box(self.painted(titles=title)[0])
        self.assertLess(lifted[3], free[1])
        self.assertEqual(self.box(self.painted(place='top', titles=title)[0]), self.box(self.painted(place='top')[0]))

    def test_srt_repeats_the_picture(self):
        doc = document([[0, 900, 'Раз.'], [1000, 1900, 'Два.']])
        doc['clips'] = [{'edit_clip_id': 'a', 'trim_in_ms': 0, 'trim_out_ms': 3000}]
        self.assertEqual(subtitles(doc), '1\n00:00:00,000 --> 00:00:01,000\nРаз.\n\n2\n00:00:01,000 --> 00:00:02,300\nДва.\n')


if __name__ == '__main__':
    unittest.main()
