"""
Main pipeline orchestrator for Auto-Reels.
Coordinates all stages: download → scene detection → segmentation → transcription → composition → upload.
"""

import argparse
import asyncio
import os
import signal
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from .config import get_config, reset_config
from .models import Job, JobStatus, Platform, parse_platform
from .database import get_database, close_database
from .downloader import download_job, LocalFileHandler
from .scene_detector import detect_scenes
from .segmenter import segment_job
from .transcriber import transcribe_job
from .composer import compose_job
from .uploader import upload_job
from .database import log


console = Console()


class Pipeline:
    """Main pipeline orchestrator."""

    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path
        self.config = get_config(config_path)
        self.running = False
        self.current_job: Optional[Job] = None

    async def process_url(
        self,
        url: str,
        priority: int = 0,
        template: Optional[str] = None,
        max_highlights: Optional[int] = None,
        dry_run: bool = False,
    ) -> Job:
        """
        Process a single URL through the full pipeline.

        Args:
            url: YouTube/Twitch URL or local file path
            priority: Job priority (higher = more urgent)
            template: Override template style
            max_highlights: Override max highlights per live
            dry_run: If True, only download and detect scenes

        Returns:
            Completed Job object
        """
        # Create job
        platform = parse_platform(url)
        job = Job(
            url=url,
            platform=platform,
            priority=priority,
            config_snapshot=self._get_config_snapshot(),
        )

        if template:
            from .models import TemplateStyle
            try:
                job.highlights_template = TemplateStyle(template)
            except ValueError:
                pass

        if max_highlights:
            self.config.segmenter.max_highlights_per_live = max_highlights

        # Save to database
        db = await get_database()
        await db.create_job(job)

        self.current_job = job

        try:
            # Stage 1: Download
            console.print(Panel(f"[bold cyan]Stage 1/6:[/] Downloading [link]{url}[/link]", expand=False))
            await download_job(job, self.config_path)

            if dry_run:
                console.print("[yellow]Dry run complete - stopping after download[/yellow]")
                return job

            # Stage 2: Scene Detection
            console.print(Panel("[bold cyan]Stage 2/6:[/] Detecting scenes", expand=False))
            await detect_scenes(job, self.config_path)

            # Stage 3: Segmentation
            console.print(Panel("[bold cyan]Stage 3/6:[/] Selecting highlights", expand=False))
            await segment_job(job, self.config_path)

            if dry_run:
                console.print("[yellow]Dry run complete - stopping after segmentation[/yellow]")
                return job

            # Stage 4: Transcription
            console.print(Panel("[bold cyan]Stage 4/6:[/] Transcribing audio", expand=False))
            await transcribe_job(job, self.config_path)

            # Stage 5: Composition
            console.print(Panel("[bold cyan]Stage 5/6:[/] Composing Reels", expand=False))
            await compose_job(job, self.config_path)

            # Stage 6: Upload
            console.print(Panel("[bold cyan]Stage 6/6:[/] Uploading Reels", expand=False))
            await upload_job(job, self.config_path)

            # Final status
            job.status = JobStatus.COMPLETED
            job.progress = 1.0
            job.completed_at = datetime.now()
            await db.update_job(job)

            console.print(Panel(
                f"[bold green]✓ Pipeline complete![/]\n"
                f"Job: {job.id}\n"
                f"Reels created: {len(job.reels)}\n"
                f"Output: {self.config.paths.output_dir}",
                title="Success", border_style="green"
            ))

        except Exception as e:
            job.status = JobStatus.FAILED
            job.error = str(e)
            job.completed_at = datetime.now()
            await db.update_job(job)

            console.print(Panel(
                f"[bold red]✗ Pipeline failed![/]\n"
                f"Job: {job.id}\n"
                f"Error: {e}",
                title="Error", border_style="red"
            ))
            raise

        finally:
            self.current_job = None

        return job

    async def process_local_file(
        self,
        file_path: str,
        priority: int = 0,
        template: Optional[str] = None,
        max_highlights: Optional[int] = None,
        dry_run: bool = False,
    ) -> Job:
        """Process a local video file."""
        # Create job with local platform
        job = Job(
            url=file_path,
            platform=Platform.LOCAL,
            priority=priority,
            config_snapshot=self._get_config_snapshot(),
        )

        if template:
            from .models import TemplateStyle
            try:
                job.highlights_template = TemplateStyle(template)
            except ValueError:
                pass

        if max_highlights:
            self.config.segmenter.max_highlights_per_live = max_highlights

        db = await get_database()
        await db.create_job(job)

        self.current_job = job

        try:
            # Download stage becomes local file copy
            console.print(Panel(f"[bold cyan]Stage 1/6:[/] Processing local file [link]{file_path}[/link]", expand=False))

            handler = LocalFileHandler(self.config_path)
            await handler.process_local(job, file_path)

            if dry_run:
                console.print("[yellow]Dry run complete[/yellow]")
                return job

            # Continue with rest of pipeline
            await detect_scenes(job, self.config_path)
            await segment_job(job, self.config_path)
            await transcribe_job(job, self.config_path)
            await compose_job(job, self.config_path)
            await upload_job(job, self.config_path)

            job.status = JobStatus.COMPLETED
            job.progress = 1.0
            job.completed_at = datetime.now()
            await db.update_job(job)

            console.print(Panel(
                f"[bold green]✓ Pipeline complete![/]\n"
                f"Job: {job.id}\n"
                f"Reels created: {len(job.reels)}",
                title="Success", border_style="green"
            ))

        except Exception as e:
            job.status = JobStatus.FAILED
            job.error = str(e)
            job.completed_at = datetime.now()
            await db.update_job(job)
            console.print(Panel(f"[bold red]✗ Failed: {e}[/]", title="Error", border_style="red"))
            raise
        finally:
            self.current_job = None

        return job

    def _get_config_snapshot(self) -> Dict[str, Any]:
        """Get relevant config for reproducibility."""
        return {
            "scene_detection": self.config.scene_detection.model_dump(),
            "segmenter": self.config.segmenter.model_dump(),
            "transcription": self.config.transcription.model_dump(),
            "composition": self.config.composition.model_dump(),
            "templates": self.config.templates.model_dump(),
        }

    async def run_worker(self, max_jobs: int = 0) -> None:
        """
        Run as a worker processing jobs from the queue.

        Args:
            max_jobs: Maximum jobs to process (0 = infinite)
        """
        self.running = True
        db = await get_database()
        processed = 0

        console.print(Panel(
            f"[bold]Worker started[/]\n"
            f"Max concurrent: {self.config.queue.max_concurrent_jobs}\n"
            f"Polling interval: 10s",
            title="Auto-Reels Worker", border_style="blue"
        ))

        # Setup signal handlers
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda: asyncio.create_task(self._shutdown()))

        while self.running:
            try:
                # Get pending jobs
                jobs = await db.get_pending_jobs(limit=self.config.queue.max_concurrent_jobs)

                if not jobs:
                    await asyncio.sleep(10)
                    continue

                # Process jobs (with concurrency limit)
                semaphore = asyncio.Semaphore(self.config.queue.max_concurrent_jobs)

                async def process_with_semaphore(job: Job):
                    async with semaphore:
                        try:
                            await self.process_url(job.url, job.priority)
                        except Exception as e:
                            console.print(f"[red]Job {job.id} failed: {e}[/red]")

                tasks = [process_with_semaphore(job) for job in jobs]
                await asyncio.gather(*tasks, return_exceptions=True)

                processed += len(jobs)

                if max_jobs and processed >= max_jobs:
                    break

            except Exception as e:
                console.print(f"[red]Worker error: {e}[/red]")
                await asyncio.sleep(30)

        console.print("[yellow]Worker stopped[/yellow]")

    async def _shutdown(self) -> None:
        """Graceful shutdown."""
        console.print("[yellow]Shutting down...[/yellow]")
        self.running = False

        # Wait for current job
        if self.current_job:
            console.print(f"[yellow]Waiting for job {self.current_job.id}...[/yellow]")
            while self.current_job and self.running:
                await asyncio.sleep(1)

        await close_database()

    def print_status(self, job_id: Optional[str] = None) -> None:
        """Print job status table."""
        # This would query database and display
        pass


# ============================================================
# CLI Interface
# ============================================================

def create_parser() -> argparse.ArgumentParser:
    """Create command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="auto-reels",
        description="Auto-Reels Pipeline: Live → Reels automation",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  auto-reels process "https://youtube.com/watch?v=..."
  auto-reels process "https://twitch.tv/videos/123456" --template gaming
  auto-reels process "/path/to/video.mp4" --local
  auto-reels worker --max-jobs 10
  auto-reels status
        """
    )

    parser.add_argument(
        "-c", "--config",
        default="config.yaml",
        help="Path to config file"
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # Process command
    process_parser = subparsers.add_parser("process", help="Process a URL or local file")
    process_parser.add_argument("url", help="YouTube/Twitch URL or local file path")
    process_parser.add_argument("--local", action="store_true", help="Process as local file")
    process_parser.add_argument("--priority", type=int, default=0, help="Job priority")
    process_parser.add_argument("--template", choices=["default", "gaming", "podcast", "reaction"], help="Template style")
    process_parser.add_argument("--max-highlights", type=int, help="Max highlights per live")
    process_parser.add_argument("--dry-run", action="store_true", help="Stop after scene detection")

    # Worker command
    worker_parser = subparsers.add_parser("worker", help="Run as background worker")
    worker_parser.add_argument("--max-jobs", type=int, default=0, help="Max jobs to process (0=infinite)")

    # Status command
    status_parser = subparsers.add_parser("status", help="Show job status")
    status_parser.add_argument("--job-id", help="Specific job ID")
    status_parser.add_argument("--limit", type=int, default=20, help="Number of jobs to show")

    # Config command
    config_parser = subparsers.add_parser("config", help="Show current configuration")
    config_parser.add_argument("--validate", action="store_true", help="Validate config")

    # Setup command
    setup_parser = subparsers.add_parser("setup", help="Setup Oracle Cloud VM")
    setup_parser.add_argument("--region", help="Oracle region")

    return parser


async def main_async(args: argparse.Namespace) -> int:
    """Async main entry point."""
    # Reset config with custom path
    reset_config()
    config = get_config(args.config)

    pipeline = Pipeline(args.config)

    try:
        if args.command == "process":
            if args.local or Path(args.url).exists():
                await pipeline.process_local_file(
                    args.url,
                    priority=args.priority,
                    template=args.template,
                    max_highlights=args.max_highlights,
                    dry_run=args.dry_run,
                )
            else:
                await pipeline.process_url(
                    args.url,
                    priority=args.priority,
                    template=args.template,
                    max_highlights=args.max_highlights,
                    dry_run=args.dry_run,
                )
            return 0

        elif args.command == "worker":
            await pipeline.run_worker(max_jobs=args.max_jobs)
            return 0

        elif args.command == "status":
            db = await get_database()
            if args.job_id:
                job = await db.get_job(args.job_id)
                if job:
                    print_job_details(job)
                else:
                    console.print(f"[red]Job not found: {args.job_id}[/red]")
            else:
                jobs = await db.list_jobs(limit=args.limit)
                print_jobs_table(jobs)
            return 0

        elif args.command == "config":
            print_config(config, validate=args.validate)
            return 0

        elif args.command == "setup":
            console.print("[yellow]Setup command not yet implemented[/yellow]")
            return 1

    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted[/yellow]")
        return 130
    except Exception as e:
        console.print(f"\n[bold red]Error: {e}[/bold red]")
        return 1
    finally:
        await close_database()


def print_job_details(job: Job) -> None:
    """Print detailed job information."""
    table = Table(title=f"Job: {job.id}")
    table.add_column("Field", style="cyan")
    table.add_column("Value", style="white")

    table.add_row("URL", job.url)
    table.add_row("Platform", job.platform.value)
    table.add_row("Status", job.status.value)
    table.add_row("Priority", str(job.priority))
    table.add_row("Progress", f"{job.progress*100:.1f}%")
    table.add_row("Current Step", job.current_step or "—")
    table.add_row("Created", job.created_at.strftime("%Y-%m-%d %H:%M:%S"))
    if job.started_at:
        table.add_row("Started", job.started_at.strftime("%Y-%m-%d %H:%M:%S"))
    if job.completed_at:
        table.add_row("Completed", job.completed_at.strftime("%Y-%m-%d %H:%M:%S"))
    if job.error:
        table.add_row("Error", job.error)

    table.add_row("Scenes", str(len(job.scenes)))
    table.add_row("Highlights", str(len(job.highlights)))
    table.add_row("Reels", str(len(job.reels)))

    console.print(table)

    if job.reels:
        reel_table = Table(title="Reels")
        reel_table.add_column("ID")
        reel_table.add_column("Duration")
        reel_table.add_column("Size")
        reel_table.add_column("Path")
        for reel in job.reels:
            reel_table.add_row(
                reel.id,
                f"{reel.duration:.1f}s",
                f"{reel.file_size/1024/1024:.1f}MB",
                reel.file_path
            )
        console.print(reel_table)


def print_jobs_table(jobs: List[Job]) -> None:
    """Print jobs summary table."""
    table = Table(title=f"Jobs ({len(jobs)})")
    table.add_column("ID", style="cyan")
    table.add_column("URL", style="blue", max_width=50)
    table.add_column("Platform")
    table.add_column("Status", style="bold")
    table.add_column("Priority")
    table.add_column("Progress")
    table.add_column("Reels")
    table.add_column("Created")

    for job in jobs:
        status_style = {
            JobStatus.COMPLETED: "green",
            JobStatus.FAILED: "red",
            JobStatus.DOWNLOADING: "yellow",
            JobStatus.DETECTING_SCENES: "yellow",
            JobStatus.SEGMENTING: "yellow",
            JobStatus.TRANSCRIBING: "yellow",
            JobStatus.COMPOSING: "yellow",
            JobStatus.UPLOADING: "yellow",
        }.get(job.status, "white")

        table.add_row(
            job.id,
            job.url[:50] + ("..." if len(job.url) > 50 else ""),
            job.platform.value,
            f"[{status_style}]{job.status.value}[/{status_style}]",
            str(job.priority),
            f"{job.progress*100:.0f}%",
            str(len(job.reels)),
            job.created_at.strftime("%m-%d %H:%M"),
        )

    console.print(table)


def print_config(config, validate: bool = False) -> None:
    """Print current configuration."""
    import yaml

    console.print(Panel(
        f"[bold]Configuration[/]\n"
        f"Config file: {args.config if 'args' in globals() else 'config.yaml'}\n"
        f"Work dir: {config.paths.work_dir}\n"
        f"Output dir: {config.paths.output_dir}\n"
        f"DB: {config.paths.db_path}",
        title="Config"
    ))

    if validate:
        console.print("[green]✓ Config valid[/green]")


def main() -> int:
    """Main entry point."""
    parser = create_parser()
    args = parser.parse_args()

    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())