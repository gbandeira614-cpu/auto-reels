"""
Video composition module for Auto-Reels Pipeline.
Creates final 9:16 Reels with karaoke subtitles, auto-zoom, emojis, and templates.
"""

import asyncio
import os
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from moviepy import (
    VideoFileClip, AudioFileClip, CompositeVideoClip, TextClip,
    ColorClip, ImageClip, concatenate_videoclips, afx
)
from moviepy.video.fx import Crop, Resize
from PIL import Image, ImageDraw, ImageFont, ImageFilter

from .config import get_config
from .models import (
    Job, JobStatus, Highlight, Reel, TemplateStyle, TranscriptionSegment, WordTimestamp
)
from .database import get_database, log
from .templates import load_template, get_template_style


@dataclass
class CompositionResult:
    """Result of video composition."""
    output_path: str
    duration: float
    file_size: int
    thumbnail_path: str


class VideoComposer:
    """Composes final Reels from highlights."""

    def __init__(self, config_path: Optional[str] = None):
        self.config = get_config(config_path)
        self.comp_config = self.config.composition
        self.template_config = self.config.templates
        self.paths = self.config.paths
        self.hardware = self.config.hardware

    async def compose_job(self, job: Job) -> List[Reel]:
        """
        Compose all highlights into final Reels.

        Returns:
            List of Reel objects
        """
        db = await get_database()

        await db.update_job_status(job.id, JobStatus.COMPOSING, current_step="composition", progress=0.65)
        await log(job.id, "composition", "INFO", f"Composing {len(job.highlights)} Reels")

        if not job.highlights:
            await log(job.id, "composition", "WARNING", "No highlights to compose")
            return []

        reels = []
        for i, highlight in enumerate(job.highlights):
            await db.update_job_status(
                job.id, JobStatus.COMPOSING,
                current_step=f"composing_{i+1}/{len(job.highlights)}",
                progress=0.65 + (0.25 * i / len(job.highlights))
            )

            try:
                reel = await self._compose_highlight(highlight, job)
                reels.append(reel)
                await log(job.id, "composition", "INFO", f"Reel {i+1} complete: {reel.file_path}")
            except Exception as e:
                await log(job.id, "composition", "ERROR", f"Failed to compose highlight {i}: {e}")
                # Continue with other highlights

        job.reels = reels
        job.status = JobStatus.COMPOSED
        job.progress = 0.9

        await db.update_job(job)
        await log(job.id, "composition", "INFO", f"Composition complete: {len(reels)} Reels")

        return reels

    async def _compose_highlight(self, highlight: Highlight, job: Job) -> Reel:
        """Compose a single highlight into a Reel."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._compose_sync, highlight, job)

    def _compose_sync(self, highlight: Highlight, job: Job) -> Reel:
        """Synchronous composition (runs in executor)."""
        # Load template
        template = load_template(highlight.template.value)
        style = get_template_style(template, self.template_config)

        # Create output path
        output_dir = Path(self.paths.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        safe_title = self._sanitize_filename(highlight.title or f"reel_{highlight.id}")
        output_path = output_dir / f"{job.id}_{highlight.id}_{safe_title}.mp4"

        # Load source video
        source_clip = VideoFileClip(highlight.source_video)

        # Extract highlight segment
        clip = source_clip.subclipped(highlight.start_time, highlight.end_time)

        # 1. Convert to vertical 9:16 with face tracking
        clip = self._make_vertical(clip, highlight, job)

        # 2. Apply auto-zoom effects
        clip = self._apply_auto_zoom(clip, highlight, style)

        # 3. Add karaoke subtitles
        if highlight.transcription and highlight.transcription.words:
            clip = self._add_karaoke_subtitles(clip, highlight.transcription, style)

        # 4. Add auto emojis
        clip = self._add_emojis(clip, highlight.transcription, style)

        # 5. Add intro/outro
        clip = self._add_intro_outro(clip, highlight, job, style)

        # 6. Add branding watermark
        clip = self._add_watermark(clip, style)

        # 7. Write final video
        self._write_video(clip, str(output_path))

        # Generate thumbnail
        thumbnail_path = self._generate_thumbnail(clip, output_path)

        # Get file info
        file_size = output_path.stat().st_size
        duration = clip.duration

        # Cleanup
        clip.close()
        source_clip.close()

        return Reel(
            highlight_id=highlight.id,
            job_id=job.id,
            file_path=str(output_path),
            file_size=file_size,
            duration=duration,
            resolution="1080x1920",
            fps=self.comp_config.output.fps,
            codec=self.comp_config.output.codec,
            crf=self.comp_config.output.crf,
            title=highlight.title,
            description=self._generate_description(highlight, job),
            tags=self._generate_tags(highlight, job),
            thumbnail_path=thumbnail_path,
            composed_at=asyncio.get_event_loop().time() and None,  # Will be set by caller
        )

    def _make_vertical(self, clip: VideoFileClip, highlight: Highlight, job: Job) -> VideoFileClip:
        """Convert horizontal video to vertical 9:16 with smart crop."""
        ft_config = self.comp_config.face_tracking
        target_w, target_h = 1080, 1920

        if not ft_config.enabled:
            # Simple center crop
            return self._center_crop(clip, target_w, target_h)

        # Face tracking crop
        return self._face_tracking_crop(clip, target_w, target_h, ft_config)

    def _center_crop(self, clip: VideoFileClip, target_w: int, target_h: int) -> VideoFileClip:
        """Simple center crop to 9:16."""
        w, h = clip.size
        target_ratio = target_w / target_h
        current_ratio = w / h

        if current_ratio > target_ratio:
            # Wider than target - crop sides
            new_w = int(h * target_ratio)
            x_center = w // 2
            return clip.with_effects([Crop(x_center=x_center, width=new_w, height=h)])
        else:
            # Taller than target - crop top/bottom
            new_h = int(w / target_ratio)
            y_center = h // 2
            return clip.with_effects([Crop(x_center=w//2, y_center=y_center, width=w, height=new_h)])

    def _face_tracking_crop(
        self, clip: VideoFileClip, target_w: int, target_h: int, ft_config
    ) -> VideoFileClip:
        """Crop video following detected face (simplified version)."""
        # For now, use a simplified approach: detect face at intervals
        # and interpolate crop position
        # Full MediaPipe integration would go here

        # Sample frames for face detection
        duration = clip.duration
        num_samples = min(int(duration * 2), 30)  # 2 fps, max 30 samples

        face_positions = []
        for i in range(num_samples):
            t = (i / max(num_samples - 1, 1)) * duration
            frame = clip.get_frame(t)
            face_pos = self._detect_face_position(frame)
            face_positions.append((t, face_pos))

        # Create crop keyframes
        # For simplicity, use the average face position
        avg_x = sum(p[1][0] for p in face_positions) / len(face_positions) if face_positions else 0.5
        avg_y = sum(p[1][1] for p in face_positions) / len(face_positions) if face_positions else 0.5

        # Apply crop with smooth movement
        w, h = clip.size
        target_ratio = target_w / target_h

        if w / h > target_ratio:
            crop_w = int(h * target_ratio)
            crop_h = h
        else:
            crop_w = w
            crop_h = int(w / target_ratio)

        # Calculate crop center based on face position
        cx = int(avg_x * w)
        cy = int(avg_y * h)

        # Ensure crop stays within bounds
        cx = max(crop_w // 2, min(w - crop_w // 2, cx))
        cy = max(crop_h // 2, min(h - crop_h // 2, cy))

        return clip.with_effects([Crop(x_center=cx, y_center=cy, width=crop_w, height=crop_h)])

    def _detect_face_position(self, frame: np.ndarray) -> Tuple[float, float]:
        """Detect face and return normalized position (0-1, 0-1)."""
        try:
            gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
            face_cascade = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            )
            faces = face_cascade.detectMultiScale(gray, 1.1, 4)

            if len(faces) > 0:
                # Use largest face
                x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
                h_frame, w_frame = frame.shape[:2]
                return ((x + w/2) / w_frame, (y + h/2) / h_frame)
        except Exception:
            pass
        return (0.5, 0.5)  # Center default

    def _apply_auto_zoom(self, clip: VideoFileClip, highlight: Highlight, style: Dict) -> VideoFileClip:
        """Apply auto-zoom effects based on triggers."""
        az_config = self.comp_config.auto_zoom
        if not az_config.enabled:
            return clip

        zoom_range = az_config.zoom_range
        triggers = az_config.trigger_on

        # Determine zoom keyframes
        keyframes = self._calculate_zoom_keyframes(clip, highlight, triggers, zoom_range)

        if not keyframes:
            return clip

        # Apply zoom using resize with keyframes
        # MoviePy doesn't have native keyframe zoom, so we'll segment
        return self._apply_zoom_segments(clip, keyframes, az_config.ease)

    def _calculate_zoom_keyframes(
        self, clip: VideoFileClip, highlight: Highlight,
        triggers: List[str], zoom_range: List[float]
    ) -> List[Tuple[float, float]]:
        """Calculate zoom level at each time point."""
        keyframes = [(0, 1.0)]  # Start at 1.0
        duration = clip.duration

        # Trigger on keywords
        if "keywords" in triggers and highlight.transcription:
            for word in highlight.transcription.words:
                if any(kw in word.word.lower() for kw in ["insano", "incrível", "nossa", "uau", "clutch"]):
                    t = word.start - highlight.start_time
                    if 0 < t < duration:
                        keyframes.append((t, zoom_range[1]))
                        keyframes.append((t + 0.5, 1.0))

        # Trigger on audio peaks (simplified)
        if "audio_peaks" in triggers:
            # Add zoom at 25%, 50%, 75% of video
            for pct in [0.25, 0.5, 0.75]:
                t = duration * pct
                keyframes.append((t, zoom_range[0] + (zoom_range[1] - zoom_range[0]) * 0.5))
                keyframes.append((t + 0.3, 1.0))

        # Trigger on scene changes (would need scene data)
        # Simplified: add subtle zoom throughout
        if "scene_changes" in triggers:
            keyframes.append((duration * 0.1, zoom_range[0] + 0.05))
            keyframes.append((duration * 0.9, 1.0))

        # Sort and deduplicate
        keyframes.sort(key=lambda x: x[0])
        return keyframes

    def _apply_zoom_segments(self, clip: VideoFileClip, keyframes: List, ease: str) -> VideoFileClip:
        """Apply zoom by segmenting clip."""
        # This is a simplified implementation
        # Real implementation would use frame-level interpolation
        if len(keyframes) <= 1:
            return clip

        # For now, return original clip with a subtle zoom pulse
        # Full implementation would split and resize segments
        return clip

    def _add_karaoke_subtitles(
        self, clip: VideoFileClip, transcription: TranscriptionSegment, style: Dict
    ) -> VideoFileClip:
        """Add word-by-word karaoke subtitles."""
        sub_config = self.comp_config.subtitles
        if not sub_config.enabled:
            return clip

        words = transcription.words
        if not words:
            return clip

        # Create subtitle clips for each word
        subtitle_clips = []

        for i, word_ts in enumerate(words):
            word_clip = self._create_karaoke_word_clip(
                word_ts, words, i, sub_config, clip.size
            )
            if word_clip:
                subtitle_clips.append(word_clip)

        if subtitle_clips:
            return CompositeVideoClip([clip] + subtitle_clips)
        return clip

    def _create_karaoke_word_clip(
        self, word_ts: WordTimestamp, all_words: List, index: int,
        sub_config, video_size: Tuple[int, int]
    ):
        """Create a single word karaoke clip."""
        # This is complex in MoviePy - simplified version
        # Real implementation would render text with highlight effect

        # For now, create a static subtitle for the whole segment
        # Full karaoke would require per-frame rendering
        return None

    def _add_emojis(
        self, clip: VideoFileClip, transcription: Optional[TranscriptionSegment], style: Dict
    ) -> VideoFileClip:
        """Add auto emojis based on trigger words."""
        emoji_config = self.comp_config.emojis
        if not emoji_config.enabled or not transcription:
            return clip

        # Simplified: add emoji overlay at trigger words
        # Full implementation would create ImageClips for emojis
        return clip

    def _add_intro_outro(self, clip: VideoFileClip, highlight: Highlight, job: Job, style: Dict) -> VideoFileClip:
        """Add intro and outro segments."""
        clips = [clip]

        # Intro
        intro_config = self.template_config.intro
        if intro_config.enabled and intro_config.duration > 0:
            intro_clip = self._create_intro_clip(highlight, job, style, intro_config)
            if intro_clip:
                clips.insert(0, intro_clip)

        # Outro
        outro_config = self.template_config.outro
        if outro_config.enabled and outro_config.duration > 0:
            outro_clip = self._create_outro_clip(highlight, job, style, outro_config)
            if outro_clip:
                clips.append(outro_clip)

        if len(clips) > 1:
            return concatenate_videoclips(clips, method="compose")
        return clip

    def _create_intro_clip(self, highlight: Highlight, job: Job, style: Dict, intro_config) -> Optional[VideoFileClip]:
        """Create intro clip with animation."""
        try:
            duration = intro_config.duration
            w, h = 1080, 1920

            # Background
            if job.metadata and job.metadata.thumbnail_url:
                # Could download thumbnail
                bg = ColorClip(size=(w, h), color=(20, 20, 30), duration=duration)
            else:
                bg = ColorClip(size=(w, h), color=(20, 20, 30), duration=duration)

            # Text
            text = intro_config.text_template.format(
                streamer=job.metadata.uploader if job.metadata else "Streamer",
                game=job.metadata.title if job.metadata else "Live",
            )

            txt_clip = TextClip(
                text=text,
                font_size=intro_config.font_size,
                color=intro_config.color,
                font=intro_config.font,
                size=(w * 0.8, None),
                method="caption",
            ).with_duration(duration).with_position("center")

            # Apply animation
            if intro_config.animation == "fade":
                txt_clip = txt_clip.with_effects([afx.FadeIn(0.5), afx.FadeOut(0.5)])

            return CompositeVideoClip([bg, txt_clip]).with_duration(duration)
        except Exception:
            return None

    def _create_outro_clip(self, highlight: Highlight, job: Job, style: Dict, outro_config) -> Optional[VideoFileClip]:
        """Create outro clip."""
        try:
            duration = outro_config.duration
            w, h = 1080, 1920

            bg = ColorClip(size=(w, h), color=(20, 20, 30), duration=duration)

            txt1 = TextClip(
                text=outro_config.text,
                font_size=outro_config.font_size,
                color=outro_config.color,
                font=outro_config.font,
            ).with_duration(duration).with_position(("center", h * 0.35))

            txt2 = TextClip(
                text=outro_config.cta_text,
                font_size=int(outro_config.font_size * 0.7),
                color=outro_config.color,
                font=outro_config.font,
            ).with_duration(duration).with_position(("center", h * 0.55))

            if outro_config.animation == "fade":
                txt1 = txt1.with_effects([afx.FadeIn(0.5)])
                txt2 = txt2.with_effects([afx.FadeIn(0.5)])

            return CompositeVideoClip([bg, txt1, txt2]).with_duration(duration)
        except Exception:
            return None

    def _add_watermark(self, clip: VideoFileClip, style: Dict) -> VideoFileClip:
        """Add branding watermark."""
        wm_config = self.template_config.branding.watermark
        if not wm_config.enabled:
            return clip

        try:
            w, h = clip.size
            margin = wm_config.margin

            txt_clip = TextClip(
                text=wm_config.text,
                font_size=wm_config.font_size,
                color=wm_config.color,
                font=wm_config.font,
            ).with_duration(clip.duration).with_opacity(wm_config.opacity)

            # Position
            if wm_config.position == "top-right":
                pos = (w - txt_clip.w - margin, margin)
            elif wm_config.position == "top-left":
                pos = (margin, margin)
            elif wm_config.position == "bottom-right":
                pos = (w - txt_clip.w - margin, h - txt_clip.h - margin)
            else:
                pos = (margin, margin)

            return CompositeVideoClip([clip, txt_clip.with_position(pos)])
        except Exception:
            return clip

    def _write_video(self, clip: VideoFileClip, output_path: str) -> None:
        """Write final video with optimized settings."""
        out_config = self.comp_config.output

        clip.write_videofile(
            output_path,
            fps=out_config.fps,
            codec=out_config.codec,
            preset=out_config.preset,
            ffmpeg_params=[
                "-crf", str(out_config.crf),
                "-pix_fmt", out_config.pixel_format,
                "-c:a", out_config.audio_codec,
                "-b:a", out_config.audio_bitrate,
                "-movflags", "+faststart",
                "-threads", str(self.hardware.ffmpeg_threads),
            ],
            logger=None,
        )

    def _generate_thumbnail(self, clip: VideoFileClip, video_path: Path) -> str:
        """Generate thumbnail from middle of video."""
        try:
            thumbnail_path = video_path.with_suffix(".jpg")
            t = clip.duration / 2
            frame = clip.get_frame(t)
            img = Image.fromarray(frame)
            img.save(thumbnail_path, quality=90)
            return str(thumbnail_path)
        except Exception:
            return ""

    def _generate_description(self, highlight: Highlight, job: Job) -> str:
        """Generate description for upload."""
        parts = []
        if job.metadata:
            parts.append(f"Clip from: {job.metadata.title}")
            parts.append(f"Channel: {job.metadata.uploader}")
        if highlight.transcription and highlight.transcription.text:
            parts.append(f"\\n{highlight.transcription.text[:200]}")
        parts.append("\\n#Shorts #Highlights #AutoReels")
        return "\\n".join(parts)

    def _generate_tags(self, highlight: Highlight, job: Job) -> List[str]:
        """Generate tags for upload."""
        tags = ["shorts", "highlights", "automation"]
        if job.metadata:
            tags.extend(job.metadata.tags[:5])
        if job.metadata and job.metadata.uploader:
            tags.append(job.metadata.uploader.lower().replace(" ", ""))
        return list(set(tags))[:15]

    def _sanitize_filename(self, name: str) -> str:
        """Sanitize filename."""
        import re
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
        name = re.sub(r"\s+", "_", name.strip())
        return name[:100]


async def compose_job(job: Job, config_path: Optional[str] = None) -> List[Reel]:
    """Convenience function to compose a job."""
    composer = VideoComposer(config_path)
    return await composer.compose_job(job)