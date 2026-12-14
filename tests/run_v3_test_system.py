"""Entry point for the installer and focused FrameForge integration suites.

Usage:
    .\\.venv\\Scripts\\python.exe tests/run_v3_test_system.py hard
    .\\.venv\\Scripts\\python.exe tests/run_v3_test_system.py critical
    .\\.venv\\Scripts\\python.exe tests/run_v3_test_system.py regression
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path


TESTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = TESTS_DIR.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(TESTS_DIR))

SUITES = {
    "hard": [
        "test_animation_source_ready",
        "test_veo_animation",
        "test_generation_scene_wire",
        "test_channel_profiles",
    ],
    "critical": ["test_generation_scene_wire", "test_shared_nlp"],
    "regression": [
        "test_generation_scene_wire",
        "test_editorial_plans",
        "test_preflight_reference_names",
        "test_reference_casting_flow",
        "test_shared_nlp",
        "test_story_audit",
    ],
    "full": "discover",
}


def main() -> int:
    suite_name = sys.argv[1] if len(sys.argv) > 1 else "critical"
    if suite_name not in SUITES:
        print(f"Unknown suite {suite_name!r}. Choose: {', '.join(SUITES)}")
        return 2

    loader = unittest.defaultTestLoader
    if SUITES[suite_name] == "discover":
        suite = loader.discover(str(TESTS_DIR), pattern="test_*.py", top_level_dir=str(PROJECT_ROOT))
    else:
        suite = unittest.TestSuite()
        for module_name in SUITES[suite_name]:
            suite.addTests(loader.loadTestsFromName(module_name))

    result = unittest.TextTestRunner(verbosity=1 if suite_name in ("hard", "full") else 2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
