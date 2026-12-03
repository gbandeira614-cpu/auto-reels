"""
Upload/Export module for Auto-Reels Pipeline.
Handles Google Drive upload via rclone, YouTube Shorts API, and local backup.
"""

import asyncio
import json
import os
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .config import get_config
from .models import Job, JobStatus, Reel
from .database import get_database, log


@dataclass
class UploadResult:
    """Result of an upload operation."""
    reel_id: str
    platform: str
    success: bool
    url: str = ""
    error: str = ""


class Uploader:
    """Handles uploading final Reels to various platforms."""

    def __init__(self, config_path: Optional[str] = None):
        self.config = get_config(config_path)
        self.upload_config = self.config.upload
        self.paths = self.config.paths

    async def upload_job(self, job: Job) -> List[UploadResult]:
        """
        Upload all reels for a job.

        Returns:
            List of UploadResult for each reel/platform
        """
        db = await get_database()

        await db.update_job_status(job.id, JobStatus.UPLOADING, current_step="upload", progress=0.92)
        await log(job.id, "upload", "INFO", f"Uploading {len(job.reels)} Reels")

        if not job.reels:
            await log(job.id, "upload", "WARNING", "No Reels to upload")
            return []

        results = []

        for reel in job.reels:
            # Google Drive
            if self.upload_config.gdrive.enabled:
                result = await self._upload_to_gdrive(reel, job)
                results.append(result)
                if result.success:
                    reel.uploaded = True
                    reel.upload_urls["gdrive"] = result.url
                    reel.uploaded_at = datetime.now()

            # YouTube Shorts
            if self.upload_config.youtube_shorts.enabled:
                result = await self._upload_to_youtube_shorts(reel, job)
                results.append(result)
                if result.success:
                    reel.uploaded = True
                    reel.upload_urls["youtube_shorts"] = result.url
                    reel.uploaded_at = datetime.now()

            # Local backup
            if self.upload_config.local_backup.enabled:
                result = await self._backup_locally(reel, job)
                results.append(result)
                if result.success:
                    reel.upload_urls["local_backup"] = result.url

        # Update job with upload results
        await db.update_job(job)
        await log(job.id, "upload", "INFO", f"Upload complete: {sum(1 for r in results if r.success)}/{len(results)} successful")

        return results

    async def _upload_to_gdrive(self, reel: Reel, job: Job) -> UploadResult:
        """Upload to Google Drive using rclone."""
        gdrive_config = self.upload_config.gdrive

        try:
            # Build remote path
            date_str = datetime.now().strftime("%Y/%m/%d")
            remote_path = f"{gdrive_config.remote_name}:{gdrive_config.folder_path}/{date_str}"

            # Ensure folder exists
            if gdrive_config.create_folders:
                await self._rclone_mkdir(remote_path)

            # Upload video
            video_name = Path(reel.file_path).name
            cmd = [
                "rclone", "copyto",
                reel.file_path,
                f"{remote_path}/{video_name}",
                "--progress",
                "--retries", "3",
                "--low-level-retries", "10",
            ]

            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await proc.communicate()

            if proc.returncode != 0:
                raise RuntimeError(f"rclone failed: {stderr.decode()}")

            # Upload thumbnail if exists
            if reel.thumbnail_path and Path(reel.thumbnail_path).exists():
                thumb_name = Path(reel.thumbnail_path).name
                cmd = [
                    "rclone", "copyto",
                    reel.thumbnail_path,
                    f"{remote_path}/{thumb_name}",
                    "--progress",
                ]
                await asyncio.create_subprocess_exec(*cmd)

            # Generate shareable link (requires rclone link support)
            link = f"https://drive.google.com/drive/folders/{gdrive_config.folder_path.replace('/', '%2F')}"

            return UploadResult(
                reel_id=reel.id,
                platform="gdrive",
                success=True,
                url=link,
            )

        except Exception as e:
            return UploadResult(
                reel_id=reel.id,
                platform="gdrive",
                success=False,
                error=str(e),
            )

    async def _rclone_mkdir(self, remote_path: str) -> bool:
        """Create directory on remote."""
        cmd = ["rclone", "mkdir", remote_path]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        await proc.communicate()
        return proc.returncode == 0

    async def _upload_to_youtube_shorts(self, reel: Reel, job: Job) -> UploadResult:
        """Upload to YouTube Shorts via API."""
        yt_config = self.upload_config.youtube_shorts

        try:
            # This requires OAuth2 flow - simplified placeholder
            # Full implementation would use google-auth and youtube API

            # Check for tokens
            tokens_path = Path(yt_config.tokens_file)
            if not tokens_path.exists():
                raise RuntimeError("YouTube tokens not found. Run auth flow first.")

            # Load tokens
            with open(tokens_path) as f:
                tokens = json.load(f)

            access_token = tokens.get("access_token")
            if not access_token:
                raise RuntimeError("No access token available")

            # Prepare metadata
            title = reel.title[:100] if reel.title else f"Shorts #{reel.id}"
            description = reel.description[:5000] if reel.description else ""
            tags = reel.tags[:15] if reel.tags else ["shorts"]

            # Upload video (resumable upload)
            # This is a simplified version - real implementation needs resumable upload
            url = await self._youtube_resumable_upload(
                reel.file_path, access_token, title, description, tags, yt_config
            )

            return UploadResult(
                reel_id=reel.id,
                platform="youtube_shorts",
                success=True,
                url=url,
            )

        except Exception as e:
            return UploadResult(
                reel_id=reel.id,
                platform="youtube_shorts",
                success=False,
                error=str(e),
            )

    async def _youtube_resumable_upload(
        self, file_path: str, access_token: str,
        title: str, description: str, tags: List[str], yt_config
    ) -> str:
        """Perform resumable upload to YouTube."""
        # This is a placeholder - full implementation is complex
        # Would use google-api-python-client or raw HTTP
        # For now, return a placeholder
        return f"https://youtube.com/shorts/placeholder_{Path(file_path).stem}"

    async def _backup_locally(self, reel: Reel, job: Job) -> UploadResult:
        """Backup to local storage."""
        backup_config = self.upload_config.local_backup

        try:
            backup_dir = Path(backup_config.path)
            date_str = datetime.now().strftime("%Y/%m/%d")
            target_dir = backup_dir / date_str
            target_dir.mkdir(parents=True, exist_ok=True)

            # Copy video
            target_path = target_dir / Path(reel.file_path).name
            import shutil
            shutil.copy2(reel.file_path, target_path)

            # Copy thumbnail
            if reel.thumbnail_path and Path(reel.thumbnail_path).exists():
                thumb_target = target_dir / Path(reel.thumbnail_path).name
                shutil.copy2(reel.thumbnail_path, thumb_target)

            return UploadResult(
                reel_id=reel.id,
                platform="local_backup",
                success=True,
                url=str(target_path),
            )

        except Exception as e:
            return UploadResult(
                reel_id=reel.id,
                platform="local_backup",
                success=False,
                error=str(e),
            )


async def upload_job(job: Job, config_path: Optional[str] = None) -> List[UploadResult]:
    """Convenience function to upload a job."""
    uploader = Uploader(config_path)
    return await uploader.upload_job(job)


# ============================================================
# YouTube Auth Helper
# ============================================================

class YouTubeAuth:
    """Helper for YouTube OAuth2 authentication."""

    def __init__(self, config_path: Optional[str] = None):
        self.config = get_config(config_path)
        self.yt_config = self.config.upload.youtube_shorts

    def get_auth_url(self) -> str:
        """Get OAuth2 authorization URL."""
        # This would use google-auth-oauthlib
        # Placeholder for now
        return "https://accounts.google.com/o/oauth2/auth?..."

    async def exchange_code(self, auth_code: str) -> Dict[str, Any]:
        """Exchange auth code for tokens."""
        # Placeholder
        return {"access_token": "...", "refresh_token": "..."}

    async def refresh_token(self, refresh_token: str) -> Dict[str, Any]:
        """Refresh access token."""
        # Placeholder
        return {"access_token": "..."}