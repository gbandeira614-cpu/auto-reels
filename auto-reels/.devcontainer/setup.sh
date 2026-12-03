#!/bin/bash
set -e
echo "Setting up Auto-Reels Pipeline in Codespaces..."
apt-get update && apt-get install -y ffmpeg libsm6 libxext6 libxrender-dev libglib2.0-0 libgl1-mesa-glx git curl wget fonts-dejavu-core 2>/dev/null | tail -5
pip install --upgrade pip setuptools wheel
pip install yt-dlp faster-whisper moviepy scenedetect[opencv] opencv-python imagehash aiosqlite pyyaml pydantic pydantic-settings rich orjson aiofiles tenacity httpx pillow numpy scipy 2>/dev/null | tail -5
mkdir -p /workspaces/auto-reels/work /workspaces/auto-reels/output /workspaces/auto-reels/.cache
cat > /workspaces/auto-reels/config_local.yaml << 'EOF'
download:
  quality: "best[height<=480]"
  format: "mp4"
  concurrent_fragments: 4
  retries: 3
  retry_sleep: 2
  throttle_rate: "0"
  write_metadata: true
  write_thumbnail: false
  cookies_file: null
  cookies_from_browser: null
scene_detection:
  visual:
    detector: "content"
    threshold: 27.0
    min_scene_len: 1.5
    min_delta_hsv: 15.0
  audio:
    enabled: true
    silence_threshold: -35
    silence_duration: 1.0
    peak_threshold: -10
    window_size: 0.5
  merge:
    max_gap: 3.0
    min_segment_duration: 15
    max_segment_duration: 90
    target_duration: 45
segmenter:
  max_highlights_per_live: 5
  min_score_threshold: 25.0
  weights:
    duration: 1.0
    audio_peak: 1.5
    action: 1.2
    keywords: 1.0
    novelty: 0.8
    speech: 0.5
transcription:
  model: "tiny"
  device: "cpu"
  compute_type: "int8"
  language: "pt"
  beam_size: 1
  best_of: 1
  word_timestamps: true
  vad_filter: true
  vad_parameters:
    min_silence_duration_ms: 500
    min_speech_duration_ms: 250
composition:
  output:
    resolution: "1080x1920"
    fps: 30
    codec: "libx264"
    preset: "veryfast"
    crf: 26
    audio_codec: "aac"
    audio_bitrate: "128k"
    pixel_format: "yuv420p"
  face_tracking:
    enabled: false
  auto_zoom:
    enabled: false
  subtitles:
    enabled: true
    style: "simple"
    font: "DejaVuSans-Bold"
    font_size: 60
    font_color: "#FFFFFF"
    outline_color: "#000000"
    outline_width: 2
    position: "bottom-center"
    margin_bottom: 150
  emojis:
    enabled: false
  templates:
    intro:
      enabled: true
      duration: 2.0
      animation: "fade"
    outro:
      enabled: true
      duration: 1.5
      animation: "fade"
  branding:
    watermark:
      enabled: true
      text: "@auto_reels"
      position: "top-right"
      opacity: 0.5
      font_size: 28
paths:
  work_dir: "/workspaces/auto-reels/work"
  output_dir: "/workspaces/auto-reels/output"
  db_path: "/workspaces/auto-reels/queue.db"
  fonts_dir: "/usr/share/fonts/truetype/dejavu"
  templates_dir: "/workspaces/auto-reels/templates"
hardware:
  ffmpeg_threads: 4
  whisper_threads: 4
  opencv_threads: 4
queue:
  max_concurrent_jobs: 1
  retry_attempts: 2
  retry_delay: 60
  job_timeout: 7200
upload:
  gdrive_remote: null
  gdrive_folder: "AutoReels"
  youtube_shorts:
    enabled: false
    client_secrets_file: null
    token_file: null
logging:
  level: "INFO"
  format: "json"
  file: "/workspaces/auto-reels/pipeline.log"
EOF
echo "Setup complete! Run: python -m src.pipeline process \"URL\" --config config_local.yaml --dry-run"