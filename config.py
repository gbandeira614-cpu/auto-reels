"""
Configuration management for Auto-Reels Pipeline.
Loads config.yaml with environment variable overrides and validation.
"""

import os
from pathlib import Path
from typing import Any, Dict, Optional
from functools import lru_cache

import yaml
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# ============================================================
# Pydantic Models for Config Sections
# ============================================================

class AppConfig(BaseModel):
    name: str = "auto-reels"
    version: str = "1.0.0"
    log_level: str = "INFO"
    timezone: str = "America/Sao_Paulo"


class PathsConfig(BaseModel):
    work_dir: str = "/mnt/videos/auto-reels/work"
    output_dir: str = "/mnt/videos/auto-reels/output"
    cache_dir: str = "/mnt/videos/auto-reels/cache"
    db_path: str = "/mnt/videos/auto-reels/queue.db"
    templates_dir: str = "./templates"

    @field_validator("work_dir", "output_dir", "cache_dir", "db_path", "templates_dir", mode="before")
    @classmethod
    def expand_path(cls, v: str) -> str:
        return os.path.expanduser(os.path.expandvars(v))


class DownloadConfig(BaseModel):
    quality: str = "bestvideo[height<=1080]+bestaudio/best[height<=1080]"
    format: str = "mp4"
    concurrent_fragments: int = 4
    retries: int = 5
    retry_sleep: int = 10
    cookies_file: Optional[str] = None
    cookies_from_browser: Optional[str] = None
    throttle_rate: str = "5M"
    write_metadata: bool = True
    write_thumbnail: bool = False


class VisualSceneConfig(BaseModel):
    detector: str = "content"
    threshold: float = 27.0
    min_scene_len: float = 1.5
    min_delta_hsv: float = 15.0


class AudioSceneConfig(BaseModel):
    enabled: bool = True
    silence_threshold: int = -35
    silence_duration: float = 1.0
    peak_threshold: int = -10
    window_size: float = 0.5


class MergeSceneConfig(BaseModel):
    max_gap: float = 3.0
    min_segment_duration: int = 15
    max_segment_duration: int = 90
    target_duration: int = 45


class SceneDetectionConfig(BaseModel):
    visual: VisualSceneConfig = VisualSceneConfig()
    audio: AudioSceneConfig = AudioSceneConfig()
    merge: MergeSceneConfig = MergeSceneConfig()


class SegmenterConfig(BaseModel):
    max_highlights_per_live: int = 10
    min_score_threshold: int = 30
    scoring_weights: Dict[str, int] = Field(default_factory=lambda: {
        "duration_ideal": 10,
        "audio_peak": 15,
        "scene_change_rate": 10,
        "keyword_match": 5,
        "visual_novelty": -5,
        "speech_density": 8,
    })
    keywords_boost: list[str] = Field(default_factory=lambda: [
        "insano", "incrível", "nossa", "kkk", "risada", "grito",
        "clutch", "ace", "fail", "epic", "godlike", "pentakill",
    ])


class TranscriptionConfig(BaseModel):
    model: str = "large-v3"
    compute_type: str = "int8"
    device: str = "cpu"
    language: str = "pt"
    beam_size: int = 5
    best_of: int = 5
    patience: float = 1.0
    temperature: list[float] = Field(default_factory=lambda: [0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
    compression_ratio_threshold: float = 2.4
    log_prob_threshold: float = -1.0
    no_speech_threshold: float = 0.6
    condition_on_previous_text: bool = True
    initial_prompt: Optional[str] = None
    word_timestamps: bool = True
    prepend_punctuations: str = "\"'¿([{-"
    append_punctuations: str = "\"'.。,，!！?？:：\")]}、"
    vad_filter: bool = True
    vad_parameters: Dict[str, Any] = Field(default_factory=lambda: {
        "min_silence_duration_ms": 500,
        "max_speech_duration_s": 30,
        "min_speech_duration_ms": 250,
    })


class OutputConfig(BaseModel):
    resolution: str = "1080x1920"
    fps: int = 30
    codec: str = "libx264"
    preset: str = "slow"
    crf: int = 18
    audio_codec: str = "aac"
    audio_bitrate: str = "128k"
    pixel_format: str = "yuv420p"


class FaceTrackingConfig(BaseModel):
    enabled: bool = True
    model: str = "mediapipe"
    min_detection_confidence: float = 0.5
    min_tracking_confidence: float = 0.5
    smooth_factor: float = 0.3
    target_aspect: float = 9/16
    padding_ratio: float = 0.15


class AutoZoomConfig(BaseModel):
    enabled: bool = True
    zoom_range: list[float] = Field(default_factory=lambda: [1.0, 1.35])
    zoom_speed: str = "medium"
    trigger_on: list[str] = Field(default_factory=lambda: ["keywords", "audio_peaks", "scene_changes"])
    ease: str = "ease_in_out"


class SubtitlesConfig(BaseModel):
    enabled: bool = True
    style: str = "karaoke"
    font: str = "Inter-Bold"
    font_size: int = 72
    font_color: str = "#FFFFFF"
    outline_color: str = "#000000"
    outline_width: int = 3
    highlight_color: str = "#FFD700"
    position: str = "bottom-center"
    margin_bottom: int = 220
    max_lines: int = 2
    chars_per_line: int = 42
    animation_duration: float = 0.15
    shadow: bool = True
    shadow_color: str = "#000000"
    shadow_offset: list[int] = Field(default_factory=lambda: [2, 2])


class EmojisConfig(BaseModel):
    enabled: bool = True
    size: int = 80
    position: str = "inline"
    trigger_map: Dict[str, str] = Field(default_factory=lambda: {
        "kkk": "😂", "haha": "😂", "risada": "😂",
        "nossa": "😮", "uau": "😮",
        "incrivel": "🤯", "insano": "🔥", "fogo": "🔥",
        "top": "👑", "clutch": "🧠",
        "fail": "💀", "errou": "🤡",
        "vitoria": "🏆", "win": "🏆", "gg": "🤝",
    })
    animation: str = "pop"
    duration: float = 2.0


class IntroConfig(BaseModel):
    enabled: bool = True
    duration: float = 3.0
    animation: str = "glitch"
    background: str = "blur"
    text_template: str = "{streamer} | {game}"
    font: str = "Inter-Bold"
    font_size: int = 80
    color: str = "#FFFFFF"


class OutroConfig(BaseModel):
    enabled: bool = True
    duration: float = 2.0
    animation: str = "fade"
    text: str = "Follow para mais!"
    cta_text: str = "Inscreva-se 👇"
    font: str = "Inter-Medium"
    font_size: int = 60
    color: str = "#FFFFFF"


class WatermarkConfig(BaseModel):
    enabled: bool = True
    text: str = "@seu_handle"
    position: str = "top-right"
    opacity: float = 0.4
    font_size: int = 36
    font: str = "Inter-Regular"
    color: str = "#FFFFFF"
    margin: int = 40


class BrandingConfig(BaseModel):
    watermark: WatermarkConfig = WatermarkConfig()


class TemplatesConfig(BaseModel):
    default: str = "default"
    available: list[str] = Field(default_factory=lambda: ["default", "gaming", "podcast", "reaction"])
    intro: IntroConfig = IntroConfig()
    outro: OutroConfig = OutroConfig()
    branding: BrandingConfig = BrandingConfig()


class CompositionConfig(BaseModel):
    output: OutputConfig = OutputConfig()
    face_tracking: FaceTrackingConfig = FaceTrackingConfig()
    auto_zoom: AutoZoomConfig = AutoZoomConfig()
    subtitles: SubtitlesConfig = SubtitlesConfig()
    emojis: EmojisConfig = EmojisConfig()


class GDriveConfig(BaseModel):
    enabled: bool = True
    remote_name: str = "gdrive"
    folder_path: str = "AutoReels/Output"
    create_folders: bool = True


class YouTubeShortsConfig(BaseModel):
    enabled: bool = False
    client_secrets: str = "./client_secrets.json"
    tokens_file: str = "./youtube_tokens.json"
    default_privacy: str = "private"
    tags: list[str] = Field(default_factory=lambda: ["shorts", "automation", "highlights"])
    category_id: str = "20"


class LocalBackupConfig(BaseModel):
    enabled: bool = True
    path: str = "/mnt/videos/auto-reels/backup"


class UploadConfig(BaseModel):
    gdrive: GDriveConfig = GDriveConfig()
    youtube_shorts: YouTubeShortsConfig = YouTubeShortsConfig()
    local_backup: LocalBackupConfig = LocalBackupConfig()


class QueueConfig(BaseModel):
    max_concurrent_jobs: int = 2
    max_concurrent_downloads: int = 1
    max_concurrent_transcriptions: int = 1
    retry_attempts: int = 3
    retry_delay: int = 300
    cleanup_after_days: int = 7
    priority_boost_keywords: list[str] = Field(default_factory=lambda: ["ao vivo", "live agora", "streaming"])


class HardwareConfig(BaseModel):
    cpu_cores: int = 4
    memory_gb: int = 24
    ffmpeg_threads: int = 4
    whisper_threads: int = 4
    encoding_preset: str = "slow"
    enable_neon: bool = True


# ============================================================
# Main Config Class
# ============================================================

class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
    )

    app: AppConfig = AppConfig()
    paths: PathsConfig = PathsConfig()
    download: DownloadConfig = DownloadConfig()
    scene_detection: SceneDetectionConfig = SceneDetectionConfig()
    segmenter: SegmenterConfig = SegmenterConfig()
    transcription: TranscriptionConfig = TranscriptionConfig()
    composition: CompositionConfig = CompositionConfig()
    templates: TemplatesConfig = TemplatesConfig()
    upload: UploadConfig = UploadConfig()
    queue: QueueConfig = QueueConfig()
    hardware: HardwareConfig = HardwareConfig()

    @classmethod
    def from_yaml(cls, path: str = "config.yaml") -> "Config":
        """Load config from YAML file with env var overrides."""
        yaml_path = Path(path)
        if not yaml_path.exists():
            raise FileNotFoundError(f"Config file not found: {path}")

        with open(yaml_path, "r", encoding="utf-8") as f:
            yaml_data = yaml.safe_load(f)

        # Flatten nested dict for pydantic-settings env var parsing
        # But we'll just use the yaml_data directly since it's structured
        return cls(**yaml_data)

    def ensure_directories(self) -> None:
        """Create all required directories."""
        dirs = [
            self.paths.work_dir,
            self.paths.output_dir,
            self.paths.cache_dir,
            os.path.dirname(self.paths.db_path),
        ]
        for d in dirs:
            Path(d).mkdir(parents=True, exist_ok=True)


# ============================================================
# Singleton Access
# ============================================================

_config: Optional[Config] = None


def get_config(config_path: Optional[str] = None) -> Config:
    """Get global config instance (singleton)."""
    global _config
    if _config is None:
        path = config_path or os.environ.get("AUTO_REELS_CONFIG", "config.yaml")
        _config = Config.from_yaml(path)
        _config.ensure_directories()
    return _config


def reset_config() -> None:
    """Reset config (mainly for testing)."""
    global _config
    _config = None


@lru_cache(maxsize=1)
def load_template(template_name: str) -> Dict[str, Any]:
    """Load a visual template JSON file."""
    config = get_config()
    template_path = Path(config.paths.templates_dir) / f"{template_name}.json"
    if not template_path.exists():
        template_path = Path(config.paths.templates_dir) / "default.json"
    with open(template_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) if template_path.suffix in (".yaml", ".yml") else __import__("json").load(f)