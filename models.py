"""
Data models for Auto-Reels Pipeline.
Defines the core data structures: Job, Live, Reel, Segment, etc.
"""

from __future__ import annotations
import enum
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from urllib.parse import urlparse

import orjson


# ============================================================
# Enums
# ============================================================

class JobStatus(str, enum.Enum):
    """Job processing status."""
    PENDING = "pending"
    DOWNLOADING = "downloading"
    DOWNLOAD_FAILED = "download_failed"
    DOWNLOADED = "downloaded"
    DETECTING_SCENES = "detecting_scenes"
    SCENES_DETECTED = "scenes_detected"
    SEGMENTING = "segmenting"
    SEGMENTED = "segmented"
    TRANSCRIBING = "transcribing"
    TRANSCRIBED = "transcribed"
    COMPOSING = "composing"
    COMPOSED = "composed"
    UPLOADING = "uploading"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Platform(str, enum.Enum):
    """Supported video platforms."""
    YOUTUBE = "youtube"
    TWITCH = "twitch"
    LOCAL = "local"


class SegmentType(str, enum.Enum):
    """Type of detected segment."""
    SCENE = "scene"
    AUDIO_PEAK = "audio_peak"
    SILENCE = "silence"
    HIGHLIGHT = "highlight"


class TemplateStyle(str, enum.Enum):
    """Visual template styles."""
    DEFAULT = "default"
    GAMING = "gaming"
    PODCAST = "podcast"
    REACTION = "reaction"


# ============================================================
# Core Models
# ============================================================

@dataclass
class VideoMetadata:
    """Metadata extracted from source video."""
    title: str = ""
    description: str = ""
    uploader: str = ""
    uploader_id: str = ""
    channel_url: str = ""
    duration: float = 0.0  # seconds
    view_count: int = 0
    like_count: int = 0
    upload_date: Optional[datetime] = None
    tags: List[str] = field(default_factory=list)
    categories: List[str] = field(default_factory=list)
    thumbnail_url: str = ""
    platform: Platform = Platform.YOUTUBE
    video_id: str = ""
    url: str = ""
    width: int = 1920
    height: int = 1080
    fps: float = 30.0
    codec: str = ""
    bitrate: int = 0
    filesize: int = 0
    # Live-specific
    is_live: bool = False
    was_live: bool = False
    concurrent_viewers: int = 0
    peak_concurrent_viewers: int = 0
    chat_replay_url: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            k: v.isoformat() if isinstance(v, datetime) else v
            for k, v in self.__dict__.items()
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "VideoMetadata":
        # Convert ISO strings back to datetime
        for key in ["upload_date"]:
            if key in data and isinstance(data[key], str):
                try:
                    data[key] = datetime.fromisoformat(data[key])
                except ValueError:
                    data[key] = None
        return cls(**data)


@dataclass
class Scene:
    """A detected scene/segment from the video."""
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    start_time: float = 0.0
    end_time: float = 0.0
    duration: float = 0.0
    score: float = 0.0
    type: SegmentType = SegmentType.SCENE
    # Visual features
    avg_color: Optional[tuple] = None
    color_histogram: Optional[List[float]] = None
    perceptual_hash: Optional[str] = None
    # Audio features
    avg_volume_db: float = -60.0
    peak_volume_db: float = -60.0
    speech_density: float = 0.0  # words per second
    # Detection metadata
    detector: str = ""
    threshold_used: float = 0.0
    # Content hints
    has_face: bool = False
    face_boxes: List[Dict[str, float]] = field(default_factory=list)
    keywords_found: List[str] = field(default_factory=list)

    def __post_init__(self):
        self.duration = self.end_time - self.start_time

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration": self.duration,
            "score": self.score,
            "type": self.type.value,
            "avg_volume_db": self.avg_volume_db,
            "peak_volume_db": self.peak_volume_db,
            "speech_density": self.speech_density,
            "has_face": self.has_face,
            "keywords_found": self.keywords_found,
            "perceptual_hash": self.perceptual_hash,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Scene":
        data = data.copy()
        if "type" in data and isinstance(data["type"], str):
            data["type"] = SegmentType(data["type"])
        return cls(**data)


@dataclass
class AudioPeak:
    """Audio peak detection result."""
    start: float
    end: float
    peak_db: float
    avg_db: float
    energy_score: float


@dataclass
class WordTimestamp:
    """Word-level timestamp from transcription."""
    word: str
    start: float
    end: float
    confidence: float = 1.0
    speaker: Optional[int] = None  # For diarization

    def to_dict(self) -> Dict[str, Any]:
        return self.__dict__

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WordTimestamp":
        return cls(**data)


@dataclass
class TranscriptionSegment:
    """A transcription segment with word-level timestamps."""
    id: int = 0
    start: float = 0.0
    end: float = 0.0
    text: str = ""
    words: List[WordTimestamp] = field(default_factory=list)
    speaker: Optional[int] = None
    language: str = "pt"
    avg_logprob: float = 0.0
    compression_ratio: float = 0.0
    no_speech_prob: float = 0.0

    @property
    def duration(self) -> float:
        return self.end - self.start

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "start": self.start,
            "end": self.end,
            "text": self.text,
            "words": [w.to_dict() for w in self.words],
            "speaker": self.speaker,
            "language": self.language,
            "avg_logprob": self.avg_logprob,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TranscriptionSegment":
        data = data.copy()
        words = data.pop("words", [])
        data["words"] = [WordTimestamp.from_dict(w) for w in words]
        return cls(**data)


@dataclass
class Highlight:
    """A selected highlight segment for Reel creation."""
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    scene_id: str = ""
    source_video: str = ""  # Path to downloaded video
    start_time: float = 0.0
    end_time: float = 0.0
    duration: float = 0.0
    score: float = 0.0
    rank: int = 0  # 1 = best
    # Transcription
    transcription: Optional[TranscriptionSegment] = None
    # Composition
    output_path: str = ""
    template: TemplateStyle = TemplateStyle.DEFAULT
    composed: bool = False
    # Metadata
    title: str = ""
    description: str = ""
    tags: List[str] = field(default_factory=list)

    def __post_init__(self):
        self.duration = self.end_time - self.start_time

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "scene_id": self.scene_id,
            "source_video": self.source_video,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration": self.duration,
            "score": self.score,
            "rank": self.rank,
            "transcription": self.transcription.to_dict() if self.transcription else None,
            "output_path": self.output_path,
            "template": self.template.value,
            "composed": self.composed,
            "title": self.title,
            "description": self.description,
            "tags": self.tags,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Highlight":
        data = data.copy()
        if "transcription" in data and data["transcription"]:
            data["transcription"] = TranscriptionSegment.from_dict(data["transcription"])
        if "template" in data and isinstance(data["template"], str):
            data["template"] = TemplateStyle(data["template"])
        return cls(**data)


@dataclass
class Reel:
    """Final composed Reel ready for upload."""
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    highlight_id: str = ""
    job_id: str = ""
    file_path: str = ""
    file_size: int = 0
    duration: float = 0.0
    resolution: str = "1080x1920"
    fps: int = 30
    codec: str = "libx264"
    crf: int = 18
    # Metadata for upload
    title: str = ""
    description: str = ""
    tags: List[str] = field(default_factory=list)
    thumbnail_path: str = ""
    # Upload tracking
    uploaded: bool = False
    upload_urls: Dict[str, str] = field(default_factory=dict)  # platform -> url
    uploaded_at: Optional[datetime] = None
    # Timestamps
    created_at: datetime = field(default_factory=datetime.now)
    composed_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            k: v.isoformat() if isinstance(v, datetime) else v
            for k, v in self.__dict__.items()
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Reel":
        data = data.copy()
        for key in ["created_at", "composed_at", "uploaded_at"]:
            if key in data and isinstance(data[key], str):
                try:
                    data[key] = datetime.fromisoformat(data[key])
                except ValueError:
                    data[key] = None
        return cls(**data)


@dataclass
class Job:
    """Main processing job - one live URL → multiple Reels."""
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:12])
    url: str = ""
    platform: Platform = Platform.YOUTUBE
    status: JobStatus = JobStatus.PENDING
    priority: int = 0  # Higher = more urgent
    # Source
    metadata: Optional[VideoMetadata] = None
    downloaded_video_path: str = ""
    downloaded_audio_path: str = ""
    # Processing results
    scenes: List[Scene] = field(default_factory=list)
    highlights: List[Highlight] = field(default_factory=list)
    reels: List[Reel] = field(default_factory=list)
    # Error tracking
    error: str = ""
    retry_count: int = 0
    current_step: str = ""
    progress: float = 0.0  # 0.0 - 1.0
    # Timestamps
    created_at: datetime = field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    # Config snapshot (for reproducibility)
    config_snapshot: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "url": self.url,
            "platform": self.platform.value,
            "status": self.status.value,
            "priority": self.priority,
            "metadata": self.metadata.to_dict() if self.metadata else None,
            "downloaded_video_path": self.downloaded_video_path,
            "downloaded_audio_path": self.downloaded_audio_path,
            "scenes": [s.to_dict() for s in self.scenes],
            "highlights": [h.to_dict() for h in self.highlights],
            "reels": [r.to_dict() for r in self.reels],
            "error": self.error,
            "retry_count": self.retry_count,
            "current_step": self.current_step,
            "progress": self.progress,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "config_snapshot": self.config_snapshot,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Job":
        data = data.copy()
        if "platform" in data and isinstance(data["platform"], str):
            data["platform"] = Platform(data["platform"])
        if "status" in data and isinstance(data["status"], str):
            data["status"] = JobStatus(data["status"])
        if "metadata" in data and data["metadata"]:
            data["metadata"] = VideoMetadata.from_dict(data["metadata"])
        if "scenes" in data:
            data["scenes"] = [Scene.from_dict(s) for s in data["scenes"]]
        if "highlights" in data:
            data["highlights"] = [Highlight.from_dict(h) for h in data["highlights"]]
        if "reels" in data:
            data["reels"] = [Reel.from_dict(r) for r in data["reels"]]
        for key in ["created_at", "started_at", "completed_at"]:
            if key in data and isinstance(data[key], str):
                try:
                    data[key] = datetime.fromisoformat(data[key])
                except ValueError:
                    data[key] = None
        return cls(**data)

    def to_json(self) -> bytes:
        return orjson.dumps(self.to_dict())

    @classmethod
    def from_json(cls, data: bytes) -> "Job":
        return cls.from_dict(orjson.loads(data))


# ============================================================
# Queue/Message Models
# ============================================================

@dataclass
class QueueMessage:
    """Message for async processing queue."""
    job_id: str
    step: str  # download, detect, segment, transcribe, compose, upload
    payload: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)
    attempts: int = 0

    def to_json(self) -> bytes:
        return orjson.dumps({
            "job_id": self.job_id,
            "step": self.step,
            "payload": self.payload,
            "created_at": self.created_at.isoformat(),
            "attempts": self.attempts,
        })

    @classmethod
    def from_json(cls, data: bytes) -> "QueueMessage":
        d = orjson.loads(data)
        d["created_at"] = datetime.fromisoformat(d["created_at"])
        return cls(**d)


# ============================================================
# Utility Functions
# ============================================================

def parse_platform(url: str) -> Platform:
    """Detect platform from URL."""
    parsed = urlparse(url)
    domain = parsed.netloc.lower()
    if "youtube.com" in domain or "youtu.be" in domain:
        return Platform.YOUTUBE
    if "twitch.tv" in domain:
        return Platform.TWITCH
    return Platform.LOCAL


def extract_video_id(url: str, platform: Platform) -> str:
    """Extract video ID from URL."""
    parsed = urlparse(url)
    if platform == Platform.YOUTUBE:
        if "youtu.be" in parsed.netloc:
            return parsed.path.lstrip("/")
        query = parsed.query
        for param in query.split("&"):
            if param.startswith("v="):
                return param[2:]
    elif platform == Platform.TWITCH:
        # Twitch VOD URLs: twitch.tv/videos/123456789
        parts = parsed.path.strip("/").split("/")
        if "videos" in parts:
            idx = parts.index("videos")
            if idx + 1 < len(parts):
                return parts[idx + 1]
    return ""


def format_duration(seconds: float) -> str:
    """Format duration as HH:MM:SS or MM:SS."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def sanitize_filename(name: str, max_length: int = 200) -> str:
    """Sanitize string for use as filename."""
    import re
    # Remove invalid chars
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    # Replace whitespace
    name = re.sub(r"\s+", " ", name).strip()
    # Truncate
    if len(name) > max_length:
        name = name[:max_length].rsplit(" ", 1)[0]
    return name or "unnamed"