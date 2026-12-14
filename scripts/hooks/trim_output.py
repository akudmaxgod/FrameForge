"""PreToolUse hook: shorten long output of tests / ffmpeg runs.

Hook mode (stdin = hook JSON): if the command is a long-output run, rewrite it so the
full output goes to a log file and only a short summary is printed. The exit code of
the original command is preserved.

Filter mode: `trim_output.py --filter <logfile>` prints the summary.
"""
import json
import os
import re
import sys
import tempfile

LONG_RUN = re.compile(r'unittest|\bffmpeg\b|node\s+--test|pnpm\s+test|pytest', re.I)
MARKER = 'FF_TRIM'
KEEP = re.compile(r'FAIL|ERROR|Error|Traceback|^Ran \d+ tests|^OK|FAILED|Assertion|Exception|failed|\bfail\b|# (pass|fail)', re.I)
NOISE = re.compile(r'NativeCommandError|CategoryInfo|FullyQualifiedErrorId|^At line:|^\s*\+ ')
LOG = os.path.join(tempfile.gettempdir(), 'frameforge_last_output.txt')


def summarize(path):
    with open(path, 'rb') as f:
        raw = f.read()
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):  # PowerShell 5.1 writes UTF-16 with `*>`
        text = raw.decode('utf-16', errors='replace')
    else:
        text = raw.decode('utf-8-sig', errors='replace')
    lines = [l.rstrip() for l in text.splitlines() if not NOISE.search(l)]
    total = len(lines)
    if total <= 60:
        print('\n'.join(lines))
        return
    tail = lines[-25:]
    key = [l for l in lines[:-25] if KEEP.search(l)]
    seen, picked = set(), []
    for l in key:
        if l not in seen:
            seen.add(l)
            picked.append(l)
    omitted = len(picked) - 40
    picked = picked[:40]
    print(f'[вывод сокращён: {total} строк; полный лог: {path}]')
    print('\n'.join(picked))
    if omitted > 0:
        print(f'... ещё {omitted} строк с ошибками в полном логе')
    print('--- последние строки ---')
    print('\n'.join(tail))


def rewrite(data):
    tool = data.get('tool_name', '')
    cmd = (data.get('tool_input') or {}).get('command', '')
    if tool not in ('Bash', 'PowerShell') or not cmd or MARKER in cmd:
        return None
    if not LONG_RUN.search(cmd) or (data.get('tool_input') or {}).get('run_in_background'):
        return None
    py = sys.executable
    me = os.path.abspath(__file__)
    if tool == 'PowerShell':
        new = (f"& {{ {cmd}\n}} *> '{LOG}'; $ffCode = $LASTEXITCODE; "
               f"& '{py}' '{me}' --filter '{LOG}'; exit $ffCode # {MARKER}")
    else:
        new = (f"{{ {cmd}\n}} > '{LOG}' 2>&1; ffcode=$?; "
               f"'{py}' '{me}' --filter '{LOG}'; exit $ffcode # {MARKER}")
    updated = dict(data['tool_input'])
    updated['command'] = new
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                   'permissionDecision': 'allow',
                                   'updatedInput': updated}}


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--filter':
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        summarize(sys.argv[2])
        return
    try:
        data = json.load(sys.stdin)
        out = rewrite(data)
    except Exception:
        return  # never block a command because of the hook
    if out:
        print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    main()
