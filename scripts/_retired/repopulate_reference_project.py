import sys
sys.path.insert(0, '.')
import json
import sqlite3
from unittest.mock import patch
from imagegen.service import Service
from imagegen.worker import Worker
from imagegen.providers import LlamaCppProvider
from imagegen.db import dump, uid, now

sys.stdout.reconfigure(encoding='utf-8')

service = Service('data')
proj_id = 'f06e2a6f-b368-453c-89c7-44a519955e98'
project = service.detail(proj_id)
if not project:
    print(f"Project {proj_id} not found!")
    sys.exit(1)

print(f"Found project: {project['id']} ({project['title']})")

with open('tests/fixtures/reference_story_http_responses.json', 'r', encoding='utf-8') as f:
    fixture_chunks = json.load(f)

req_idx = 0
def mock_http_post(url, payload=None):
    global req_idx
    if url == "/v1/chat/completions" and payload:
        chunk = fixture_chunks[req_idx % len(fixture_chunks)]
        req_idx += 1
        return {"choices": [{"message": {"content": json.dumps(chunk)}}]}
    return {"data": [{"id": "story-analyser"}]}

provider = LlamaCppProvider(base="http://localhost:8080")
with patch.object(provider.http, "json", side_effect=mock_http_post):
    analysis_result = provider.analyse(
        project=project,
        target=48,
    )

print(f"Analysis produced {len(analysis_result['scenes'])} scenes and {len(analysis_result['characters'])} characters.")

# Clear existing scenes, characters, locations, scene_revisions for this project
with service.db.transaction() as conn:
    scene_ids = [r[0] for r in conn.execute("SELECT id FROM scenes WHERE project_id=?", (proj_id,)).fetchall()]
    for s_id in scene_ids:
        conn.execute("DELETE FROM scene_revisions WHERE scene_id=?", (s_id,))
    conn.execute("DELETE FROM scenes WHERE project_id=?", (proj_id,))
    conn.execute("DELETE FROM characters WHERE project_id=?", (proj_id,))
    conn.execute("DELETE FROM locations WHERE project_id=?", (proj_id,))
    conn.execute("DELETE FROM props WHERE project_id=?", (proj_id,))

# Save analysis using worker
worker = Worker(service)
gen_id = uid()
generation = {
    "id": gen_id,
    "project_id": proj_id,
    "purpose": "analysis",
    "snapshot": dump({"project": project, "target": 48, "profile": service.settings()}),
    "cancel_requested": 0,
    "state": "preparing"
}
with service.db.transaction() as conn:
    conn.execute(
        "INSERT INTO generations(id,project_id,purpose,snapshot,seed,state,created_at) VALUES(?,?,?,?,?,'preparing',?)",
        (gen_id, proj_id, "analysis", generation["snapshot"], 12345, now())
    )

worker._save_analysis(generation, analysis_result, project['version'])
worker.finish(generation, 'succeeded', 'Analysis populated successfully.')

print("Project repopulated successfully in data/app.sqlite!")
