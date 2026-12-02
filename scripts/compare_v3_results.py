"""Automated comparison of V3 analysis results against expectations."""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')

artifacts_dir = Path(__file__).resolve().parent.parent / 'artifacts' / 'v3_long_scenario_acceptance'
exp = json.loads((artifacts_dir / 'expectations.json').read_text(encoding='utf-8'))
proj = json.loads((artifacts_dir / 'project_result.json').read_text(encoding='utf-8'))
gen = json.loads((artifacts_dir / 'generation.json').read_text(encoding='utf-8'))
doc_ir = json.loads((artifacts_dir / 'document_ir.json').read_text(encoding='utf-8')) if (artifacts_dir / 'document_ir.json').exists() else {}
plan = json.loads((artifacts_dir / 'visual_event_plan.json').read_text(encoding='utf-8')) if (artifacts_dir / 'visual_event_plan.json').exists() else {}

print('=== 1. SUMMARY METRICS ===')
print('Project ID:', proj.get('id'))
print('Generation ID:', gen.get('id'))
print('Generation State:', gen.get('state'))
print('Generation Error:', gen.get('error'))
print('DocumentIR Entities count:', len(doc_ir.get('entities', [])))
print('DocumentIR Events count:', len(doc_ir.get('events', [])))
print('DocumentIR Mentions count:', len(doc_ir.get('mentions', [])))
print('DocumentIR Coreferences count:', len(doc_ir.get('coreferences', [])))
print('VisualEventPlan Selected Events count:', len(plan.get('selected_event_ids', [])))
print('Project Scenes count:', len(proj.get('scenes', [])))
print('Project Characters count:', len(proj.get('characters', [])))
print('Project Locations count:', len(proj.get('locations', [])))

print('\n=== 2. CHARACTERS IN PROJECT ===')
for c in proj.get('characters', []):
    name = c['name']
    role = c.get('role')
    aliases = c.get('aliases')
    ev_count = len(c.get('evidence', []))
    print(f"- Name: {name}, Role: {role}, Aliases: {aliases}, Evidence count: {ev_count}")

print('\n=== 3. LOCATIONS IN PROJECT ===')
for l in proj.get('locations', []):
    print(f"- Name: {l['name']}: {l.get('description')}")

print('\n=== 4. SCENES IN PROJECT ===')
for idx, s in enumerate(proj.get('scenes', []), 1):
    sd = s.get('data', {})
    beat = sd.get('beat')
    loc = sd.get('location')
    chars = sd.get('characters')
    quote = sd.get('source_quote', '')[:60]
    print(f"Scene {idx} (pos {s.get('position')}): Beat='{beat}', Location='{loc}', Chars={chars}, Quote='{quote}...'")

print('\n=== 5. DOCUMENT_IR ENTITIES ===')
for e in doc_ir.get('entities', []):
    eid = e.get('entity_id')
    cname = e.get('canonical_name')
    etype = e.get('entity_type')
    mod = e.get('modality')
    aliases = e.get('aliases')
    print(f"- {eid}: '{cname}' (type={etype}, modality={mod}, aliases={aliases})")

print('\n=== 6. DOCUMENT_IR COREFERENCES ===')
for cr in doc_ir.get('coreferences', []):
    mid = cr.get('mention_id')
    status = cr.get('status')
    resolved = cr.get('resolved_entity_ids')
    conf = cr.get('confidence')
    # find mention text
    m_text = next((m['text'] for m in doc_ir.get('mentions', []) if m['mention_id'] == mid), mid)
    print(f"- Mention {mid} ('{m_text}'): status={status}, resolved={resolved}, conf={conf}")
