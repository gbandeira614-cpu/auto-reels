#!/usr/bin/env python
"""Run all tests programmatically."""
import pytest
import sys

if __name__ == "__main__":
    # Run all test files
    sys.exit(pytest.main([
        "tests/test_downloader.py",
        "tests/test_scene_detector.py",
        "tests/test_composer.py",
        "-v", "--tb=short"
    ]))