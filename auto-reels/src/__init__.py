"""
Auto-Reels Pipeline
Automated Live → Reels conversion with AI-powered editing.
"""

__version__ = "1.0.0"
__author__ = "Auto-Reels Team"

from .config import get_config, Config
from .models import Job, JobStatus, Platform, Highlight, Reel, Scene
from .pipeline import Pipeline

__all__ = [
    "get_config",
    "Config",
    "Job",
    "JobStatus",
    "Platform",
    "Highlight",
    "Reel",
    "Scene",
    "Pipeline",
]