"""Validate the canonical Tampermonkey source without copying or rewriting it."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / "imagegen/static/frameforge-flow-v1.user.js"
VERSION = re.compile(r"^// @version\s+(\d+)\.(\d+)\.(\d+)\s*$", re.M)
RELEASE_URL = "http://127.0.0.1:8765/frameforge-flow-v1.user.js"


def read_version(path):
    content = path.read_text(encoding="utf-8-sig")
    match = VERSION.search(content)
    if not match:
        raise SystemExit(f"Missing version in {path}")
    return tuple(map(int, match.groups())), content


def main():
    version, content = read_version(RELEASE)
    integration = Path(__file__).resolve().parent
    duplicates = list(integration.glob("*.user.js"))
    if duplicates:
        raise SystemExit("Remove duplicate release entries from integrations/flow-v1")
    archives = sorted((integration / "legacy").glob("frameforge-flow-*.txt"))
    if any(version <= read_version(archive)[0] for archive in archives):
        raise SystemExit("Release must be newer than every archived version")
    for field in ("updateURL", "downloadURL"):
        if not re.search(rf"^// @{field}\s+{re.escape(RELEASE_URL)}\s*$", content, re.M):
            raise SystemExit(f"Unexpected {field} in the Tampermonkey release")
    print(f"{'.'.join(map(str, version))} {RELEASE}")


if __name__ == "__main__":
    main()
