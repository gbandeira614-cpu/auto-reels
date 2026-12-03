"""
Video downloader module using yt-dlp.
Supports YouTube, Twitch, and local files.
"""

import asyncio
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yt_dlp
from rich.console import Console
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    TaskID,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

from .config import get_config
from .models import Job, JobStatus, Platform, VideoMetadata, parse_platform, extract_video_id, sanitize_filename
from .database import get_database, log


console = Console()


@dataclass
class DownloadResult:
    """Result of a download operation."""
    video_path: str
    audio_path: str
    metadata: VideoMetadata
    temp_dir: str


class VideoDownloader:
    """Handles video downloading with yt-dlp."""

    def __init__(self, config_path: Optional[str] = None):
        self.config = get_config(config_path)
        self.dl_config = self.config.download
        self.paths = self.config.paths
        self._ydl_opts_cache: Dict[str, Dict] = {}

    def _get_ydl_opts(self, job: Job, temp_dir: str) -> Dict[str, Any]:
        """Build yt-dlp options for a job."""
        cache_key = f"{job.platform.value}_{self.dl_config.quality}"
        if cache_key in self._ydl_opts_cache:
            return self._ydl_opts_cache[cache_key].copy()

        # Base options
        opts = {
            "format": self.dl_config.quality,
            "merge_output_format": self.dl_config.format,
            "concurrent_fragment_downloads": self.dl_config.concurrent_fragments,
            "retries": self.dl_config.retries,
            "retry_sleep_functions": {
                "http": lambda n: self.dl_config.retry_sleep * n,
                "fragment": lambda n: self.dl_config.retry_sleep * n,
            },
            "throttled_rate": self.dl_config.throttle_rate if self.dl_config.throttle_rate != "0" else None,
            "writemetadata": self.dl_config.write_metadata,
            "writethumbnail": self.dl_config.write_thumbnail,
            "writeinfojson": True,
            "ignoreerrors": False,
            "nooverwrites": False,
            "continuedl": True,
            "noprogress": True,
            "quiet": True,
            "no_warnings": False,
            "extract_flat": False,
            "paths": {
                "home": temp_dir,
                "temp": os.path.join(temp_dir, "tmp"),
            },
            "outtmpl": {
                "default": os.path.join(temp_dir, "%(id)s.%(ext)s"),
            },
            # Post-processors
            "postprocessors": [
                {
                    "key": "FFmpegVideoConvertor",
                    "preferedformat": self.dl_config.format,
                },
            ],
        }

        # Cookies if configured
        if self.dl_config.cookies_file and os.path.exists(self.dl_config.cookies_file):
            opts["cookiefile"] = self.dl_config.cookies_file
        elif self.dl_config.cookies_from_browser:
            opts["cookies_from_browser"] = self.dl_config.cookies_from_browser

        # Platform-specific
        if job.platform == Platform.TWITCH:
            opts["format"] = "best"
            opts["twitch_disable_ads"] = True
            opts["twitch_low_latency"] = False

        self._ydl_opts_cache[cache_key] = opts
        return opts.copy()

    def _progress_hook(self, d: Dict[str, Any], progress: Progress, task_id: TaskID) -> None:
        """Progress hook for yt-dlp."""
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate", 0)
            downloaded = d.get("downloaded_bytes", 0)
            if total > 0:
                progress.update(task_id, total=total, completed=downloaded)
        elif d["status"] == "finished":
            progress.update(task_id, completed=progress.tasks[task_id].total)

    async def download(self, job: Job, progress_callback=None) -> DownloadResult:
        """
        Download video and audio for a job.

        Args:
            job: Job object with URL and metadata
            progress_callback: Optional async callback(job_id, progress, message)

        Returns:
            DownloadResult with paths and metadata
        """
        db = await get_database()
        temp_dir = tempfile.mkdtemp(prefix=f"dl_{job.id}_", dir=self.paths.work_dir)

        try:
            # Update status
            await db.update_job_status(
                job.id, JobStatus.DOWNLOADING,
                current_step="download", progress=0.1
            )
            await log(job.id, "download", "INFO", f"Starting download from {job.url}")

            # Create progress bar
            with Progress(
                TextColumn("[bold blue]{task.description}"),
                BarColumn(),
                DownloadColumn(),
                TransferSpeedColumn(),
                TimeRemainingColumn(),
                console=console,
            ) as progress:
                task_id = progress.add_task(f"Downloading {job.id}", total=100)

                # Build yt-dlp options
                ydl_opts = self._get_ydl_opts(job, temp_dir)

                # Add progress hook
                def hook(d):
                    self._progress_hook(d, progress, task_id)
                    if progress_callback:
                        asyncio.create_task(progress_callback(
                            job.id,
                            progress.tasks[task_id].completed / max(progress.tasks[task_id].total, 1),
                            d.get("_percent_str", "").strip()
                        ))

                ydl_opts["progress_hooks"] = [hook]

                # Download with yt-dlp
                loop = asyncio.get_event_loop()
                result = await loop.run_in_executor(
                    None, self._download_sync, job.url, ydl_opts
                )

            # Extract metadata and find files
            video_path, audio_path, metadata = await self._process_download_result(
                job, temp_dir, result
            )

            # Update job
            job.downloaded_video_path = video_path
            job.downloaded_audio_path = audio_path
            job.metadata = metadata
            job.status = JobStatus.DOWNLOADED
            job.progress = 0.2

            await db.update_job(job)
            await log(job.id, "download", "INFO", f"Download complete: {video_path}")

            return DownloadResult(
                video_path=video_path,
                audio_path=audio_path,
                metadata=metadata,
                temp_dir=temp_dir,
            )

        except Exception as e:
            # Cleanup on failure
            shutil.rmtree(temp_dir, ignore_errors=True)
            await db.update_job_status(
                job.id, JobStatus.DOWNLOAD_FAILED,
                error=str(e), current_step="download"
            )
            await log(job.id, "download", "ERROR", f"Download failed: {e}")
            raise

    def _download_sync(self, url: str, ydl_opts: Dict) -> Dict:
        """Synchronous yt-dlp download (runs in executor)."""
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(url, download=True)

    async def _process_download_result(
        self, job: Job, temp_dir: str, info: Dict
    ) -> Tuple[str, str, VideoMetadata]:
        """Process download result, find files, extract metadata."""
        # Find downloaded files
        files = list(Path(temp_dir).glob("*"))
        video_files = [f for f in files if f.suffix.lower() in [".mp4", ".mkv", ".webm", ".mov"]]
        audio_files = [f for f in files if f.suffix.lower() in [".m4a", ".mp3", ".opus", ".wav", ".aac"]]

        if not video_files:
            # Maybe it's a single file with both
            for f in video_files:
                if f.stat().st_size > 1024 * 1024:  # > 1MB
                    video_files = [f]
                    break

        if not video_files:
            raise FileNotFoundError(f"No video file found in {temp_dir}")

        # Prefer the largest video file (usually the merged one)
        video_path = str(max(video_files, key=lambda f: f.stat().st_size))

        # Find or create audio file
        audio_path = ""
        if audio_files:
            audio_path = str(max(audio_files, key=lambda f: f.stat().st_size))
        else:
            # Extract audio from video
            audio_path = await self._extract_audio(video_path, temp_dir)

        # Extract metadata
        metadata = self._extract_metadata(info, job.platform)

        return video_path, audio_path, metadata

    async def _extract_audio(self, video_path: str, temp_dir: str) -> str:
        """Extract audio track from video using FFmpeg."""
        audio_path = os.path.join(temp_dir, "audio.m4a")

        cmd = [
            "ffmpeg", "-y", "-i", video_path,
            "-vn", "-acodec", "aac", "-b:a", "128k",
            "-ar", "16000", "-ac", "1",  # Whisper prefers 16kHz mono
            audio_path,
        ]

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg audio extraction failed: {stderr.decode()}")

        return audio_path

    def _extract_metadata(self, info: Dict, platform: Platform) -> VideoMetadata:
        """Extract VideoMetadata from yt-dlp info dict."""
        # Handle both single video and playlist (first entry)
        if "entries" in info:
            info = info["entries"][0] if info["entries"] else {}

        # Parse upload date
        upload_date = None
        if info.get("upload_date"):
            try:
                upload_date = datetime.strptime(info["upload_date"], "%Y%m%d")
            except ValueError:
                pass

        # Duration
        duration = float(info.get("duration", 0) or 0)

        return VideoMetadata(
            title=info.get("title", "") or "",
            description=info.get("description", "") or "",
            uploader=info.get("uploader", "") or "",
            uploader_id=info.get("uploader_id", "") or "",
            channel_url=info.get("channel_url", "") or "",
            duration=duration,
            view_count=info.get("view_count", 0) or 0,
            like_count=info.get("like_count", 0) or 0,
            upload_date=upload_date,
            tags=info.get("tags", []) or [],
            categories=info.get("categories", []) or [],
            thumbnail_url=info.get("thumbnail", "") or "",
            platform=platform,
            video_id=info.get("id", "") or "",
            url=info.get("webpage_url", "") or info.get("url", "") or "",
            width=info.get("width", 1920) or 1920,
            height=info.get("height", 1080) or 1080,
            fps=float(info.get("fps", 30) or 30),
            codec=info.get("vcodec", "") or "",
            bitrate=info.get("tbr", 0) or 0,
            filesize=info.get("filesize", 0) or info.get("filesize_approx", 0) or 0,
            is_live=info.get("is_live", False) or False,
            was_live=info.get("was_live", False) or False,
            concurrent_viewers=info.get("concurrent_view_count", 0) or 0,
            peak_concurrent_viewers=info.get("peak_concurrent_viewers", 0) or 0,
            chat_replay_url=info.get("chat_replay_url", "") or "",
        )


async def download_job(job: Job, config_path: Optional[str] = None) -> DownloadResult:
    """Convenience function to download a job."""
    downloader = VideoDownloader(config_path)
    return await downloader.download(job)


# ============================================================
# Local File Handler
# ============================================================

class LocalFileHandler:
    """Handle local video files as input."""

    def __init__(self, config_path: Optional[str] = None):
        self.config = get_config(config_path)
        self.paths = self.config.paths

    async def process_local(self, job: Job, source_path: str) -> DownloadResult:
        """Process a local video file."""
        db = await get_database()

        # Validate file
        source = Path(source_path)
        if not source.exists():
            raise FileNotFoundError(f"Source file not found: {source_path}")

        if source.stat().st_size == 0:
            raise ValueError("Source file is empty")

        await db.update_job_status(job.id, JobStatus.DOWNLOADING, current_step="local_copy", progress=0.1)
        await log(job.id, "local", "INFO", f"Processing local file: {source_path}")

        # Create temp dir
        temp_dir = tempfile.mkdtemp(prefix=f"local_{job.id}_", dir=self.paths.work_dir)

        # Copy to work dir (avoid modifying original)
        video_name = sanitize_filename(source.stem) + source.suffix
        video_path = os.path.join(temp_dir, video_name)

        # Use hard link if on same filesystem, else copy
        try:
            os.link(source_path, video_path)
        except OSError:
            shutil.copy2(source_path, video_path)

        # Extract audio
        audio_path = os.path.join(temp_dir, "audio.m4a")
        cmd = [
            "ffmpeg", "-y", "-i", video_path,
            "-vn", "-acodec", "aac", "-b:a", "128k",
            "-ar", "16000", "-ac", "1",
            audio_path,
        ]
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        await proc.communicate()

        # Get video info via ffprobe
        metadata = await self._get_video_info(video_path, source_path)
        metadata.platform = Platform.LOCAL

        job.downloaded_video_path = video_path
        job.downloaded_audio_path = audio_path
        job.metadata = metadata
        job.status = JobStatus.DOWNLOADED
        job.progress = 0.2

        await db.update_job(job)
        await log(job.id, "local", "INFO", f"Local file ready: {video_path}")

        return DownloadResult(
            video_path=video_path,
            audio_path=audio_path,
            metadata=metadata,
            temp_dir=temp_dir,
        )

    async def _get_video_info(self, video_path: str, original_path: str) -> VideoMetadata:
        """Get video metadata using ffprobe."""
        import json

        cmd = [
            "ffprobe", "-v", "quiet", "-print_format", "json",
            "-show_format", "-show_streams", video_path,
        ]
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            return VideoMetadata(
                title=Path(original_path).stem,
                url=original_path,
            )

        info = json.loads(stdout.decode())
        format_info = info.get("format", {})
        video_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
        audio_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), {})

        duration = float(format_info.get("duration", 0))

        return VideoMetadata(
            title=Path(original_path).stem,
            description="",
            uploader="local",
            duration=duration,
            url=original_path,
            width=video_stream.get("width", 1920),
            height=video_stream.get("height", 1080),
            fps=eval(video_stream.get("r_frame_rate", "30/1")) if "/" in video_stream.get("r_frame_rate", "") else float(video_stream.get("r_frame_rate", 30)),
            codec=video_stream.get("codec_name", ""),
            bitrate=int(format_info.get("bit_rate", 0)),
            filesize=int(format_info.get("size", 0)),
            platform=Platform.LOCAL,
        )


from datetime import datetime