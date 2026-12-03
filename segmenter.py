"""
Highlight segmenter module for Auto-Reels Pipeline.
Scores and selects the best segments for Reel creation.
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import imagehash
from PIL import Image

from .config import get_config
from .models import Job, JobStatus, Scene, Highlight, SegmentType, TemplateStyle
from .database import get_database, log


@dataclass
class ScoredSegment:
    """Segment with computed score."""
    scene: Scene
    score: float
    breakdown: Dict[str, float]


class Segmenter:
    """Scores and selects highlights from detected scenes."""

    def __init__(self, config_path: Optional[str] = None):
        self.config = get_config(config_path)
        self.seg_config = self.config.segmenter
        self.weights = self.seg_config.scoring_weights
        self.keywords = set(k.lower() for k in self.seg_config.keywords_boost)

    async def segment(self, job: Job) -> List[Highlight]:
        """
        Score scenes and select top highlights.

        Returns:
            List of Highlight objects ready for transcription/composition
        """
        db = await get_database()

        await db.update_job_status(job.id, JobStatus.SEGMENTING, current_step="segmenting", progress=0.4)
        await log(job.id, "segmenter", "INFO", f"Scoring {len(job.scenes)} scenes")

        if not job.scenes:
            await log(job.id, "segmenter", "WARNING", "No scenes to segment")
            return []

        # Score all scenes
        scored = await self._score_scenes(job.scenes, job)

        # Sort by score descending
        scored.sort(key=lambda x: x.score, reverse=True)

        # Select top N above threshold
        selected = []
        for i, item in enumerate(scored):
            if item.score < self.seg_config.min_score_threshold:
                break
            if len(selected) >= self.seg_config.max_highlights_per_live:
                break

            highlight = self._create_highlight(item.scene, job, item.score, i + 1)
            selected.append(highlight)

        # Deduplicate visually similar highlights
        deduplicated = self._deduplicate_highlights(selected)

        job.highlights = deduplicated
        job.status = JobStatus.SEGMENTED
        job.progress = 0.45

        await db.update_job(job)
        await log(job.id, "segmenter", "INFO",
            f"Selected {len(deduplicated)} highlights (from {len(scored)} scored)")

        return deduplicated

    async def _score_scenes(self, scenes: List[Scene], job: Job) -> List[ScoredSegment]:
        """Score all scenes based on multiple heuristics."""
        scored = []

        # Pre-compute perceptual hashes for deduplication
        hashes = [s.perceptual_hash for s in scenes if s.perceptual_hash]

        for scene in scenes:
            breakdown = {}

            # 1. Duration score (ideal 30-60s)
            dur_score = self._score_duration(scene.duration)
            breakdown["duration_ideal"] = dur_score * self.weights.get("duration_ideal", 0)

            # 2. Audio peak score
            audio_score = self._score_audio(scene)
            breakdown["audio_peak"] = audio_score * self.weights.get("audio_peak", 0)

            # 3. Scene change rate (action density)
            action_score = self._score_action(scene)
            breakdown["scene_change_rate"] = action_score * self.weights.get("scene_change_rate", 0)

            # 4. Keyword match in title/description
            keyword_score = self._score_keywords(scene, job)
            breakdown["keyword_match"] = keyword_score * self.weights.get("keyword_match", 0)

            # 5. Visual novelty (penalize similar to others)
            novelty_score = self._score_novelty(scene, hashes)
            breakdown["visual_novelty"] = novelty_score * self.weights.get("visual_novelty", 0)

            # 6. Speech density (will be refined after transcription)
            speech_score = scene.speech_density / 5.0 if scene.speech_density > 0 else 0.5
            breakdown["speech_density"] = speech_score * self.weights.get("speech_density", 0)

            # 6. Face presence bonus
            face_bonus = 5.0 if scene.has_face else 0.0
            breakdown["face_presence"] = face_bonus

            # Total score
            total = sum(breakdown.values())

            scored.append(ScoredSegment(scene=scene, score=total, breakdown=breakdown))

        return scored

    def _score_duration(self, duration: float) -> float:
        """Score based on duration (ideal 30-60s for Reels)."""
        if 30 <= duration <= 60:
            return 1.0
        elif 15 <= duration < 30:
            return 0.7
        elif 60 < duration <= 90:
            return 0.8
        elif 90 < duration <= 120:
            return 0.5
        else:
            return 0.2

    def _score_audio(self, scene: Scene) -> float:
        """Score based on audio energy."""
        # Peak volume indicates excitement
        peak = scene.peak_volume_db
        if peak > -5:
            return 1.0
        elif peak > -10:
            return 0.8
        elif peak > -15:
            return 0.5
        elif peak > -20:
            return 0.3
        else:
            return 0.1

    def _score_action(self, scene: Scene) -> float:
        """Score based on visual change rate (proxy for action)."""
        # Scenes detected by content detector with high threshold = more change
        if scene.detector == "content" and scene.threshold_used > 30:
            return 1.0
        elif scene.detector == "adaptive":
            return 0.8
        return 0.5

    def _score_keywords(self, scene: Scene, job: Job) -> float:
        """Score based on keywords in metadata."""
        if not job.metadata:
            return 0.0

        text = f"{job.metadata.title} {job.metadata.description}".lower()
        matches = sum(1 for kw in self.keywords if kw in text)
        return min(matches * 0.2, 1.0)

    def _score_novelty(self, scene: Scene, all_hashes: List[str]) -> float:
        """Penalize visually similar scenes."""
        if not scene.perceptual_hash or not all_hashes:
            return 0.0

        try:
            current_hash = imagehash.hex_to_hash(scene.perceptual_hash)
            min_diff = min(
                current_hash - imagehash.hex_to_hash(h)
                for h in all_hashes if h != scene.perceptual_hash
            )
            # Lower diff = more similar = penalty
            if min_diff < 5:
                return -1.0  # Strong penalty
            elif min_diff < 10:
                return -0.5
            return 0.0
        except Exception:
            return 0.0

    def _create_highlight(self, scene: Scene, job: Job, score: float, rank: int) -> Highlight:
        """Create Highlight from scored scene."""
        # Generate title from metadata
        title = ""
        if job.metadata:
            title = job.metadata.title[:80]

        return Highlight(
            scene_id=scene.id,
            source_video=job.downloaded_video_path,
            start_time=scene.start_time,
            end_time=scene.end_time,
            score=score,
            rank=rank,
            title=title,
            template=self._select_template(job),
        )

    def _select_template(self, job: Job) -> TemplateStyle:
        """Select template based on content/category."""
        if not job.metadata:
            return TemplateStyle.DEFAULT

        title_lower = job.metadata.title.lower()
        tags_lower = [t.lower() for t in job.metadata.tags]
        all_text = f"{title_lower} {' '.join(tags_lower)}"

        # Gaming keywords
        gaming_kw = ["game", "gaming", "gameplay", "stream", "live", "fps", "moba",
                     "battle royale", "valorant", "cs", "lol", "dota", "fortnite",
                     "minecraft", "roblox", "apex", "warzone"]
        if any(kw in all_text for kw in gaming_kw):
            return TemplateStyle.GAMING

        # Podcast keywords
        podcast_kw = ["podcast", "entrevista", "conversa", "talk", "episódio",
                      "convidado", "debate", "opinião"]
        if any(kw in all_text for kw in podcast_kw):
            return TemplateStyle.PODCAST

        # Reaction keywords
        reaction_kw = ["reaction", "react", "assistindo", "vendo", "primeira vez",
                       "trailer", "clipe", "mv", "music video"]
        if any(kw in all_text for kw in reaction_kw):
            return TemplateStyle.REACTION

        return TemplateStyle.DEFAULT

    def _deduplicate_highlights(self, highlights: List[Highlight]) -> List[Highlight]:
        """Remove visually similar highlights."""
        if len(highlights) <= 1:
            return highlights

        unique = [highlights[0]]

        for h in highlights[1:]:
            # Check against already selected
            is_duplicate = False
            for u in unique:
                if self._are_similar(h, u):
                    is_duplicate = True
                    break

            if not is_duplicate:
                unique.append(h)

        return unique

    def _are_similar(self, h1: Highlight, h2: Highlight) -> bool:
        """Check if two highlights are visually similar."""
        # Time overlap check
        if h1.start_time < h2.end_time and h2.start_time < h1.end_time:
            overlap = min(h1.end_time, h2.end_time) - max(h1.start_time, h2.start_time)
            if overlap > 5.0:  # More than 5s overlap
                return True

        # Could add perceptual hash comparison here if we store it
        return False


async def segment_job(job: Job, config_path: Optional[str] = None) -> List[Highlight]:
    """Convenience function to segment a job."""
    segmenter = Segmenter(config_path)
    return await segmenter.segment(job)