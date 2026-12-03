#!/usr/bin/env python
"""Verify all modules import correctly."""
import sys

modules = [
    "src.config",
    "src.models",
    "src.database",
    "src.downloader",
    "src.scene_detector",
    "src.segmenter",
    "src.transcriber",
    "src.composer",
    "src.templates",
    "src.uploader",
    "src.pipeline",
]

print("Verifying imports...")
for mod in modules:
    try:
        __import__(mod)
        print(f"  OK: {mod}")
    except Exception as e:
        print(f"  FAILED: {mod} - {e}")
        sys.exit(1)

print("\nAll modules imported successfully!")