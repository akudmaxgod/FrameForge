import sqlite3
import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

conn = sqlite3.connect('data/app.sqlite')
conn.row_factory = sqlite3.Row
proj = conn.execute("SELECT * FROM projects WHERE id='f06e2a6f-b368-453c-89c7-44a519955e98'").fetchone()
if not proj:
    print("Project not found")
    sys.exit(1)

print(f"Project ID: {proj['id']}")
print(f"Title: {proj['title']}")

scenes = conn.execute("""
    SELECT s.id, s.position, sr.data
    FROM scenes s
    JOIN scene_revisions sr ON s.id = sr.scene_id AND s.current_revision = sr.revision
    WHERE s.project_id = ?
    ORDER BY s.position
""", (proj['id'],)).fetchall()
print(f"Total scenes: {len(scenes)}")

characters = conn.execute("SELECT * FROM characters WHERE project_id=?", (proj['id'],)).fetchall()
print(f"Total characters: {len(characters)}")
for c in characters:
    print(f" - {c['name']}: {c['description']}")

locations = conn.execute("SELECT * FROM locations WHERE project_id=?", (proj['id'],)).fetchall()
print(f"Total locations: {len(locations)}")
for loc in locations:
    print(f" - {loc['name']}: {loc['description']}")

print("\n--- Key Scenes Inspection ---")
for sc_num in [4, 27, 35, 41, 44, 45, 46, 47, 48]:
    if sc_num <= len(scenes):
        s = scenes[sc_num - 1]
        data = json.loads(s['data'])
        print(f"\n[Scene {sc_num} (pos: {s['position']})]")
        print(f"  Location: {data.get('location')}")
        print(f"  Location Ref: {data.get('location_ref')}")
        print(f"  Characters: {data.get('characters')}")
        print(f"  Episodic people: {data.get('episodic_people')}")
        print(f"  Visible people count: {data.get('visible_people')}")
        print(f"  Source quote: {data.get('source_quote')}")
        print(f"  Shot: {data.get('shot')}")
