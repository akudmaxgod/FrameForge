import sys, json
sys.stdout.reconfigure(encoding='utf-8')

with open(r'C:\Users\Administrator\AppData\Local\Google\Chrome\User Data\Default\Local Extension Settings\dhdgffkkebhmkfjojejmpbldmpobfkfo\000470.log', 'rb') as f:
    data = f.read()

idx = 1930975
chunk = data[idx:idx+15000]
jstart = chunk.find(b':"o{')
raw_val = chunk[jstart+3:]
for end in range(len(raw_val), 0, -1):
    try:
        u = raw_val[:end].decode('utf-8').replace(r'\"', '"').replace(r'\\', '\\')
        obj = json.loads(u)
        print("Done:", obj.get('done'))
        print("Refs keys:", list(obj.get('refs', {}).keys()))
        print("Error:", obj.get('error'))
        print("Job:", obj.get('job'))
        print("SDK Failures:", obj.get('sdkFailures'))
        print("SDK Circuits:", obj.get('sdkCircuits'))
        break
    except Exception:
        pass
