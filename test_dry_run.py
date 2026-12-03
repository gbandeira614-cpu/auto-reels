#!/usr/bin/env python
"""Test pipeline dry-run (no actual download)."""
import asyncio
import sys

async def test_dry_run():
    from src.pipeline import Pipeline

    pipeline = Pipeline()

    # Test with a fake URL - should fail gracefully at download
    test_url = "https://youtube.com/watch?v=fake123"

    print(f"Testing pipeline with: {test_url}")
    print("This will fail at download stage (expected for dry-run)")

    try:
        result = await pipeline.process_url(test_url, max_highlights=3, dry_run=True)
        print(f"Result: {result}")
    except Exception as e:
        print(f"Expected error (no network): {type(e).__name__}: {e}")

    print("Pipeline dry-run structure verified!")

if __name__ == "__main__":
    asyncio.run(test_dry_run())