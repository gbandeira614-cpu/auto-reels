#!/bin/bash
# Rode isso no terminal do Codespaces:
cd /workspaces/auto-reels
pip install yt-dlp faster-whisper moviepy scenedetect[opencv] opencv-python imagehash aiosqlite pyyaml pydantic pydantic-settings rich orjson aiofiles tenacity httpx pillow numpy scipy mediapipe
python -m src.pipeline process "https://www.youtube.com/watch?v=kVy8zSfuRc0" --config config_local.yaml --dry-run