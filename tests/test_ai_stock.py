import json
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from imagegen.material_search import ai_stock


def item(id, tags, kind="photo", provider="pixabay", duration_ms=0):
    return dict(provider=provider, external_id=str(id), canonical_source_id=f"{provider}:{kind}:{id}",
                media_type=kind, title=tags, description=tags, duration_ms=duration_ms,
                license_name="Pixabay Content License")


def reply(items, finish="stop"):
    usage = SimpleNamespace(prompt_tokens=1000, completion_tokens=500, prompt_cache_hit_tokens=0)
    choice = SimpleNamespace(finish_reason=finish, message=SimpleNamespace(content=json.dumps({"items": items})))
    return SimpleNamespace(choices=[choice], usage=usage)


def fake_sdk(*responses):
    sdk = Mock()
    sdk.chat.completions.create.side_effect = list(responses)
    return sdk


ROWS = [{"id": "a", "quote": "Купцы везли соль через пустыню", "duration_ms": 4000},
        {"id": "b", "quote": "Врач смотрит анализ под микроскопом", "duration_ms": 4000}]
PROJECT = {"title": "Любая тема", "story": "Любой сценарий"}


class TestQueries(unittest.TestCase):
    def test_queries_are_english_short_and_clean(self):
        self.assertEqual(ai_stock.clean_query("desert caravan, camels at sunset over dunes!"), "desert caravan camels at sunset")
        self.assertEqual(ai_stock.clean_query("пустыня"), "")
        self.assertEqual(ai_stock.clean_query(None), "")

    def test_score_rejects_avoid_words_and_short_videos(self):
        base = item(1, "desert caravan camels")
        self.assertGreater(ai_stock.score(base, "specific", "desert caravan", 0, 10, avoid=[], duration_ms=0), .9)
        self.assertEqual(ai_stock.score(base, "specific", "desert caravan", 0, 10, avoid=["camel"], duration_ms=0), 0.0)
        video = item(2, "desert caravan", kind="video", duration_ms=2000)
        self.assertEqual(ai_stock.score(video, "specific", "desert caravan", 0, 10, avoid=[], duration_ms=4000), 0.0)

    def test_specific_beats_mood_and_position_matters(self):
        a = ai_stock.score(item(1, "desert caravan"), "specific", "desert caravan", 0, 10, avoid=[], duration_ms=0)
        b = ai_stock.score(item(1, "desert caravan"), "mood", "desert caravan", 0, 10, avoid=[], duration_ms=0)
        c = ai_stock.score(item(1, "desert caravan"), "specific", "desert caravan", 9, 10, avoid=[], duration_ms=0)
        self.assertGreater(a, b)
        self.assertGreater(a, c)


class TestPlan(unittest.TestCase):
    ITEMS = [{"id": 1, "specific": "salt caravan desert", "related": "camels sand", "setting": "dunes", "mood": "sunset horizon",
              "media": "video", "avoid": ["cartoon"], "named": False},
             {"id": 2, "specific": "doctor microscope", "related": "blood sample", "setting": "laboratory", "mood": "",
              "media": "photo", "avoid": [], "named": False}]

    def test_one_request_builds_ladders_for_any_niche_and_costs_are_recorded(self):
        sdk = fake_sdk(reply(self.ITEMS))
        planned, usage, errors = ai_stock.plan_queries(sdk, ROWS, PROJECT)
        self.assertEqual(sdk.chat.completions.create.call_count, 1)
        self.assertEqual(errors, [])
        self.assertEqual([q for _, q in planned["a"]["levels"]], ["salt caravan desert", "camels sand", "dunes", "sunset horizon"])
        self.assertEqual([lvl for lvl, _ in planned["b"]["levels"]], ["specific", "related", "setting"])
        self.assertEqual((planned["a"]["media"], planned["a"]["avoid"]), ("video", ["cartoon"]))
        self.assertGreater(usage["cost_usd"], 0)
        self.assertEqual(usage["tokens_out"], 500)
        kwargs = sdk.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["extra_body"], {"thinking": {"type": "disabled"}})

    def test_same_fragments_are_served_from_cache_without_a_request(self):
        with tempfile.TemporaryDirectory() as root:
            first = fake_sdk(reply(self.ITEMS))
            ai_stock.plan_queries(first, ROWS, PROJECT, root=root)
            second = fake_sdk()
            planned, usage, _ = ai_stock.plan_queries(second, ROWS, PROJECT, root=root)
            second.chat.completions.create.assert_not_called()
            self.assertEqual(usage["cached_batches"], 1)
            self.assertIn("a", planned)

    def test_bad_answer_is_an_error_not_a_crash(self):
        bad = SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content="not json"))],
                              usage=None)
        planned, _, errors = ai_stock.plan_queries(fake_sdk(bad), ROWS, PROJECT)
        self.assertEqual(planned, {})
        self.assertEqual(len(errors), 1)
        truncated, _, errors = ai_stock.plan_queries(fake_sdk(reply(self.ITEMS, finish="length")), ROWS, PROJECT)
        self.assertEqual((truncated, len(errors)), ({}, 1))

    def test_long_scripts_use_bounded_batches(self):
        rows = [{"id": str(i), "quote": f"фрагмент {i}"} for i in range(95)]
        sdk = Mock()
        sdk.chat.completions.create.side_effect = lambda **kw: reply(
            [{"id": f["id"], "specific": f"thing {f['id']}"} for f in json.loads(kw["messages"][1]["content"])["fragments"]])
        planned, _, errors = ai_stock.plan_queries(sdk, rows, PROJECT)
        self.assertEqual(sdk.chat.completions.create.call_count, 4)
        self.assertEqual((len(planned), errors), (95, []))


class TestSearchLadder(unittest.TestCase):
    def meta(self):
        return {"a": {"levels": [("specific", "salt caravan"), ("related", "camels sand"), ("setting", "desert dunes"), ("mood", "sunset horizon")],
                      "media": "any", "named": False, "avoid": []},
                "b": {"levels": [("specific", "doctor microscope"), ("related", "blood sample"), ("setting", "laboratory")],
                      "media": "any", "named": False, "avoid": []}}

    def provider(self, table):
        provider = Mock()
        provider.search.side_effect = lambda query, filters, cancellation: {"items": table.get((query, filters["media_type"]), [])}
        return provider

    def test_ladder_searches_later_levels_only_for_fragments_that_lack_results(self):
        table = {("salt caravan", "photo"): [item(1, "salt caravan desert"), item(2, "caravan salt trade")],
                 ("doctor microscope", "photo"): [],
                 ("laboratory", "photo"): [item(10, "laboratory microscope"), item(11, "laboratory glass")]}
        provider = self.provider(table)
        rows = [dict(r) for r in ROWS]
        result, done, errors = ai_stock.collect({"pixabay": provider}, rows, self.meta(), threading.Event(), Mock())
        queries = {call.kwargs["query"] for call in provider.search.call_args_list}
        self.assertIn("laboratory", queries)           # fragment b fell back to the setting level
        self.assertNotIn("desert dunes", queries)      # fragment a was satisfied earlier
        self.assertNotIn("sunset horizon", queries)
        self.assertEqual({i["external_id"] for i in result["a"]}, {"1", "2"})
        self.assertEqual({i["ai_level"] for i in result["b"]}, {"setting"})
        self.assertEqual(errors, [])

    def test_files_without_the_query_words_are_never_offered(self):
        table = {("salt caravan", "photo"): [item(1, "beautiful sunset beach"), item(2, "salt lake"), item(3, "salt caravan trail")]}
        result, _, _ = ai_stock.collect({"pixabay": self.provider(table)}, [dict(r) for r in ROWS], self.meta(), threading.Event(), Mock())
        self.assertEqual({i["external_id"] for i in result["a"]}, {"3"})   # half a match ("salt lake") is not enough
        self.assertNotIn("1",{i["external_id"] for v in result.values() for i in v})

    def test_fragments_the_model_marked_as_not_needing_an_insert_are_not_searched(self):
        meta = self.meta()
        meta["b"]["insert"] = False
        table = {("salt caravan", "photo"): [item(1, "salt caravan camel")],
                 ("doctor microscope", "photo"): [item(5, "doctor microscope lab")]}
        provider = self.provider(table)
        result, _, _ = ai_stock.collect({"pixabay": provider}, [dict(r) for r in ROWS], meta, threading.Event(), Mock())
        queries = {call.kwargs["query"] for call in provider.search.call_args_list}
        self.assertNotIn("doctor microscope", queries)
        self.assertEqual(set(result), {"a"})

    def test_named_places_are_searched_in_both_sources_and_offer_one_of_each(self):
        meta = {"a": {"levels": [("specific", "Shisr ruins Oman"), ("related", "Ubar fortress")],
                      "media": "photo", "named": True, "avoid": []}}
        table = {("Shisr ruins Oman", "photo"): [item(1, "shisr ruins oman desert"), item(2, "oman ruins old fort")]}
        commons = Mock()
        commons.search.side_effect = lambda query, filters, cancellation: {"items": {
            "Shisr ruins Oman": [item(7, "File:Shisr archaeological site.jpg", provider="commons")]}.get(query, [])}
        provider = self.provider(table)
        result, _, _ = ai_stock.collect({"pixabay": provider, "commons": commons}, [dict(ROWS[0])], meta,
                                        threading.Event(), Mock())
        self.assertEqual({c.kwargs["query"] for c in commons.search.call_args_list}, {"Shisr ruins Oman", "Ubar fortress"})
        self.assertEqual({i["provider"] for i in result["a"]}, {"pixabay", "commons"})

    def test_vertical_and_square_videos_are_not_offered_for_a_full_frame_insert(self):
        wide = dict(item(1, "salt caravan desert", kind="video"), width=1920, height=1080)
        tall = dict(item(2, "salt caravan desert", kind="video"), width=1080, height=1920)
        square = dict(item(3, "salt caravan desert", kind="video"), width=1080, height=1080)
        photo = dict(item(4, "salt caravan desert"), width=1080, height=1920)   # photos go as a plate
        scores = [ai_stock.score(i, "specific", "salt caravan", 0, 4, avoid=[], duration_ms=0) for i in (wide, tall, square, photo)]
        self.assertGreater(scores[0], 0)
        self.assertEqual(scores[1:3], [0.0, 0.0])
        self.assertGreater(scores[3], 0)

    def test_one_shared_word_of_several_is_not_a_match(self):
        table = {("salt caravan", "photo"): [item(1, "caravan"), item(2, "salt caravan camel")]}
        result, _, _ = ai_stock.collect({"pixabay": self.provider(table)}, [dict(r) for r in ROWS], self.meta(), threading.Event(), Mock())
        self.assertEqual({i["external_id"] for i in result["a"]}, {"2"})

    def test_judge_keeps_only_what_the_model_approves_and_survives_a_failed_batch(self):
        chosen = {"a": [item(1, "golf ball hole"), item(2, "limestone cave")], "b": [item(3, "laboratory")]}
        verdict = json.dumps({"items": [{"id": "a", "keep": [2]}, {"id": "b", "keep": []}]})
        sdk = fake_sdk(SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=verdict))],
                                       usage=SimpleNamespace(prompt_tokens=100, completion_tokens=10, prompt_cache_hit_tokens=0)))
        kept, usage, failed = ai_stock.judge(sdk, [dict(r) for r in ROWS], PROJECT, chosen)
        self.assertEqual(({i["external_id"] for i in kept["a"]}, "b" in kept, failed), ({"2"}, False, 0))
        self.assertEqual(usage["tokens_in"], 100)
        broken = Mock(); broken.chat.completions.create.side_effect = RuntimeError("boom")
        kept, _, failed = ai_stock.judge(broken, [dict(r) for r in ROWS], PROJECT, chosen)
        self.assertEqual((len(kept["a"]), failed), (2, 1))   # on failure the word-filtered candidates stay

    def test_pictures_are_seen_and_the_wrong_ones_are_dropped(self):
        from PIL import Image
        from imagegen.material_search import picture_check
        from imagegen.style_study import look
        chosen = {"a": [dict(item(n, "salt caravan"), scenario_relevance=.9) for n in (1, 2, 3)], "b": [dict(item(4, "lab"), scenario_relevance=.6)]}
        answer = lambda *args, **kw: (args[3].model_validate({"pictures": {"1": {"fits": 0, "why": "мяч"}, "2": {"fits": 3, "why": "лаборатория"},
                                                                          "3": {"fits": 2, "why": "верблюды"}, "9": {"fits": 3}}}), .001)
        images = lambda found: None if found["external_id"] == "3" else Image.new("RGB", (320, 180))
        with patch.object(picture_check, "_small", images), patch.object(look, "ask_google", side_effect=answer) as asked:
            kept, cost, unseen = picture_check.check("k", "m", [dict(r) for r in ROWS], chosen, threading.Event())
        self.assertEqual((asked.call_count, cost, unseen), (1, .001, 1))
        self.assertEqual([i["external_id"] for i in kept["a"]], ["2", "3"])          # the unseen file stays after the seen one
        self.assertEqual(kept["b"][0]["picture_check"], {"fits": 3, "why": "лаборатория"})
        self.assertGreater(kept["b"][0]["scenario_relevance"], .9)
        with patch.object(picture_check, "_small", images), patch.object(look, "ask_google", side_effect=TimeoutError):
            kept, cost, unseen = picture_check.check("k", "m", [dict(r) for r in ROWS], chosen, threading.Event())
        self.assertEqual((len(kept["a"]), cost, unseen), (3, 0, 4))                  # no answer: nothing is lost

    def test_small_files_are_not_offered_and_bigger_ones_go_first(self):
        rate = lambda width: ai_stock.score(dict(item(1, "salt caravan"), width=width, height=width // 2), "specific", "salt caravan", 0, 4, avoid=[], duration_ms=0)
        self.assertEqual(rate(640), 0)
        self.assertLess(rate(1200), rate(1920))

    def test_a_busy_commons_is_repeated_and_never_remembered_as_empty(self):
        import tempfile
        from imagegen.domain import DomainError
        from imagegen.material_search.providers import commons
        from imagegen.service import Service
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            provider = commons.WikimediaCommonsProvider(Service(root))
            busy, good = b'{"error":{"code":"cirrussearch-too-busy-error"}}', b'{"query":{"pages":[]}}'
            opener = MagicMock(); reply = opener.open.return_value.__enter__.return_value.read
            with patch.object(commons, "BUSY_PAUSE", 0), patch.object(commons.urllib.request, "build_opener", return_value=opener):
                reply.side_effect = [busy] * 4
                with self.assertRaises(DomainError):
                    provider.search("salt")
                with self.assertRaises(DomainError):        # the next query of the job does not stand in the same queue
                    provider.search("caravan")
                self.assertEqual(reply.call_count, 4)
                provider.busy_until = 0
                reply.side_effect = [busy, good]
                self.assertEqual(provider.search("salt")["items"], [])
                self.assertEqual(reply.call_count, 6)

    def test_each_file_is_used_once_and_every_fragment_gets_its_best_first(self):
        same = item(1, "salt caravan doctor microscope")
        table = {("salt caravan", "photo"): [same], ("doctor microscope", "photo"): [same, item(2, "doctor microscope lab")]}
        result, _, _ = ai_stock.collect({"pixabay": self.provider(table)}, [dict(r) for r in ROWS], self.meta(), threading.Event(), Mock())
        ids = [i["external_id"] for v in result.values() for i in v]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("b", result)
        self.assertIn("a", result)

    def test_search_budget_and_cancellation(self):
        rows = [{"id": str(i), "quote": "x", "duration_ms": 0} for i in range(300)]
        meta = {r["id"]: {"levels": [("specific", f"query {r['id']} thing"), ("related", f"other {r['id']} thing")],
                          "media": "any", "named": False, "avoid": []} for r in rows}
        provider = self.provider({})
        ai_stock.collect({"pixabay": provider}, rows, meta, threading.Event(), Mock())
        self.assertLessEqual(provider.search.call_count, ai_stock.MAX_SEARCHES)
        stopped = threading.Event(); stopped.set()
        quiet = self.provider({})
        self.assertEqual(ai_stock.collect({"pixabay": quiet}, rows, meta, stopped, Mock())[0], {})

    def test_named_subjects_also_go_to_commons_and_errors_are_not_success(self):
        meta = {"a": {"levels": [("specific", "great zimbabwe ruins")], "media": "photo", "named": True, "avoid": []}}
        commons, pixabay = Mock(), Mock()
        commons.search.return_value = {"items": [item(5, "great zimbabwe ruins", provider="commons")]}
        pixabay.search.return_value = {"items": []}
        result, _, _ = ai_stock.collect({"pixabay": pixabay, "commons": commons}, [dict(ROWS[0], id="a")], meta, threading.Event(), Mock())
        commons.search.assert_called()
        self.assertEqual(result["a"][0]["provider"], "commons")
        broken = Mock(); broken.search.side_effect = RuntimeError("API unavailable")
        with self.assertRaisesRegex(RuntimeError, "API unavailable"):
            ai_stock.collect({"pixabay": broken}, [dict(ROWS[0], id="a")], meta, threading.Event(), Mock())


class TestJob(unittest.TestCase):
    def run_job(self, answer):
        from tests.test_material_search_core import TestMaterialSearchCore
        fixture = TestMaterialSearchCore(); fixture.setUp()
        fixture.conn.row_factory = lambda cursor, row: {d[0]: row[i] for i, d in enumerate(cursor.description)}
        ms = fixture.service
        plan = ms.create_plan("proj_123", options={"auto_scenario": True, "discovery_only": True, "review_candidates": True,
                                                  "ai_stock": True, "preferred_providers": ["pixabay"]})
        provider = Mock()
        provider.capabilities.return_value = {"auth_required": True, "auth_configured": True, "supports_batch": False}
        provider.search.return_value = {"items": [dict(item(1, "bison herd grassland"), rights_status="recorded_license")]}
        ms.jobs.providers["pixabay"] = provider
        with patch("imagegen.material_search.jobs.threading.Thread"):
            job = ms.start_job("proj_123", plan["plan_id"], ["pixabay"])
        rows = fixture.mock_db.all("SELECT * FROM material_search_requirements WHERE plan_id=?", (plan["plan_id"],))
        fixture.mock_service.root = None
        sdk = fake_sdk(answer) if answer is not None else None
        with patch("imagegen.material_search.pixabay_scenario.used_sources", return_value=set()), \
             patch("imagegen.material_search.ai_stock.api_key", return_value="k" if sdk else ""), \
             patch("imagegen.material_search.ai_stock.make_sdk", return_value=sdk):
            ms.jobs._run_job("proj_123", job["id"], plan["plan_id"], ["pixabay"], rows, threading.Event())
        return fixture, ms, job, provider, plan

    def test_job_plans_searches_and_stores_candidates_with_the_ai_query(self):
        rows_probe = None
        from tests.test_material_search_core import TestMaterialSearchCore
        probe = TestMaterialSearchCore(); probe.setUp()
        probe.conn.row_factory = lambda cursor, row: {d[0]: row[i] for i, d in enumerate(cursor.description)}
        count = len(probe.service.create_plan("proj_123", options={"auto_scenario": True, "discovery_only": True,
                                                                  "review_candidates": True, "ai_stock": True,
                                                                  "preferred_providers": ["pixabay"]})["requirements"])
        probe.conn.close()
        answer = reply([{"id": n, "specific": "bison herd", "related": "grassland", "media": "photo"} for n in range(1, count + 1)])
        fixture, ms, job, provider, plan = self.run_job(answer)
        status = ms.jobs.get_job_status("proj_123", job["id"])
        self.assertEqual(status["state"], "completed", status.get("error_message"))
        queries = {call.kwargs["query"] for call in provider.search.call_args_list}
        self.assertIn("bison herd", queries)
        candidates = ms.get_candidates("proj_123", job["id"])
        self.assertGreaterEqual(len(candidates), 1)
        self.assertTrue(any("bison herd" in " ".join(c["reasons"]) for c in candidates))
        stored = ms.get_plan("proj_123", plan["plan_id"])
        self.assertEqual(stored["options"]["ai_stock_usage"]["requests"], 1)
        from imagegen.material_search.shot_list import shot_list
        service = SimpleNamespace(material_search=ms, db=fixture.mock_db, project=lambda _: {"title": "Прерии"},
                                  editing=SimpleNamespace(get=lambda _: {"document": {"export_settings": {"width": 1080, "height": 1920}}}))
        every, missing = (shot_list(service, "proj_123", plan["plan_id"], everything) for everything in (True, False))
        self.assertEqual(every["places"], count)
        self.assertLess(missing["places"], count)
        for part in ("«Прерии»", "bison herd; grassland", "фото", "вертикальный"):
            self.assertIn(part, every["text"])
        fixture.conn.close()

    def test_without_a_working_ai_plan_the_previous_search_still_runs(self):
        fixture, ms, job, provider, plan = self.run_job(None)
        status = ms.jobs.get_job_status("proj_123", job["id"])
        self.assertEqual(status["state"], "completed", status.get("error_message"))
        self.assertIn("не задан ключ DeepSeek", status["current_step"])
        fixture.conn.close()


if __name__ == "__main__":
    unittest.main()
