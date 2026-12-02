import sys, re
sys.stdout.reconfigure(encoding='utf-8')

with open(r'C:\Users\Administrator\AppData\Local\Google\Chrome\User Data\Default\Local Extension Settings\dhdgffkkebhmkfjojejmpbldmpobfkfo\000470.log', 'rb') as f:
    data = f.read()

pattern = re.compile(rb'\"sdkFailures\":\s*\{([^}]+)\}')
matches = pattern.findall(data)
for m in set(matches):
    print(m.decode('utf-8', errors='ignore'))
