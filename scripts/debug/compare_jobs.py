import sys, json
sys.stdout.reconfigure(encoding='utf-8')

with open(r'C:\Users\Administrator\AppData\Local\Google\Chrome\User Data\Default\Local Extension Settings\dhdgffkkebhmkfjojejmpbldmpobfkfo\000470.log', 'rb') as f:
    data = f.read()

# Let's find all "state.job" occurrences
import re
for m in re.finditer(rb'\"job\":\s*(\{.*?\})[,\}]', data):
    job_str = m.group(1).decode('utf-8', errors='ignore').replace(r'\"', '"').replace(r'\\', '\\')
    try:
        j = json.loads(job_str)
        if j and 'kind' in j:
            print("=== JOB ===")
            print("ID:", j.get('id'))
            print("Kind:", j.get('kind'))
            print("Model:", j.get('modelDisplayName'))
            print("Aspect:", j.get('aspectRatio'))
            print("Refs:", j.get('referenceImageMediaIds'))
            print("Profile:", j.get('requestProfile'))
            print("Prompt length:", len(j.get('prompt', '')))
            print("Prompt words:", len(j.get('prompt', '').split()))
    except Exception:
        pass
