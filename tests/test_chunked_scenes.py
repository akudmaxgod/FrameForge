import json
import tempfile
import unittest
from pathlib import Path

from imagegen.script_analysis.analyzer import Analyzer
from imagegen.script_analysis.cache import DiskCache
from imagegen.script_analysis.chunking import CHUNK_THRESHOLD, split_script
from imagegen.script_analysis.client import JsonClient, MAX_CHUNK_REQUESTS, is_chunk_phase
from imagegen.script_analysis.errors import AnalysisError, ResponseError
from imagegen.script_analysis.schemas import Breakdown, Registry
from imagegen.script_analysis.stats import Stats

REGISTRY = {
    "title": "t", "logline": "l", "genre": "g",
    "characters": [{"id": "ch_1", "name": "Анна", "aliases": [], "role": "protagonist", "description": "d", "arc": "a"}],
    "locations": [{"id": "loc_1", "name": "Порт", "int_ext": "EXT", "description": "d"},
                  {"id": "loc_2", "name": "Дом", "int_ext": "INT", "description": "d"}],
    "props": [],
}


def long_script(paragraphs=700):
    return "\n\n".join(f"Анна идёт по порту, абзац {i}. " + "Текст сцены. " * 8 for i in range(paragraphs))


class FakeClient:
    """Records requests; answers the registry once and one scene per fragment."""

    def __init__(self, fail_phase=None):
        self.calls = []
        self.fail_phase = fail_phase

    def ask_json(self, messages, schema, stats, *, phase, script_hash):
        self.calls.append((phase, messages))
        stats.requests += 1
        if phase == self.fail_phase:
            raise ResponseError("boom")
        if schema is Registry:
            return Registry.model_validate(REGISTRY)
        number = int(phase[1:])
        return Breakdown.model_validate({"scenes": [{
            "index": 0, "heading": "EXT. ПОРТ - ДЕНЬ", "location_id": "loc_1", "time_of_day": "день",
            "character_ids": ["ch_1"], "summary": f"Часть {number}", "mood": "тихо", "duration_sec": 10}]})


class SplitTests(unittest.TestCase):
    def test_pieces_cover_the_whole_text_in_order(self):
        text = long_script()
        chunks = split_script(text)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(text.split(), " ".join(chunks).split())

    def test_short_text_is_single_chunk(self):
        self.assertEqual(["abc"], split_script("abc"))

    def test_huge_single_paragraph_is_cut(self):
        text = "Слово. " * 30_000
        chunks = split_script(text)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(text.split(), " ".join(chunks).split())

    def test_chunk_count_is_bounded(self):
        self.assertLessEqual(len(split_script("Слово. " * 22_000)), 8)

    def test_phase_names(self):
        self.assertTrue(is_chunk_phase("B1") and is_chunk_phase("B12"))
        self.assertFalse(is_chunk_phase("B") or is_chunk_phase("C") or is_chunk_phase("Bx"))


class ChunkedAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = DiskCache(Path(self.tmp.name))

    def test_long_script_uses_fragments_and_reindexes(self):
        script = long_script()
        self.assertGreater(len(script), CHUNK_THRESHOLD)
        client = FakeClient()
        result = Analyzer(client, self.cache).analyze(script)
        phases = [p for p, _ in client.calls]
        self.assertEqual("A", phases[0])
        self.assertTrue(all(is_chunk_phase(p) for p in phases[1:]))
        self.assertEqual(len(phases) - 1, len(result.scenes))
        self.assertEqual(list(range(len(result.scenes))), [s.index for s in result.scenes])

    def test_fragment_request_is_compact_and_carries_context(self):
        client = FakeClient()
        Analyzer(client, self.cache).analyze(long_script())
        first, second = client.calls[1][1][1]["content"], client.calls[2][1][1]["content"]
        self.assertNotIn("Контекст предыдущих сцен", first)
        self.assertIn("Контекст предыдущих сцен", second)
        self.assertIn("Часть 1", second)
        self.assertNotIn('"description"', second)  # registry descriptions are not resent per fragment

    def test_short_script_keeps_two_requests(self):
        class Short(FakeClient):
            def ask_json(self, messages, schema, stats, *, phase, script_hash):
                if phase == "B":
                    stats.requests += 1
                    self.calls.append((phase, messages))
                    return Breakdown.model_validate({"scenes": [{
                        "index": 0, "heading": "h", "location_id": "loc_1", "time_of_day": "d",
                        "character_ids": ["ch_1"], "summary": "s", "mood": "m", "duration_sec": 5}]})
                return super().ask_json(messages, schema, stats, phase=phase, script_hash=script_hash)
        client = Short()
        Analyzer(client, self.cache).analyze("Анна идёт по порту.")
        self.assertEqual(["A", "B"], [p for p, _ in client.calls])

    def test_failure_keeps_finished_fragments_and_resume_skips_them(self):
        script = long_script()
        failing = FakeClient(fail_phase="B2")
        with self.assertRaises(Exception):
            Analyzer(failing, self.cache).analyze(script)
        resumed = FakeClient()
        result = Analyzer(resumed, self.cache).analyze(script, approve_retry=lambda phase, ctx: True)
        phases = [p for p, _ in resumed.calls]
        self.assertNotIn("A", phases)
        self.assertNotIn("B1", phases)
        self.assertIn("B2", phases)
        self.assertGreater(len(result.scenes), 1)


class ClientBudgetTests(unittest.TestCase):
    class Sdk:
        api_key = "k"
        max_retries = 0

        def close(self):
            pass

    def client(self):
        return JsonClient(self.Sdk(), failed_dir=Path(tempfile.gettempdir()) / "ff-failed-test")

    def test_fragment_phase_is_bounded_and_not_reusable(self):
        client = self.client()
        client._used_phases.add("B1")
        with self.assertRaises(ResponseError):
            client.ask_json([{"role": "user", "content": "x"}], Breakdown, Stats(), phase="B1", script_hash="h")
        client = self.client()
        client._chunk_requests_used = MAX_CHUNK_REQUESTS
        with self.assertRaises(ResponseError):
            client.ask_json([{"role": "user", "content": "x"}], Breakdown, Stats(), phase="B2", script_hash="h")

    def test_unknown_phase_still_rejected(self):
        with self.assertRaises(ResponseError):
            self.client().ask_json([{"role": "user", "content": "x"}], Breakdown, Stats(), phase="Z", script_hash="h")


if __name__ == "__main__":
    unittest.main()
