"""Shared resource root for source runs and frozen desktop builds."""

import sys
import json
from pathlib import Path

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
RELEASE = json.loads((ROOT / "release.json").read_text(encoding="utf-8-sig"))
APP_NAME = RELEASE["app_name"]
APP_VERSION = RELEASE["app_version"]
