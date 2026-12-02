import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from pydantic import ValidationError

from imagegen.script_analysis.analyzer import Analyzer
from imagegen.script_analysis.cache import DiskCache, atomic_json, script_key
from imagegen.script_analysis.schemas import Breakdown, Registry


LEGACY_VERSION = "eb9b0ce97ba0499172dddc399da8a14e1d098b46cab39a36e0b8f6cb91566add"
STORY = "Мария подходит к старой пристани."


def provider_registry():
    return {
        "title": "Пристань", "logline": STORY, "genre": "История",
        "characters": [{
            "id": "ch_1", "name": "Мария", "aliases": [], "role": "protagonist",
            "description": "Путешественница.", "arc": "Доходит до пристани.",
            "entity_type": "human", "identity_scope": "individual",
        }],
        "locations": [{
            "id": "loc_1", "name": "Старая пристань", "description": "Деревянный настил.",
            "int_ext": "EXT", "entity_type": "object", "identity_scope": "individual",
        }],
        "props": [],
    }


class DeepSeekRegistryTests(unittest.TestCase):
    def test_character_metadata_on_location_is_accepted_but_not_serialized(self):
        registry = Registry.model_validate(provider_registry())
        payload = json.loads(registry.model_dump_json())
        self.assertEqual(payload["locations"], [{
            "id": "loc_1", "name": "Старая пристань", "description": "Деревянный настил.", "int_ext": "EXT",
        }])
        self.assertEqual(payload["characters"][0]["entity_type"], "human")

    def test_location_validation_stays_strict(self):
        for wrong in ({"entity_type": []}, {"extra_field": "value"}, {"int_ext": "UNKNOWN"}):
            with self.subTest(wrong=wrong), self.assertRaises(ValidationError):
                raw = provider_registry()
                raw["locations"][0].update(wrong)
                Registry.model_validate(raw)

    def test_recovered_legacy_checkpoint_starts_only_pass_b(self):
        result = Breakdown.model_validate({"scenes": [{
            "index": 0, "heading": "EXT. ПРИСТАНЬ - ДЕНЬ", "location_id": "loc_1",
            "time_of_day": "день", "character_ids": ["ch_1"], "summary": STORY, "mood": "уверенность",
            "duration_sec": 3,
        }]})
        client = Mock()
        client.ask_json.return_value = result
        approve = Mock()
        with tempfile.TemporaryDirectory() as directory:
            cache = DiskCache(Path(directory))
            key = script_key(STORY)
            atomic_json(cache.directory / (key + ".checkpoint.json"), {
                "version": LEGACY_VERSION, "pending": None,
                "registry": Registry.model_validate(provider_registry()).model_dump(),
            })
            analyzer = Analyzer(client=client, cache=cache)
            self.assertEqual(analyzer.analyze(STORY, approve_retry=approve).scenes[0].location_id, "loc_1")
            self.assertEqual(analyzer.analyze(STORY, cache_only=True).scenes[0].location_id, "loc_1")
        client.ask_json.assert_called_once()
        approve.assert_not_called()
        args, kwargs = client.ask_json.call_args
        self.assertEqual(kwargs["phase"], "B")
        self.assertNotIn("identity_scope", json.loads(args[0][2]["content"])["locations"][0])

