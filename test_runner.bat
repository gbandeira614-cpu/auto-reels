@echo off
python.exe -m pytest tests/test_downloader.py tests/test_scene_detector.py tests/test_composer.py -v --tb=short