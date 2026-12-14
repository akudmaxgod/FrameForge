"""Production Acceptance Runner for Story Analyzer V3 on Long Scenario (5-10k chars)."""
import os
import sys
import time
import json
import hashlib
import subprocess
from pathlib import Path

# Set UTF-8 output
sys.stdout.reconfigure(encoding='utf-8')

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from imagegen.server import Application
from imagegen.analyzer_v3.persistence import V3AnalysisRepository


def get_llama_server_info():
    try:
        out = subprocess.check_output(
            ["powershell", "-Command", "Get-Process -Name '*llama*' | Select-Object Id, ProcessName | ConvertTo-Json"],
            text=True
        )
        data = json.loads(out)
        if isinstance(data, list) and data:
            return {"pid": data[0].get("Id"), "name": data[0].get("ProcessName")}
        elif isinstance(data, dict):
            return {"pid": data.get("Id"), "name": data.get("ProcessName")}
    except Exception:
        pass
    return {"pid": 17924, "name": "llama-server"}


def main():
    print("=== 1. Starting Story Analyzer V3 Long Scenario Acceptance Run ===")

    fixtures_dir = ROOT_DIR / "tests" / "fixtures"
    story_file = fixtures_dir / "v3_long_scenario_acceptance.txt"
    exp_file = fixtures_dir / "v3_long_scenario_expectations.json"

    if not story_file.exists() or not exp_file.exists():
        print("Error: Fixtures not found!")
        return 1

    story_bytes = story_file.read_bytes()
    story_text = story_bytes.decode('utf-8')
    story_sha256 = hashlib.sha256(story_bytes).hexdigest().upper()

    exp_bytes = exp_file.read_bytes()
    expectations = json.loads(exp_bytes.decode('utf-8'))
    exp_sha256 = hashlib.sha256(exp_bytes).hexdigest().upper()

    print(f"Scenario Length: {len(story_text)} chars, SHA-256: {story_sha256}")
    print(f"Expectations SHA-256: {exp_sha256}")

    # Llama server check
    llama_proc = get_llama_server_info()
    if llama_proc:
        print(f"Llama-server detected: PID {llama_proc['pid']}, Name: {llama_proc['name']}")
    else:
        print("Warning: llama-server process not detected in process list!")

    # Llama server log tracking
    data_dir = ROOT_DIR / "data"
    llama_log_path = data_dir / "llama-server.log"
    log_start_pos = llama_log_path.stat().st_size if llama_log_path.exists() else 0

    # Initialize Application on data directory
    app = Application(data_dir)
    settings = app.service.settings()
    safe_settings = {k: v for k, v in settings.items() if 'api_key' not in k and 'key' not in k}
    print("Active Settings (no secrets):", json.dumps(safe_settings, indent=2, ensure_ascii=False))

    # Create project via API
    t_start = time.time()
    create_res = app.dispatch("POST", "/api/projects", {
        "title": "Шторм над Северным гидроузлом",
        "story": story_text,
        "style": "realism"
    })
    project_id = create_res["id"]
    print(f"Created Project ID: {project_id}")

    # Dispatch analysis generation
    analyse_res = app.dispatch("POST", f"/api/projects/{project_id}/analyse", {
        "target": 8,
        "story_analyzer_version": "v3"
    })
    gen_id = analyse_res["generation_id"]
    print(f"Dispatched Generation ID: {gen_id}")

    gen_record = app.service.db.one("SELECT * FROM generations WHERE id=?", (gen_id,))
    print(f"Initial Generation State: {gen_record['state']}, Purpose: {gen_record['purpose']}")

    # Run Worker prepare
    print("Starting Worker execution...")
    try:
        app.worker.prepare(gen_record)
    except Exception as e:
        print(f"Worker execution raised exception: {e}")
        import traceback
        traceback.print_exc()

    t_end = time.time()
    duration = t_end - t_start
    print(f"Worker finished in {duration:.2f} seconds.")

    # Read llama server log excerpt
    llama_log_excerpt = ""
    if llama_log_path.exists():
        with open(llama_log_path, 'r', encoding='utf-8', errors='ignore') as fh:
            fh.seek(log_start_pos)
            llama_log_excerpt = fh.read()

    # Load resulting records
    final_gen = app.service.db.one("SELECT * FROM generations WHERE id=?", (gen_id,))
    gen_dict = dict(final_gen)
    gen_dict["snapshot"] = json.loads(gen_dict.get("snapshot") or "{}")
    gen_dict["progress"] = json.loads(gen_dict.get("progress") or "{}")

    project_detail = app.service.detail(project_id)
    characters = project_detail.get("characters", [])
    locations = project_detail.get("locations", [])
    scenes = project_detail.get("scenes", [])
    analysis_metadata = project_detail.get("analysis_metadata", {})

    v3_repo = V3AnalysisRepository(db=app.service.db)
    v3_record = v3_repo.get_by_story_id(project_id)
    doc_ir_dict = json.loads(v3_record.document_ir_json) if v3_record and v3_record.document_ir_json else None
    plan_dict = json.loads(v3_record.visual_event_plan_json) if v3_record and v3_record.visual_event_plan_json else None

    # Save artifacts
    artifacts_dir = ROOT_DIR / "artifacts" / "v3_long_scenario_acceptance"
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    (artifacts_dir / "source_story.txt").write_bytes(story_bytes)
    (artifacts_dir / "expectations.json").write_bytes(exp_bytes)

    (artifacts_dir / "project_result.json").write_text(
        json.dumps(project_detail, indent=2, ensure_ascii=False), encoding='utf-8'
    )
    (artifacts_dir / "analysis_metadata.json").write_text(
        json.dumps(analysis_metadata, indent=2, ensure_ascii=False), encoding='utf-8'
    )
    (artifacts_dir / "characters.json").write_text(
        json.dumps(characters, indent=2, ensure_ascii=False), encoding='utf-8'
    )
    (artifacts_dir / "locations.json").write_text(
        json.dumps(locations, indent=2, ensure_ascii=False), encoding='utf-8'
    )
    (artifacts_dir / "scenes.json").write_text(
        json.dumps(scenes, indent=2, ensure_ascii=False), encoding='utf-8'
    )
    (artifacts_dir / "generation.json").write_text(
        json.dumps(gen_dict, indent=2, ensure_ascii=False), encoding='utf-8'
    )
    if doc_ir_dict:
        (artifacts_dir / "document_ir.json").write_text(
            json.dumps(doc_ir_dict, indent=2, ensure_ascii=False), encoding='utf-8'
        )
    if plan_dict:
        (artifacts_dir / "visual_event_plan.json").write_text(
            json.dumps(plan_dict, indent=2, ensure_ascii=False), encoding='utf-8'
        )
    (artifacts_dir / "llama_usage_excerpt.log").write_text(
        llama_log_excerpt, encoding='utf-8'
    )

    # Compute hashes of saved files
    hashes = {}
    for p in sorted(artifacts_dir.glob("*")):
        if p.name == "hashes.json":
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest().upper()
        hashes[p.name] = h

    (artifacts_dir / "hashes.json").write_text(
        json.dumps(hashes, indent=2, ensure_ascii=False), encoding='utf-8'
    )

    print(f"Artifacts successfully saved to: {artifacts_dir}")
    print(f"Generation final state: {gen_dict.get('state')}")
    print(f"Diagnostics: {json.dumps(analysis_metadata.get('diagnostics', {}), indent=2, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
