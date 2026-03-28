"""
Clipper Lambda
--------------
Triggered by S3 PutObject on the raw bucket (prefix raw/, suffix .mp4).

For each incoming video it:
  1. Downloads the mp4 from S3 to /tmp
  2. Probes the total duration with ffprobe
  3. Calculates an even clip count so each clip is 30-60 s
  4. Runs ffmpeg once per clip to:
     - Seek to the correct start time
     - Crop the centre to 9:16 aspect ratio
     - Scale to 1080×1920
     - Re-encode with H.264 + AAC (fast preset)
  5. Uploads each clip to OUTPUT_BUCKET under clips/<video_id>/clip_NNN.mp4
  6. Cleans up /tmp between clips to stay within the 5 GB ephemeral limit

Environment variables:
  OUTPUT_BUCKET  – destination S3 bucket name
  CLIP_DURATION  – target seconds per clip (default 45)
"""

from __future__ import annotations

import json
import logging
import math
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3 = boto3.client("s3")

OUTPUT_BUCKET = os.environ["OUTPUT_BUCKET"]
CLIP_DURATION = int(os.environ.get("CLIP_DURATION", "45"))

FFMPEG_BIN = "/opt/bin/ffmpeg"
FFPROBE_BIN = "/opt/bin/ffprobe"


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_duration(path: str) -> float:
    """Return video duration in seconds via ffprobe."""
    cmd = [
        FFPROBE_BIN,
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    return float(data["format"]["duration"])


def _make_clip(
    input_path: str,
    output_path: str,
    start: float,
    duration: float,
) -> None:
    """
    Extract a vertical 9:16 (1080×1920) clip from input_path.

    crop=ih*9/16:ih  — square-crop the centre column to 9:16 using the full
                        height as reference.  Works for landscape or portrait.
    scale=1080:1920  — resize to standard Reels/Shorts resolution.
    """
    cmd = [
        FFMPEG_BIN,
        "-y",                          # overwrite without asking
        "-ss", f"{start:.3f}",         # seek BEFORE -i for speed
        "-i", input_path,
        "-t", f"{duration:.3f}",
        "-vf", "crop=ih*9/16:ih,scale=1080:1920",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",     # web-optimised mp4
        output_path,
    ]
    logger.info("ffmpeg: start=%.1fs duration=%.1fs → %s", start, duration, output_path)
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        logger.error("ffmpeg stderr: %s", result.stderr[-3000:])
        raise RuntimeError(f"ffmpeg failed (rc={result.returncode})")


def _upload(local_path: str, bucket: str, key: str) -> None:
    logger.info("Uploading to s3://%s/%s", bucket, key)
    s3.upload_file(local_path, bucket, key, ExtraArgs={"ContentType": "video/mp4"})


# ── Handler ───────────────────────────────────────────────────────────────────

def handler(event: dict[str, Any], context: object) -> dict[str, Any]:  # noqa: ARG001
    results = []

    for record in event.get("Records", []):
        src_bucket = record["s3"]["bucket"]["name"]
        src_key = record["s3"]["object"]["key"]
        logger.info("Processing s3://%s/%s", src_bucket, src_key)

        # Derive a clean video_id from the S3 key (raw/<uuid>.mp4 → <uuid>)
        video_id = Path(src_key).stem

        with tempfile.TemporaryDirectory() as tmp_dir:
            raw_path = os.path.join(tmp_dir, f"{video_id}.mp4")

            # 1 – Download
            logger.info("Downloading raw video …")
            s3.download_file(src_bucket, src_key, raw_path)
            size_mb = os.path.getsize(raw_path) / (1024 ** 2)
            logger.info("Downloaded %.1f MB", size_mb)

            # 2 – Probe duration
            try:
                total_duration = _get_duration(raw_path)
            except (subprocess.CalledProcessError, KeyError, ValueError) as exc:
                logger.error("ffprobe failed: %s", exc)
                results.append({"key": src_key, "status": "error", "detail": str(exc)})
                continue

            logger.info("Video duration: %.1f s", total_duration)

            # 3 – Calculate clip parameters
            #   Divide the video into equal parts; each part lands in [30, 60] s.
            #   If the video is under 30 s, we still produce one clip.
            num_clips = max(1, round(total_duration / CLIP_DURATION))
            clip_duration = total_duration / num_clips

            # Clamp to the 30-60 s window (edge case: very short or very long)
            if clip_duration < 30 and num_clips > 1:
                num_clips = max(1, math.floor(total_duration / 30))
                clip_duration = total_duration / num_clips
            elif clip_duration > 60:
                num_clips = math.ceil(total_duration / 60)
                clip_duration = total_duration / num_clips

            logger.info(
                "Splitting into %d clip(s) of %.1f s each", num_clips, clip_duration
            )

            clip_keys = []
            for i in range(num_clips):
                start = i * clip_duration
                # Last clip gets whatever remains to avoid floating-point drift
                if i == num_clips - 1:
                    actual_duration = total_duration - start
                else:
                    actual_duration = clip_duration

                clip_filename = f"clip_{i:03d}.mp4"
                clip_path = os.path.join(tmp_dir, clip_filename)

                try:
                    _make_clip(raw_path, clip_path, start, actual_duration)
                except RuntimeError as exc:
                    logger.error("Clip %d failed: %s", i, exc)
                    # Continue processing remaining clips
                    continue

                # 5 – Upload
                s3_key = f"clips/{video_id}/{clip_filename}"
                _upload(clip_path, OUTPUT_BUCKET, s3_key)
                clip_keys.append(s3_key)

                # Clean up clip immediately to free /tmp space
                os.remove(clip_path)

            logger.info(
                "Finished %s → %d/%d clips uploaded", video_id, len(clip_keys), num_clips
            )
            results.append(
                {
                    "video_id": video_id,
                    "clips_produced": len(clip_keys),
                    "clip_keys": clip_keys,
                    "status": "ok",
                }
            )

    return {"statusCode": 200, "results": results}
