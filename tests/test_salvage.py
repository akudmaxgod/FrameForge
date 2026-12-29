import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Row

from imagegen.script_analysis.client import JsonClient
from imagegen.script_analysis.errors import ResponseError
from imagegen.script_analysis.frame_cast import Answer
from imagegen.script_analysis.salvage import frame_rows
from imagegen.script_analysis.stats import Stats


class SalvageTests(unittest.TestCase):
    def test_a_quotation_mark_inside_a_line_costs_nothing(self):
        raw = '{"f":[[1,[1]],[8,[1,5],"+"],[12,[]]],"a":[[1,"Он читает книгу "Лестница к солнцу" у окна"],[2,"Он встаёт"]],"o":[["лампа","медная"]],"b":[2],"l":[[8,5,"старик"]],"e":"США, 1998"}'
        with self.assertRaises(ValueError):
            json.loads(raw)
        self.assertEqual(frame_rows(raw), {'f': [[1, [1]], [8, [1, 5], '+'], [12, []]], 'a': [[1, 'Он читает книгу "Лестница к солнцу" у окна'], [2, 'Он встаёт']],
                                           'o': [['лампа', 'медная']], 'b': [2], 'l': [[8, 5, 'старик']], 'e': 'США, 1998'})

    def test_a_good_answer_reads_the_same(self):
        good = {'f': [[1, [1]], [4, [3, 4], 'p@2']], 'a': [[2, 'Смотрит на реку']], 'o': [], 'b': [], 'l': [], 'e': [[1, 'Африка, 1960-е'], [40, 'США']]}
        self.assertEqual(frame_rows(json.dumps(good, ensure_ascii=False)), good)

    def test_cut_off_in_the_lines_keeps_the_people_and_the_whole_lines(self):
        rows = frame_rows('{"f":[[1,[1]],[8,[2]]],"a":[[1,"Он сидит"],[2,"Он вста', cut_off=True)
        self.assertEqual((rows['f'], rows['a']), ([[1, [1]], [8, [2]]], [[1, 'Он сидит']]))

    def test_rows_about_single_frames_are_good_up_to_the_cut(self):
        from imagegen.script_analysis.frame_cast import Answer, WholeStory
        raw = '{"e":[[1,"Англия, 1960-е"],[9,"США, 1998 год"]],"f":[[2,[4]],[3,[1'
        self.assertEqual((frame_rows(raw)['e'], frame_rows(raw)['f']), ([[1, 'Англия, 1960-е'], [9, 'США, 1998 год']], [[2, [4]]]))
        self.assertTrue(WholeStory.single_frames); self.assertFalse(getattr(Answer, 'single_frames', False))

    def test_cut_off_among_the_people_or_unreadable_is_not_an_answer(self):
        self.assertIsNone(frame_rows('{"f":[[1,[1]],[8,[2', cut_off=True))
        for raw in ('', 'Извините, не могу.', '{"f":[]}'):
            self.assertIsNone(frame_rows(raw))


    def ask(self, raw, reason):
        reply = Row(choices=[Row(message=Row(content=raw), finish_reason=reason)],
                    usage={'prompt_tokens': 10, 'completion_tokens': 5, 'prompt_cache_hit_tokens': 0, 'prompt_cache_miss_tokens': 10})
        reply.usage = type('Usage', (), {**reply.usage, 'model_dump': lambda self, data=reply.usage: data})()
        sdk = Row(api_key='test', max_retries=0, chat=Row(completions=Row(create=lambda **_: reply)))
        with TemporaryDirectory() as root:
            return JsonClient(sdk=sdk, failed_dir=Path(root), frame_requests=1).ask_json(
                [{'role': 'user', 'content': 'x'}], Answer, Stats(), phase='D1', script_hash='x', output_tokens=100)

    def test_the_client_returns_the_good_rows(self):
        self.assertEqual(self.ask('{"f":[[1,[1]]],"a":[[1,"Знак "Стоп" на стене"]]}', 'stop').a, [[1, 'Знак "Стоп" на стене']])
        self.assertEqual(self.ask('{"f":[[1,[1]]],"a":[[1,"Он сидит"],[2,"Он', 'length').f, [[1, [1]]])
        for raw, reason in (('Извините.', 'stop'), ('{"f":[[1,[1]]],"a":[]}', 'content_filter'), ('{"f":[[1,[1]],[2', 'length')):
            with self.assertRaises(ResponseError):
                self.ask(raw, reason)


if __name__ == '__main__':
    unittest.main()
