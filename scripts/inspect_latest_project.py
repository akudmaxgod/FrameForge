import sqlite3
import json
import sys

sys.stdout.reconfigure(encoding='utf-8')
conn = sqlite3.connect('data/app.sqlite')
conn.row_factory = sqlite3.Row

p = conn.execute('SELECT * FROM projects ORDER BY created_at DESC LIMIT 1').fetchone()
if not p:
    print('No projects found')
    sys.exit(0)

print(f"TITLE: {p['title']}")
print(f"METADATA: {p['analysis_metadata']}")
print(f"CAST_BIBLE: {p['cast_bible']}")
print("\n=== STORY TEXT ===")
print(p['story'])

print("\n=== CHARACTERS IN DB ===")
chars = conn.execute('SELECT * FROM characters WHERE project_id=?', (p['id'],)).fetchall()
for c in chars:
    print(f"- ID: {c['id']}, Name: {c['name']!r}, Canonical: {c['canonical_name']!r}, Role: {c['role']!r}")
    print(f"  Aliases: {c['aliases']}")
    print(f"  Description: {c['description']}")
    print(f"  Evidence: {c['evidence']}")

print(f"\n=== SCENES IN DB ({conn.execute('SELECT COUNT(*) FROM scenes WHERE project_id=?', (p['id'],)).fetchone()[0]} scenes) ===")
scenes = conn.execute('SELECT * FROM scenes WHERE project_id=? ORDER BY rowid', (p['id'],)).fetchall()
for i, s in enumerate(scenes):
    print(f"Scene #{i+1} (ID: {s['id']}):")
    print(f"  Text: {s['text_fragment']}")
    print(f"  Prompt: {s['prompt']}")
    print(f"  Narrative: {s['narrative_actions']}")
    print(f"  Camera: {s['camera_shot']}, Angle: {s['camera_angle']}")
    print()
