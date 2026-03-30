"""
Downloader Lambda
-----------------
Triggered by POST /ingest with body: {"url": "<youtube_url>"}

Downloads the best-quality mp4 available via yt-dlp, then uploads the result
to the RAW_BUCKET S3 bucket under the key  raw/<video_id>.mp4

The clipper Lambda is automatically triggered by the S3 PutObject event.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3 = boto3.client("s3")
RAW_BUCKET = os.environ["RAW_BUCKET"]
COOKIES_BUCKET = os.environ.get("COOKIES_BUCKET", "")
COOKIES_KEY = os.environ.get("COOKIES_KEY", "config/cookies.txt")
USE_COOKIES = os.environ.get("USE_COOKIES", "true").lower() == "true"

# yt-dlp installed via pip in the Lambda layer at /opt/python
import sys
YTDLP_CMD = [sys.executable, "-m", "yt_dlp"]
COOKIES_PATH = "/tmp/cookies.txt"


def _download_cookies() -> str | None:
    """Download cookies.txt from S3 if configured. Returns local path or None."""
    if not COOKIES_BUCKET or not USE_COOKIES:
        return None
    try:
        s3.download_file(COOKIES_BUCKET, COOKIES_KEY, COOKIES_PATH)
        logger.info("Downloaded cookies from s3://%s/%s", COOKIES_BUCKET, COOKIES_KEY)
        return COOKIES_PATH
    except Exception as exc:
        logger.warning("Could not download cookies: %s", exc)
        return None


def _cors_response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(body),
    }


def _sanitize_url(url: str) -> str:
    """Minimal allow-list: only accept http(s) YouTube / youtu.be URLs."""
    pattern = r"^https?://(www\.)?(youtube\.com/watch\?|youtu\.be/)[^\s\"'<>]+"
    if not re.match(pattern, url):
        raise ValueError(f"URL does not look like a YouTube link: {url!r}")
    return url


def handler(event: dict, context: object) -> dict:  # noqa: ARG001
    # ── Parse & validate input ────────────────────────────────────────────────
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return _cors_response(400, {"error": "Request body must be valid JSON."})

    raw_url = body.get("url", "").strip()
    if not raw_url:
        return _cors_response(400, {"error": "'url' field is required."})

    try:
        url = _sanitize_url(raw_url)
    except ValueError as exc:
        return _cors_response(400, {"error": str(exc)})

    video_id = str(uuid.uuid4())
    logger.info("Starting download. video_id=%s url=%s", video_id, url)

    # ── Download ──────────────────────────────────────────────────────────────
    cookies_file = _download_cookies()

    with tempfile.TemporaryDirectory() as tmp_dir:
        output_template = os.path.join(tmp_dir, f"{video_id}.%(ext)s")

        cmd = [
            *YTDLP_CMD,
            "--js-runtimes", "quickjs:/opt/bin/qjs",
            "--no-playlist",
            # Prefer a direct mp4 stream; fall back to merging best video+audio
            "-f", "bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "--merge-output-format", "mp4",
            "--no-part",          # avoid .part files
            "--no-cache-dir",
            "--socket-timeout", "30",
            "-o", output_template,
        ]

        if cookies_file:
            cmd.extend(["--cookies", cookies_file])

        cmd.append(url)

        env = {**os.environ, "PYTHONPATH": "/opt/python:" + os.environ.get("PYTHONPATH", "")}
        logger.info("Running: %s", " ".join(cmd))
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=800,  # yt-dlp timeout (Lambda max is 900 s)
            env=env,
        )

        if result.returncode != 0:
            logger.error("yt-dlp stderr: %s", result.stderr)
            return _cors_response(
                500,
                {
                    "error": "yt-dlp download failed.",
                    "detail": result.stderr[-2000:],  # truncate for safety
                },
            )

        # Locate the downloaded file
        downloaded_files = list(Path(tmp_dir).glob(f"{video_id}.*"))
        if not downloaded_files:
            return _cors_response(500, {"error": "No output file found after download."})

        local_path = str(downloaded_files[0])
        file_size_mb = os.path.getsize(local_path) / (1024 ** 2)
        logger.info("Downloaded %.1f MB → %s", file_size_mb, local_path)

        # ── Upload to S3 ──────────────────────────────────────────────────────
        s3_key = f"raw/{video_id}.mp4"
        logger.info("Uploading to s3://%s/%s", RAW_BUCKET, s3_key)
        s3.upload_file(
            local_path,
            RAW_BUCKET,
            s3_key,
            ExtraArgs={"ContentType": "video/mp4"},
        )

    logger.info("Upload complete. Triggering clipper via S3 event.")
    return _cors_response(
        200,
        {
            "video_id": video_id,
            "s3_key": s3_key,
            "bucket": RAW_BUCKET,
            "message": "Video downloaded and queued for clipping.",
        },
    )
