"""
Scene detection module for Auto-Reels Pipeline.
Combines visual scene detection (PySceneDetect) with audio peak detection (FFmpeg).
"""

import asyncio
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from scenedetect import (
    ContentDetector,
    AdaptiveDetector,
    ThresholdDetector,
    SceneManager,
    open_video,
    save_images,
)
from scenedetect.scene_manager import SceneManager as SDSceneManager

from .config import get_config
from .models import Job, JobStatus, Scene, SegmentType, AudioPeak
from .database import get_database, log


class SceneDetector:
    """Detects scenes and audio peaks in video."""

    def __init__(self, config_path: Optional[str] = None):
        self.config = get_config(config_path)
        self.scene_config = self.config.scene_detection

    async def detect(self, job: Job) -> List[Scene]:
        """
        Run full scene detection pipeline.

        Returns:
            List of merged Scene objects
        """
        db = await get_database()

        await db.update_job_status(job.id, JobStatus.DETECTING_SCENES, current_step="scene_detection", progress=0.25)
        await log(job.id, "scene_detection", "INFO", "Starting scene detection")

        video_path = job.downloaded_video_path
        if not video_path or not os.path.exists(video_path):
            raise FileNotFoundError(f"Video not found: {video_path}")

        # Run visual and audio detection in parallel
        visual_scenes, audio_peaks = await asyncio.gather(
            self._detect_visual_scenes(video_path, job),
            self._detect_audio_peaks(video_path, job),
        )

        await log(job.id, "scene_detection", "INFO",
            f"Visual scenes: {len(visual_scenes)}, Audio peaks: {len(audio_peaks)}")

        # Merge and filter
        merged_scenes = self._merge_scenes(visual_scenes, audio_peaks, job)
        filtered_scenes = self._filter_scenes(merged_scenes, job)

        # Analyze each scene (face detection, perceptual hash, etc.)
        analyzed_scenes = await self._analyze_scenes(filtered_scenes, video_path, job)

        job.scenes = analyzed_scenes
        job.status = JobStatus.SCENES_DETECTED
        job.progress = 0.35

        await db.update_job(job)
        await log(job.id, "scene_detection", "INFO", f"Scene detection complete: {len(analyzed_scenes)} scenes")

        return analyzed_scenes

    async def _detect_visual_scenes(self, video_path: str, job: Job) -> List[Scene]:
        """Detect visual scene changes using PySceneDetect."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._detect_visual_sync, video_path, job)

    def _detect_visual_sync(self, video_path: str, job: Job) -> List[Scene]:
        """Synchronous visual scene detection."""
        vc = self.scene_config.visual

        # Choose detector
        if vc.detector == "adaptive":
            detector = AdaptiveDetector(
                min_scene_len=vc.min_scene_len,
                min_delta_hsv=vc.min_delta_hsv,
            )
        elif vc.detector == "threshold":
            detector = ThresholdDetector(
                threshold=vc.threshold,
                min_scene_len=vc.min_scene_len,
            )
        else:  # content (default)
            detector = ContentDetector(
                threshold=vc.threshold,
                min_scene_len=vc.min_scene_len,
            )

        # Open video and detect
        video = open_video(video_path)
        scene_manager = SDSceneManager()
        scene_manager.add_detector(detector)
        scene_manager.detect_scenes(video, show_progress=False)

        scene_list = scene_manager.get_scene_list()

        scenes = []
        for i, (start, end) in enumerate(scene_list):
            start_sec = start.get_seconds()
            end_sec = end.get_seconds()

            scene = Scene(
                id=f"vis_{i:04d}",
                start_time=start_sec,
                end_time=end_sec,
                type=SegmentType.SCENE,
                detector=vc.detector,
                threshold_used=vc.threshold,
            )
            scenes.append(scene)

        video.release()
        return scenes

    async def _detect_audio_peaks(self, video_path: str, job: Job) -> List[AudioPeak]:
        """Detect audio peaks using FFmpeg astats/silencedetect."""
        ac = self.scene_config.audio
        if not ac.enabled:
            return []

        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._detect_audio_sync, video_path, ac)

    def _detect_audio_sync(self, video_path: str, ac) -> List[AudioPeak]:
        """Synchronous audio peak detection."""
        # Use FFmpeg to get audio statistics
        # We'll use a combination of silencedetect and astats
        window = ac.window_size

        # Get audio stats per window
        cmd = [
            "ffmpeg", "-y", "-i", video_path,
            "-af", f"astats=metadata=1:reset={window},ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
            "-f", "null", "-",
        ]

        # Actually, let's use a simpler approach: silencedetect + volumedetect
        # First, get silence segments
        silence_cmd = [
            "ffmpeg", "-y", "-i", video_path,
            "-af", f"silencedetect=n={ac.silence_threshold}dB:d={ac.silence_duration}",
            "-f", "null", "-",
        ]

        import subprocess
        result = subprocess.run(silence_cmd, capture_output=True, text=True, timeout=300)
        stderr = result.stderr

        # Parse silence detection output
        silences = []
        for line in stderr.split("\n"):
            if "silence_start" in line:
                parts = line.split()
                for p in parts:
                    if p.startswith("silence_start:"):
                        silences.append(float(p.split(":")[1]))
            elif "silence_end" in line:
                parts = line.split()
                for p in parts:
                    if p.startswith("silence_end:"):
                        end = float(p.split(":")[1])
                        if silences:
                            silences[-1] = (silences[-1], end)

        # Now get volume peaks using volumedetect on segments between silences
        # Or use a simpler approach: run astats on the whole file and find peaks

        peaks = []
        # Use ffmpeg to get frame-level RMS
        cmd = [
            "ffmpeg", "-y", "-i", video_path,
            "-af", "astats=metadata=1:reset=0.5,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
            "-f", "null", "-",
        ]

        # This is getting complex. Let's use a simpler but effective approach:
        # Run ffmpeg with ebur128 or volumedetect for overall stats, then
        # sample at intervals for peaks

        # Actually, let's use a more practical approach:
        # 1. Get total duration
        # 2. Sample volume at regular intervals
        # 3. Find peaks above threshold

        return self._find_audio_peaks_simple(video_path, ac)

    def _find_audio_peaks_simple(self, video_path: str, ac) -> List[AudioPeak]:
        """Simple but effective audio peak detection."""
        import subprocess

        # Get duration first
        cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=noprint_wrappers=1:nokey=1", video_path]
        result = subprocess.run(cmd, capture_output=True, text=True)
        try:
            duration = float(result.stdout.strip())
        except:
            duration = 0

        if duration <= 0:
            return []

        # Sample volume every window_size seconds
        window = ac.window_size
        peaks = []

        num_samples = int(duration / window) + 1
        for i in range(num_samples):
            start = i * window
            end = min(start + window, duration)

            # Get volume for this window
            cmd = [
                "ffmpeg", "-y", "-ss", str(start), "-t", str(end - start),
                "-i", video_path,
                "-af", "volumedetect",
                "-f", "null", "-",
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)

            # Parse output
            mean_db = -60.0
            max_db = -60.0
            for line in result.stderr.split("\n"):
                if "mean_volume:" in line:
                    mean_db = float(line.split(":")[1].strip().replace(" dB", ""))
                elif "max_volume:" in line:
                    max_db = float(line.split(":")[1].strip().replace(" dB", ""))

            # Check if this is a peak
            if max_db > ac.peak_threshold:
                peaks.append(AudioPeak(
                    start=start,
                    end=end,
                    peak_db=max_db,
                    avg_db=mean_db,
                    energy_score=(max_db - mean_db) * (end - start),
                ))

        # Merge nearby peaks
        merged = []
        for peak in peaks:
            if merged and peak.start - merged[-1].end < 2.0:
                # Extend previous peak
                merged[-1].end = peak.end
                merged[-1].peak_db = max(merged[-1].peak_db, peak.peak_db)
                merged[-1].energy_score += peak.energy_score
            else:
                merged.append(peak)

        return merged

    def _merge_scenes(self, visual_scenes: List[Scene], audio_peaks: List[AudioPeak], job: Job) -> List[Scene]:
        """Merge visual scenes with audio peaks."""
        merge_cfg = self.scene_config.merge
        all_segments = []

        # Add visual scenes
        for s in visual_scenes:
            all_segments.append(("visual", s))

        # Add audio peaks as segments
        for i, ap in enumerate(audio_peaks):
            scene = Scene(
                id=f"aud_{i:04d}",
                start_time=ap.start,
                end_time=ap.end,
                duration=ap.end - ap.start,
                type=SegmentType.AUDIO_PEAK,
                score=ap.energy_score,
                peak_volume_db=ap.peak_db,
                avg_volume_db=ap.avg_db,
            )
            all_segments.append(("audio", scene))

        # Sort by start time
        all_segments.sort(key=lambda x: x[1].start_time)

        # Merge overlapping/adjacent segments
        merged = []
        for seg_type, seg in all_segments:
            if not merged:
                merged.append(seg)
                continue

            last = merged[-1]
            gap = seg.start_time - last.end_time

            if gap <= merge_cfg.max_gap:
                # Merge
                last.end_time = max(last.end_time, seg.end_time)
                last.duration = last.end_time - last.start_time
                last.type = SegmentType.HIGHLIGHT  # Merged = highlight candidate
                # Boost score if both visual and audio
                if seg_type == "audio" and last.type == SegmentType.SCENE:
                    last.score += seg.score
            else:
                merged.append(seg)

        return merged

    def _filter_scenes(self, scenes: List[Scene], job: Job) -> List[Scene]:
        """Filter scenes by duration and quality."""
        merge_cfg = self.scene_config.merge
        filtered = []

        for s in scenes:
            # Duration filter
            if s.duration < merge_cfg.min_segment_duration:
                continue
            if s.duration > merge_cfg.max_segment_duration:
                # Split long scenes at midpoint
                mid = s.start_time + s.duration / 2
                s1 = Scene(
                    id=s.id + "a",
                    start_time=s.start_time,
                    end_time=mid,
                    type=s.type,
                    score=s.score,
                    detector=s.detector,
                    threshold_used=s.threshold_used,
                )
                s2 = Scene(
                    id=s.id + "b",
                    start_time=mid,
                    end_time=s.end_time,
                    type=s.type,
                    score=s.score,
                    detector=s.detector,
                    threshold_used=s.threshold_used,
                )
                filtered.extend([s1, s2])
                continue

            filtered.append(s)

        return filtered

    async def _analyze_scenes(self, scenes: List[Scene], video_path: str, job: Job) -> List[Scene]:
        """Analyze each scene: face detection, perceptual hash, speech density."""
        # For now, do basic analysis in parallel batches
        analyzed = []

        for scene in scenes:
            # Get perceptual hash of middle frame
            scene.perceptual_hash = await self._get_perceptual_hash(video_path, scene)

            # Check for faces
            scene.has_face, scene.face_boxes = await self._detect_faces(video_path, scene)

            # Estimate speech density (will be refined after transcription)
            scene.speech_density = 0.0  # Placeholder

            analyzed.append(scene)

        return analyzed

    async def _get_perceptual_hash(self, video_path: str, scene: Scene) -> str:
        """Get perceptual hash of scene's middle frame."""
        try:
            import imagehash
            from PIL import Image

            mid_time = scene.start_time + scene.duration / 2

            # Extract frame
            cmd = [
                "ffmpeg", "-y", "-ss", str(mid_time), "-i", video_path,
                "-vframes", "1", "-f", "image2pipe", "-vcodec", "ppm", "-",
            ]
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            stdout, _ = await proc.communicate()

            if proc.returncode == 0 and stdout:
                img = Image.open(io.BytesIO(stdout))
                img = img.resize((64, 64), Image.LANCZOS).convert("L")
                return str(imagehash.phash(img))
        except Exception:
            pass
        return ""

    async def _detect_faces(self, video_path: str, scene: Scene) -> Tuple[bool, List[Dict]]:
        """Detect faces in scene using OpenCV (fast, no MediaPipe yet)."""
        try:
            mid_time = scene.start_time + scene.duration / 2

            # Extract frame
            cmd = [
                "ffmpeg", "-y", "-ss", str(mid_time), "-i", video_path,
                "-vframes", "1", "-f", "image2pipe", "-vcodec", "ppm", "-",
            ]
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            stdout, _ = await proc.communicate()

            if proc.returncode != 0 or not stdout:
                return False, []

            # Decode with OpenCV
            nparr = np.frombuffer(stdout, np.uint8)
            img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

            if img is None:
                return False, []

            # Use Haar cascade (fast, built-in)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            face_cascade = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            )
            faces = face_cascade.detectMultiScale(gray, 1.1, 4)

            face_boxes = []
            for (x, y, w, h) in faces:
                face_boxes.append({
                    "x": float(x) / img.shape[1],
                    "y": float(y) / img.shape[0],
                    "w": float(w) / img.shape[1],
                    "h": float(h) / img.shape[0],
                })

            return len(faces) > 0, face_boxes

        except Exception:
            return False, []


import io


async def detect_scenes(job: Job, config_path: Optional[str] = None) -> List[Scene]:
    """Convenience function to run scene detection."""
    detector = SceneDetector(config_path)
    return await detector.detect(job)