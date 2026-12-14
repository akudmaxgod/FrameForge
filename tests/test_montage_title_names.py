import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from imagegen import montage_title_ai
from imagegen.editing import normalize
from imagegen.montage_titles import _specific, chapter_label, suggest


def answer(items):
    usage = SimpleNamespace(prompt_tokens=400, completion_tokens=200, prompt_cache_hit_tokens=0)
    choice = SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content=json.dumps({'items': items})))
    return SimpleNamespace(choices=[choice], usage=usage)


class ChapterTests(unittest.TestCase):
    def test_countdown_and_numbered_parts_are_recognised_in_any_niche(self):
        cases = {
            'Десятое место занимает Помпеи. Там много людей.': 'Место 10',
            'Итак, на девятом месте у нас Рим.': 'Место 9',
            'Место номер 8: Афины': 'Место 8',
            'Номер один в нашем списке — вулкан.': 'Номер 1',
            'Факт №3. Это важно.': 'Факт 3',
            'Пятая причина, почему так вышло.': 'Причина 5',
            'Двадцать пятое место в списке.': 'Место 25',
            'Глава вторая. Начало.': 'Глава 2',
            'Часть 2: Горы': 'Часть 2',
            'И вот место 7 — Вавилон': 'Место 7',
            'Шаг 4. Промойте рану.': 'Шаг 4',
        }
        for quote, label in cases.items():
            self.assertEqual((chapter_label(quote) or ('',))[0], label, quote)

    def test_ordinary_narration_is_not_taken_for_a_chapter(self):
        for quote in ('Это третье место, где мы побывали.', 'История двух городов началась давно.',
                      'Один из способов — подождать.', 'Он занял десятое место.', 'Семь причин это сделать.',
                      'Это место известно всем.', 'Мы пришли на 5 место в рейтинге.', 'Место нашей встречи изменили.'):
            self.assertIsNone(chapter_label(quote), quote)


class GroundingTests(unittest.TestCase):
    def name(self, **kw):
        return montage_title_ai._Name(**{'surface': 'Наполеона Бонапарта', 'text': 'Наполеон Бонапарт',
                                         'kind': 'person', 'role': '', **kw})

    def test_a_name_must_be_written_in_the_fragment_and_match_its_surface(self):
        quote = 'Армия Наполеона Бонапарта вошла в город.'
        ok = montage_title_ai.ground(self.name(), quote, _specific)
        self.assertEqual((ok['kind'], ok['text']), ('person', 'Наполеон Бонапарт'))
        self.assertIsNone(montage_title_ai.ground(self.name(surface='Кутузова', text='Михаил Кутузов'), quote, _specific))
        self.assertIsNone(montage_title_ai.ground(self.name(text='Людовик Четырнадцатый'), quote, _specific))
        self.assertIsNone(montage_title_ai.ground(self.name(text='город'), quote, _specific))

    def test_role_is_kept_only_when_the_fragment_says_it(self):
        quote = 'Французский император Наполеона Бонапарта вошёл в город.'
        self.assertEqual(montage_title_ai.ground(self.name(role='французский император'), quote, _specific)['subtitle'],
                         'Французский император')
        self.assertEqual(montage_title_ai.ground(self.name(role='великий полководец'), quote, _specific)['subtitle'], '')

    def test_batches_are_cached_and_a_failed_batch_is_skipped(self):
        fragments = {'a': 'Наполеон Бонапарт пришёл в Москву.', 'b': 'Тихий вечер.'}
        reply = answer([{'id': 1, 'names': [{'surface': 'Наполеон Бонапарт', 'text': 'Наполеон Бонапарт', 'kind': 'person'},
                                           {'surface': 'Москву', 'text': 'Москва', 'kind': 'place'}]},
                        {'id': 2, 'names': []}])
        sdk = Mock(); sdk.chat.completions.create.side_effect = [reply]
        with tempfile.TemporaryDirectory() as root:
            found, usage = montage_title_ai.extract(sdk, fragments, _specific, root=root)
            self.assertEqual([e['text'] for e in found['a']], ['Наполеон Бонапарт', 'Москва'])
            self.assertEqual(usage['requests'], 1)
            again = Mock(); again.chat.completions.create.side_effect = AssertionError('cache expected')
            found_again, usage_again = montage_title_ai.extract(again, fragments, _specific, root=root)
            self.assertEqual(found_again, found)
            self.assertEqual(usage_again['requests'], 0)
        broken = Mock(); broken.chat.completions.create.side_effect = RuntimeError('network')
        self.assertEqual(montage_title_ai.extract(broken, fragments, _specific)[0], {})


class SuggestTests(unittest.TestCase):
    def test_countdown_marks_and_unregistered_names_become_captions_without_losing_the_old_rules(self):
        quotes = ('Десятое место занимает Помпеи.', 'Там жил Гай Плиний Младший, римский писатель.',
                  'Девятое место принадлежит Геркулануму.')
        story = ' '.join(quotes)
        doc = {'clips': [], 'titles': [], 'timing_mode': 'voice_fit', 'voice_fit': {'audio_binding': 'voice', 'cues': []}}
        rows = []
        for index, source in enumerate(quotes):
            cid = str(index)
            start = story.index(source)
            rows.append({'id': cid, 'data': json.dumps({'source_quote': source, 'source_start': start,
                                                         'source_end': start + len(source)})})
            doc['clips'].append({'edit_clip_id': cid, 'scene_id': cid, 'trim_in_ms': 0, 'trim_out_ms': 8000})
            doc['voice_fit']['cues'].append({'clip_id': cid, 'quote': source, 'start_ms': index * 8000,
                                             'end_ms': (index + 1) * 8000})
        db = Mock(); db.all.side_effect = [rows, [], []]
        service = SimpleNamespace(db=db, project=lambda _: {'story': story}, root=None, settings=lambda: {},
                                  editing=SimpleNamespace(get=lambda _: {'revision': 3, 'document': doc, 'timeline': normalize(doc)}))
        reply = answer([{'id': 1, 'names': [{'surface': 'Помпеи', 'text': 'Помпеи', 'kind': 'place'}]},
                        {'id': 2, 'names': [{'surface': 'Гай Плиний Младший', 'text': 'Гай Плиний Младший',
                                              'kind': 'person', 'role': 'римский писатель'}]},
                        {'id': 3, 'names': [{'surface': 'Геркулануму', 'text': 'Геркуланум', 'kind': 'place'}]}])
        sdk = Mock(); sdk.chat.completions.create.side_effect = [reply]
        with patch('imagegen.montage_voice_fit.audio_binding', return_value='voice'), patch(
                'imagegen.material_search.ai_stock.api_key', return_value='k'), patch(
                'imagegen.material_search.ai_stock.make_sdk', return_value=sdk):
            result = suggest(service, 'fixture')
        titles = [(r['title']['kind'], r['title']['text'], r['title']['subtitle']) for r in result['suggestions']]
        self.assertIn(('documentary', 'Место 10', ''), titles)
        self.assertIn(('documentary', 'Место 9', ''), titles)
        self.assertIn(('person', 'Гай Плиний Младший', 'Римский писатель'), titles)
        self.assertIn(('place', 'Помпеи', ''), titles)
        # A chapter card never sits on top of a name card.
        spans = [(r['title']['clip_id'], r['start_ms'], r['start_ms'] + r['title']['duration_ms']) for r in result['suggestions']]
        chapters = [s for r, s in zip(result['suggestions'], spans) if r['title']['kind'] == 'documentary']
        names = [s for r, s in zip(result['suggestions'], spans) if r['title']['kind'] != 'documentary']
        for _, a, b in chapters:
            self.assertTrue(all(b <= x or y <= a for _, x, y in names))
        self.assertTrue(all('style' not in r['title'] for r in result['suggestions'] if r['title']['kind'] == 'documentary'))

    def test_without_a_key_chapters_still_work(self):
        quotes = ('Десятое место занимает Помпеи.',)
        story = quotes[0]
        doc = {'clips': [{'edit_clip_id': '0', 'scene_id': '0', 'trim_in_ms': 0, 'trim_out_ms': 8000}], 'titles': [],
               'timing_mode': 'voice_fit', 'voice_fit': {'audio_binding': 'voice', 'cues': [
                   {'clip_id': '0', 'quote': story, 'start_ms': 0, 'end_ms': 8000}]}}
        rows = [{'id': '0', 'data': json.dumps({'source_quote': story, 'source_start': 0, 'source_end': len(story)})}]
        db = Mock(); db.all.side_effect = [rows, [], []]
        service = SimpleNamespace(db=db, project=lambda _: {'story': story}, root=None,
                                  editing=SimpleNamespace(get=lambda _: {'revision': 1, 'document': doc, 'timeline': normalize(doc)}))
        with patch('imagegen.montage_voice_fit.audio_binding', return_value='voice'), patch(
                'imagegen.material_search.ai_stock.api_key', return_value=''):
            result = suggest(service, 'fixture')
        self.assertEqual([r['title']['text'] for r in result['suggestions']], ['Место 10'])


if __name__ == '__main__':
    unittest.main()
