"""Independent machine verification of two_layer_final_current.json against acceptance contracts."""
import json
import sys
import hashlib
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')

ROOT_DIR = Path(__file__).resolve().parent.parent
json_path = ROOT_DIR / "artifacts" / "v3_long_scenario_acceptance" / "two_layer_final_current.json"
exp_path = ROOT_DIR / "artifacts" / "v3_long_scenario_acceptance" / "expectations.json"
story_path = ROOT_DIR / "artifacts" / "v3_long_scenario_acceptance" / "source_story.txt"
db_path = ROOT_DIR / "data" / "app.sqlite"

story_bytes = story_path.read_bytes()
story_text = story_bytes.decode('utf-8')
story_sha256 = hashlib.sha256(story_bytes).hexdigest().upper()

exp_bytes = exp_path.read_bytes()
expectations = json.loads(exp_bytes.decode('utf-8'))
exp_sha256 = hashlib.sha256(exp_bytes).hexdigest().upper()

json_bytes = json_path.read_bytes()
data = json.loads(json_bytes.decode('utf-8'))
json_sha256 = hashlib.sha256(json_bytes).hexdigest().upper()

db_sha256 = hashlib.sha256(db_path.read_bytes()).hexdigest().upper() if db_path.exists() else "NOT_FOUND"

print("=================================================================")
print("=== STORY ANALYZER V3 TWO-LAYER FINAL CURRENT RUN VERIFICATION ===")
print("=================================================================")

print(f"Scenario Length: {len(story_text)} chars, SHA-256: {story_sha256}")
print(f"Expectations SHA-256: {exp_sha256}")
print(f"Output JSON Size: {len(json_bytes)} bytes, SHA-256: {json_sha256}")
print(f"Database SHA-256: {db_sha256}")

discrepancies = []

# 1. General Contracts
print("\n--- 1. General Contracts ---")
status = data.get("status")
events_count = data.get("events")
pronouns_count = data.get("pronouns")
entity_groups_count = data.get("entity_groups")
qwen_calls = data.get("qwen_calls")
qwen_usage = data.get("qwen_usage", {})
invariant_errors = data.get("invariant_errors", [])

print(f"status: {status} (expected 'certified') [path: $.status]")
if status != "certified":
    discrepancies.append(f"General: status is '{status}', expected 'certified'")

print(f"events: {events_count} (expected 101) [path: $.events]")
if events_count != 101:
    discrepancies.append(f"General: events count is {events_count}, expected 101")

print(f"pronouns: {pronouns_count} (expected 20) [path: $.pronouns]")
if pronouns_count != 20:
    discrepancies.append(f"General: pronouns count is {pronouns_count}, expected 20")

print(f"entity_groups: {entity_groups_count} (expected 11) [path: $.entity_groups]")
if entity_groups_count != 11:
    discrepancies.append(f"General: entity_groups count is {entity_groups_count}, expected 11")

print(f"qwen_calls: {qwen_calls} [path: $.qwen_calls]")
if not isinstance(qwen_calls, int) or qwen_calls <= 0:
    discrepancies.append(f"General: qwen_calls is {qwen_calls}, expected > 0")

print(f"qwen_usage: {qwen_usage} [path: $.qwen_usage]")
if not qwen_usage or qwen_usage.get("total_tokens", 0) <= 0:
    discrepancies.append(f"General: qwen_usage total_tokens is {qwen_usage.get('total_tokens')}, expected > 0")

print(f"invariant_errors: {len(invariant_errors)} errors [path: $.invariant_errors]")
if invariant_errors:
    discrepancies.append(f"General: invariant_errors contains {len(invariant_errors)} errors: {invariant_errors}")

# 2. Participants / Characters Composition
print("\n--- 2. Character Composition (11 Expected) ---")
participants = data.get("participants", [])
print(f"Total participants found: {len(participants)} [path: $.participants]")

expected_physical = [
    "Вадим Рокотов", "Брагин", "Елисеев", "Полина",
    "Григорьев", "Левин", "Кузьма", "Савельев"
]
expected_non_physical = {
    "Орлов": "voice_only",
    "Вяземский": "deceased_mention",
    "фон Штейн": "depicted"
}

part_by_name = {p["name"]: p for p in participants}

for name in expected_physical:
    # Check if present under matching name
    match = next((p for p in participants if name.lower() in p["name"].lower() or p["name"].lower() in name.lower()), None)
    if match:
        mod = match.get("modality")
        print(f"  [OK] Physical: '{name}' -> found as '{match['name']}', modality='{mod}', aliases={match.get('aliases')}")
        if mod != "physical":
            discrepancies.append(f"Character '{name}': expected modality 'physical', got '{mod}'")
    else:
        print(f"  [MISSING] Physical: '{name}' NOT found in participants")
        discrepancies.append(f"Character: expected physical '{name}' missing from $.participants")

for name, exp_mod in expected_non_physical.items():
    match = next((p for p in participants if name.lower() in p["name"].lower() or p["name"].lower() in name.lower()), None)
    if match:
        mod = match.get("modality")
        status_ok = (mod == exp_mod)
        tag = "[OK]" if status_ok else "[MODALITY_MISMATCH]"
        print(f"  {tag} Non-physical: '{name}' -> found as '{match['name']}', modality='{mod}' (expected '{exp_mod}'), aliases={match.get('aliases')}")
        if not status_ok:
            discrepancies.append(f"Character '{name}': expected modality '{exp_mod}', got '{mod}'")
    else:
        print(f"  [MISSING] Non-physical: '{name}' NOT found in participants")
        discrepancies.append(f"Character: expected non-physical '{name}' missing from $.participants")

# Check forbidden false characters
forbidden_names = ["офицер", "механик", "коллега", "витязь", "капитан", "доктор", "сержант", "врач", "старик", "архивариус"]
for p in participants:
    pname_low = p["name"].lower().strip()
    if pname_low in forbidden_names:
        print(f"  [FORBIDDEN ENTITY] Found forbidden generic role entity: '{p['name']}'")
        discrepancies.append(f"Character: forbidden generic role entity '{p['name']}' created as separate participant")

# 3. Physical Locations
print("\n--- 3. Physical Locations ---")
locations = data.get("locations", [])
loc_evidence = data.get("physical_location_evidence", [])
loc_evidence_names = list(set([e.get("name") for e in loc_evidence]))
print(f"Found locations ({len(locations)}): {locations} [path: $.locations]")
print(f"Found location evidence ({len(loc_evidence_names)}): {loc_evidence_names} [path: $.physical_location_evidence]")

expected_locations = [
    "Кабинет", "Подземный узел связи", "Лаборатория госпиталя",
    "Старый архив", "Служебный тоннель", "Машинный зал плотины",
    "Смотровая площадка маяка"
]
for el in expected_locations:
    match_loc = next((l for l in locations if el.lower() in l.lower() or l.lower() in el.lower()), None)
    match_ev = next((e for e in loc_evidence if el.lower() in e.get("name", "").lower() or e.get("name", "").lower() in el.lower()), None)
    if match_loc or match_ev:
        found_in = f"$.locations ('{match_loc}')" if match_loc else f"$.physical_location_evidence ('{match_ev.get('name')}')"
        print(f"  [OK] Expected location '{el}' -> found in {found_in}")
    else:
        print(f"  [MISSING] Expected location '{el}' NOT found")
        discrepancies.append(f"Location: expected physical location '{el}' missing from $.locations and $.physical_location_evidence")

forbidden_loc_patterns = ["запасное русло", "запасного русла", "закрытой секции", "сосновый бор"]
for l in (locations + [e.get("name", "") for e in loc_evidence]):
    l_low = l.lower()
    for fl in forbidden_loc_patterns:
        if fl in l_low:
            print(f"  [FORBIDDEN LOCATION] Found forbidden/reported location: '{l}'")
            discrepancies.append(f"Location: forbidden location '{l}' found")

# 4. Critical Coreferences
print("\n--- 4. Critical Coreferences ---")
coreferences = data.get("coreferences", [])
print(f"Total coreferences checked: {len(coreferences)} [path: $.coreferences]")

# Case 1: "Он молча держал в руках журнал наблюдений..." (Ambiguous: Grigoriev & Levin)
c1 = next((c for c in coreferences if "журнал наблюдений" in c.get("event_text", "") and c.get("mention") == "Он"), None)
if c1:
    print(f"  Case 1 (Ambiguous: Grigoriev & Levin): mention='{c1.get('mention')}', status='{c1.get('status')}', resolved={c1.get('resolved_names')}, policy='{c1.get('visual_policy')}'")
    if c1.get("status") != "unresolved_safe" or c1.get("resolved_names"):
        discrepancies.append(f"Coreference Case 1: expected status 'unresolved_safe' and empty resolved_names, got status='{c1.get('status')}', resolved={c1.get('resolved_names')}")
    if c1.get("visual_policy") != "SAFE_NEUTRAL":
        discrepancies.append(f"Coreference Case 1: expected visual_policy 'SAFE_NEUTRAL', got '{c1.get('visual_policy')}'")
else:
    print("  [NOT FOUND] Coreference Case 1 not found in $.coreferences")
    discrepancies.append("Coreference: Case 1 (Grigoriev & Levin) missing from $.coreferences")

# Case 2: "Он тихо вздохнул и спрятал его в карман..." (Ambiguous: Saveliev & Eliseev)
c2 = next((c for c in coreferences if "спрятал его в карман" in c.get("event_text", "") and c.get("mention") == "Он"), None)
if c2:
    print(f"  Case 2 (Ambiguous: Saveliev & Eliseev): mention='{c2.get('mention')}', status='{c2.get('status')}', resolved={c2.get('resolved_names')}, policy='{c2.get('visual_policy')}'")
    if c2.get("status") != "unresolved_safe" or c2.get("resolved_names"):
        discrepancies.append(f"Coreference Case 2: expected status 'unresolved_safe' and empty resolved_names, got status='{c2.get('status')}', resolved={c2.get('resolved_names')}")
    if c2.get("visual_policy") != "SAFE_NEUTRAL":
        discrepancies.append(f"Coreference Case 2: expected visual_policy 'SAFE_NEUTRAL', got '{c2.get('visual_policy')}'")
else:
    print("  [NOT FOUND] Coreference Case 2 not found in $.coreferences")
    discrepancies.append("Coreference: Case 2 (Saveliev & Eliseev) missing from $.coreferences")

# Case 3 (Positive): "На его кожаной куртке ..." -> Eliseev
c3 = next((c for c in coreferences if "кожаной куртке" in c.get("event_text", "")), None)
if c3:
    print(f"  Case 3 (Positive: 'его' -> Eliseev): mention='{c3.get('mention')}', status='{c3.get('status')}', resolved={c3.get('resolved_names')}")
    resolved_str = " ".join(c3.get("resolved_names", [])).lower()
    if "елисеев" not in resolved_str and "елисей" not in resolved_str:
        discrepancies.append(f"Coreference Case 3: expected resolved to Eliseev, got {c3.get('resolved_names')}")
else:
    print("  [NOT FOUND] Coreference Case 3 not found in $.coreferences")
    discrepancies.append("Coreference: Case 3 ('его' -> Eliseev) missing from $.coreferences")

# Case 4 (Positive): "Ее пальцы ..." -> Polina
c4 = next((c for c in coreferences if "тумблеры" in c.get("event_text", "") or "пальцы" in c.get("event_text", "")), None)
if c4:
    print(f"  Case 4 (Positive: 'Ее' -> Polina): mention='{c4.get('mention')}', status='{c4.get('status')}', resolved={c4.get('resolved_names')}")
    resolved_str = " ".join(c4.get("resolved_names", [])).lower()
    if "полина" not in resolved_str:
        discrepancies.append(f"Coreference Case 4: expected resolved to Polina, got {c4.get('resolved_names')}")
else:
    print("  [NOT FOUND] Coreference Case 4 not found in $.coreferences")
    discrepancies.append("Coreference: Case 4 ('Ее' -> Polina) missing from $.coreferences")

# 5. Database Integrity Check
print("\n--- 5. Database Integrity ---")
import sqlite3
print(f"Actual database SHA-256:   {db_sha256}")

try:
    conn = sqlite3.connect(str(db_path))
    integrity = conn.execute("PRAGMA integrity_check;").fetchall()
    tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()]
    conn.close()
    print(f"PRAGMA integrity_check: {integrity}")
    print(f"Tables count: {len(tables)} tables ({', '.join(tables[:5])}...)")
    if integrity != [('ok',)]:
        discrepancies.append(f"Database Integrity: PRAGMA integrity_check failed with {integrity}")
except Exception as e:
    discrepancies.append(f"Database Integrity: SQLite connection failed: {e}")

print("\n=================================================================")
print("=== VERIFICATION SUMMARY ===")
print("=================================================================")
if discrepancies:
    print(f"VERDICT: FAIL ({len(discrepancies)} discrepancies found)")
    for i, d in enumerate(discrepancies, 1):
        print(f"  {i}. {d}")
else:
    print("VERDICT: PASS (All contracts strictly satisfied!)")
