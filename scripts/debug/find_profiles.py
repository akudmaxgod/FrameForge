import sys, re
sys.stdout.reconfigure(encoding='utf-8')

with open(r'C:\Users\Administrator\AppData\Local\Google\Chrome\User Data\Default\Local Extension Settings\dhdgffkkebhmkfjojejmpbldmpobfkfo\000470.log', 'rb') as f:
    data = f.read()

profiles = set(re.findall(rb'scenes\|[^\\"]+', data))
for p in sorted(profiles):
    print(p.decode('utf-8', errors='ignore'))
