#!/usr/bin/env python
"""Install remaining dependencies."""
import subprocess
import sys

deps = [
    "httpx",
    "tenacity",
    "yt-dlp",
    "rich",
    "pytz",
]

for dep in deps:
    print(f"Installing {dep}...")
    result = subprocess.run([sys.executable, "-m", "pip", "install", dep],
                          capture_output=True, text=True)
    if result.returncode == 0:
        print(f"  OK: {dep}")
    else:
        print(f"  FAILED: {dep}")
        print(f"  stderr: {result.stderr[:200]}")