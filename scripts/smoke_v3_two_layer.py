"""Run the independent local Qwen certification without sending text to a cloud API."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagegen.analyzer_v3.pipeline import StoryAnalyzerV3Pipeline
from imagegen.analyzer_v3.two_layer_audit import LocalQwenSemanticClient, TwoLayerSemanticAuditor
from imagegen.runtime import RuntimeManager


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("story", nargs="?", help="UTF-8 story file; uses a small built-in story when omitted")
    parser.add_argument("--latest-project", action="store_true", help="audit the newest story in data/app.sqlite locally")
    parser.add_argument("--url", help="use an already running local OpenAI-compatible server")
    parser.add_argument("--output", help="write the UTF-8 JSON result to this file")
    args = parser.parse_args()
    root = ROOT
    if args.latest_project:
        with sqlite3.connect(root / "data" / "app.sqlite") as connection:
            row = connection.execute("SELECT story FROM projects ORDER BY created_at DESC LIMIT 1").fetchone()
        if not row:
            raise RuntimeError("No project stories found")
        story = row[0]
    else:
        story = (
            Path(args.story).read_text(encoding="utf-8") if args.story else
            "Кузнец Мартин встретил королевского гонца в кузнице. "
            "Он принял свиток. Гонец поклонился и ушёл."
        )
    settings = json.loads((root / "data" / "settings.json").read_text(encoding="utf-8"))
    runtime = RuntimeManager(root)
    if args.url:
        settings["text_url"] = args.url
    else:
        runtime.ensure_text(settings)
    doc = StoryAnalyzerV3Pipeline().analyze_structural(story)
    client = LocalQwenSemanticClient(
        settings["text_url"], settings["text_model"], api_key=runtime.text_key
    )
    result = TwoLayerSemanticAuditor().run(doc, story, client)
    mention_map = {mention.mention_id: mention for mention in doc.mentions}
    entity_map = {entity.entity_id: entity for entity in doc.entities}
    event_map = {event.event_id: event for event in doc.events}
    output = json.dumps({
        "status": "certified",
        "events": result.events_checked,
        "pronouns": result.pronouns_checked,
        "entity_groups": result.entity_groups,
        "qwen_calls": result.local_calls,
        "qwen_usage": client.get_usage(),
        "participants": [{
            "name": entity.canonical_name,
            "aliases": entity.aliases,
            "modality": entity.modality.value,
            "recurring": entity.is_recurring,
        } for entity in doc.entities if entity.entity_type.value in {"person", "animal", "creature"}],
        "locations": sorted({
            value for value in doc.metadata.get("spatial_grounding", {}).get("event_locations", {}).values()
            if value
        }),
        "physical_location_evidence": [
            record for record in doc.metadata.get("spatial_grounding", {}).get("evidence", [])
            if record.get("kind") == "physical"
        ],
        "coreferences": [{
            "mention": mention_map[decision.mention_id].text,
            "event_text": event_map[decision.event_id].span.text if decision.event_id in event_map else "",
            "resolved_names": [entity_map[value].canonical_name for value in decision.resolved_entity_ids if value in entity_map],
            "status": decision.status.value,
            "visual_policy": decision.visual_policy.value,
        } for decision in doc.coreferences if decision.mention_id in mention_map],
        "invariant_errors": doc.validate_invariants(story),
    }, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
    else:
        print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
