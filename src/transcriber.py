"""
Transcription module using faster-whisper (CTranslate2).
Provides word-level timestamps for karaoke subtitles.
"""

import asyncio
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from faster_whisper import WhisperModel

from .config import get_config
from .models import (
    Job, JobStatus, Highlight, TranscriptionSegment, WordTimestamp
)
from .database import get_database, log


@dataclass
class TranscriptionResult:
    """Result of transcription."""
    segments: List[TranscriptionSegment]
    language: str
    duration: float


class Transcriber:
    """Transcribes audio using faster-whisper."""

    def __init__(self, config_path: Optional[str] = None):
        self.config = get_config(config_path)
        self.trans_config = self.config.transcription
        self.hardware = self.config.hardware
        self._model: Optional[WhisperModel] = None

    def _get_model(self) -> WhisperModel:
        """Lazy load Whisper model."""
        if self._model is None:
            self._model = WhisperModel(
                self.trans_config.model,
                device=self.trans_config.device,
                compute_type=self.trans_config.compute_type,
                download_root=self.config.paths.cache_dir,
                cpu_threads=self.hardware.whisper_threads,
                num_workers=1,
            )
        return self._model

    async def transcribe_highlights(self, job: Job) -> List[Highlight]:
        """
        Transcribe all highlights in a job.

        Returns:
            Updated highlights with transcription
        """
        db = await get_database()

        await db.update_job_status(job.id, JobStatus.TRANSCRIBING, current_step="transcription", progress=0.5)
        await log(job.id, "transcription", "INFO", f"Transcribing {len(job.highlights)} highlights")

        if not job.highlights:
            await log(job.id, "transcription", "WARNING", "No highlights to transcribe")
            return []

        # Process highlights sequentially (Whisper is CPU intensive)
        # But we can parallelize across highlights if we have multiple CPU cores
        semaphore = asyncio.Semaphore(1)  # Limit to 1 concurrent transcription

        async def transcribe_one(highlight: Highlight) -> Highlight:
            async with semaphore:
                return await self._transcribe_highlight(highlight, job)

        tasks = [transcribe_one(h) for h in job.highlights]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Handle results
        updated_highlights = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                await log(job.id, "transcription", "ERROR",
                    f"Transcription failed for highlight {i}: {result}")
                # Keep original highlight without transcription
                updated_highlights.append(job.highlights[i])
            else:
                updated_highlights.append(result)

        job.highlights = updated_highlights
        job.status = JobStatus.TRANSCRIBED
        job.progress = 0.6

        await db.update_job(job)
        await log(job.id, "transcription", "INFO", "Transcription complete")

        return updated_highlights

    async def _transcribe_highlight(self, highlight: Highlight, job: Job) -> Highlight:
        """Transcribe a single highlight."""
        loop = asyncio.get_event_loop()

        # Extract audio segment for this highlight
        audio_path = await self._extract_highlight_audio(highlight, job)

        try:
            # Run transcription in executor
            result = await loop.run_in_executor(
                None, self._transcribe_sync, audio_path
            )

            # Convert to our format
            transcription = self._convert_result(result, highlight)
            highlight.transcription = transcription

            await log(job.id, "transcription", "DEBUG",
                f"Highlight {highlight.id}: {len(transcription.words)} words")

        except Exception as e:
            await log(job.id, "transcription", "ERROR",
                f"Failed to transcribe {highlight.id}: {e}")
            # Create empty transcription
            highlight.transcription = TranscriptionSegment(
                start=0, end=highlight.duration, text="", words=[]
            )
        finally:
            # Cleanup temp audio
            if audio_path != job.downloaded_audio_path:
                try:
                    os.remove(audio_path)
                except Exception:
                    pass

        return highlight

    def _transcribe_sync(self, audio_path: str) -> Tuple[List, dict]:
        """Synchronous transcription (runs in executor)."""
        model = self._get_model()

        segments, info = model.transcribe(
            audio_path,
            language=self.trans_config.language,
            beam_size=self.trans_config.beam_size,
            best_of=self.trans_config.best_of,
            patience=self.trans_config.patience,
            temperature=self.trans_config.temperature,
            compression_ratio_threshold=self.trans_config.compression_ratio_threshold,
            log_prob_threshold=self.trans_config.log_prob_threshold,
            no_speech_threshold=self.trans_config.no_speech_threshold,
            condition_on_previous_text=self.trans_config.condition_on_previous_text,
            initial_prompt=self.trans_config.initial_prompt,
            word_timestamps=self.trans_config.word_timestamps,
            prepend_punctuations=self.trans_config.prepend_punctuations,
            append_punctuations=self.trans_config.append_punctuations,
            vad_filter=self.trans_config.vad_filter,
            vad_parameters=self.trans_config.vad_parameters,
        )

        # Consume generator
        segment_list = list(segments)
        return segment_list, {
            "language": info.language,
            "language_probability": info.language_probability,
            "duration": info.duration,
        }

    def _convert_result(self, result: Tuple, highlight: Highlight) -> TranscriptionSegment:
        """Convert faster-whisper result to our format."""
        segments, info = result

        # Combine all segments into one for the highlight
        all_words = []
        full_text = ""
        seg_id = 0

        for seg in segments:
            full_text += seg.text + " "
            for word in seg.words:
                all_words.append(WordTimestamp(
                    word=word.word,
                    start=word.start,
                    end=word.end,
                    confidence=word.probability,
                ))
            seg_id += 1

        return TranscriptionSegment(
            id=0,
            start=0,
            end=highlight.duration,
            text=full_text.strip(),
            words=all_words,
            language=info["language"],
        )

    async def _extract_highlight_audio(self, highlight: Highlight, job: Job) -> str:
        """Extract audio segment for a highlight."""
        # If we have the full audio, extract the segment
        # Otherwise extract from video
        source = job.downloaded_audio_path or job.downloaded_video_path

        if not source or not os.path.exists(source):
            raise FileNotFoundError(f"Source audio not found: {source}")

        # If using full audio and highlight matches, just return it
        if source == job.downloaded_audio_path and highlight.start_time == 0:
            return source

        # Extract segment
        temp_dir = Path(self.config.paths.work_dir) / f"transcribe_{job.id}"
        temp_dir.mkdir(parents=True, exist_ok=True)

        audio_path = temp_dir / f"{highlight.id}_audio.m4a"

        cmd = [
            "ffmpeg", "-y",
            "-ss", str(highlight.start_time),
            "-t", str(highlight.duration),
            "-i", source,
            "-vn", "-acodec", "aac", "-b:a", "128k",
            "-ar", "16000", "-ac", "1",
            str(audio_path),
        ]

        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        await proc.communicate()

        if proc.returncode != 0 or not audio_path.exists():
            raise RuntimeError(f"Failed to extract audio for {highlight.id}")

        return str(audio_path)


async def transcribe_job(job: Job, config_path: Optional[str] = None) -> List[Highlight]:
    """Convenience function to transcribe a job."""
    transcriber = Transcriber(config_path)
    return await transcriber.transcribe_highlights(job)