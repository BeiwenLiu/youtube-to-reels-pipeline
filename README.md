# AWSTest — YouTube → Vertical Reels Pipeline

Ingest a YouTube URL via API Gateway, download the video with **yt-dlp**, automatically split and crop it into **30–60 s vertical 9:16 clips** using **FFmpeg**, and store results in S3.

```
POST /ingest {"url": "https://youtu.be/…"}
       │
       ▼
  Lambda (downloader)          ← yt-dlp layer
  downloads mp4 → S3 raw/
       │
       ▼  (S3 PutObject event)
  Lambda (clipper)             ← FFmpeg layer
  crop + split → S3 clips/
```

---

## Architecture

| Component | Details |
|---|---|
| **API Gateway** | REST API, POST `/v1/ingest` |
| **Downloader Lambda** | Python 3.11, 1 GB RAM, 15 min timeout, 5 GB /tmp |
| **Clipper Lambda** | Python 3.11, 3 GB RAM, 15 min timeout, 5 GB /tmp, concurrency capped at 2 |
| **Raw bucket** | Holds downloaded mp4s; auto-deleted after 2 days |
| **Output bucket** | Holds processed clips indefinitely |
| **yt-dlp layer** | Binary at `/opt/bin/yt-dlp` |
| **FFmpeg layer** | Binaries at `/opt/bin/ffmpeg` + `/opt/bin/ffprobe` |

---

## Prerequisites

- **Node.js ≥ 18** and **npm**
- **AWS CLI** configured (`aws configure`)
- **AWS CDK CLI** (`npm install -g aws-cdk`)
- `curl`, `tar`, `xz` (for building layers on macOS/Linux)

---

## Quick Start

### 1. Install Node dependencies

```bash
npm install
```

### 2. Build Lambda layers

This downloads the yt-dlp binary and a static FFmpeg build (~80 MB total) into the `layers/` directories.

```bash
npm run layers:build
# or directly:
bash scripts/build-layers.sh
```

> **What gets downloaded?**
> - `yt-dlp` — latest release binary from GitHub
> - `ffmpeg` + `ffprobe` — John Van Sickle's glibc 2.17-compatible AMD64 static build (works on Amazon Linux 2)

### 3. Bootstrap CDK (first time only)

```bash
cdk bootstrap aws://<YOUR_ACCOUNT_ID>/<YOUR_REGION>
# e.g.:
cdk bootstrap aws://123456789012/us-east-1
```

### 4. Deploy

```bash
npm run deploy
# or: cdk deploy
```

After a successful deploy you'll see outputs like:

```
Outputs:
AwsTestStack.ApiEndpoint       = https://abc123.execute-api.us-east-1.amazonaws.com/v1/ingest
AwsTestStack.RawBucketName     = awsteststack-rawvideobucketXXXXXXXX-YYYYYYYY
AwsTestStack.OutputBucketName  = awsteststack-processedclipsbucketXXXXXXX-ZZZZZZZZ
```

---

## Usage

```bash
curl -X POST https://<api-id>.execute-api.<region>.amazonaws.com/v1/ingest \
  -H "Content-Type: application/json" \
  -d '{"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}'
```

**Success response (200):**
```json
{
  "video_id": "3f2a...",
  "s3_key": "raw/3f2a....mp4",
  "bucket": "awsteststack-rawvideobucket...",
  "message": "Video downloaded and queued for clipping."
}
```

The clipper runs asynchronously (S3 event trigger). Check the output bucket after ~1–5 minutes:

```bash
aws s3 ls s3://<output-bucket>/clips/ --recursive
```

### Monitoring

```bash
# Downloader logs
aws logs tail /aws/lambda/yt-downloader --follow

# Clipper logs
aws logs tail /aws/lambda/yt-clipper --follow
```

---

## Clip parameters

| Parameter | Value | Where to change |
|---|---|---|
| Target clip duration | 45 s | `CLIP_DURATION` env var on clipper Lambda |
| Output resolution | 1080×1920 (9:16) | `_make_clip()` in `lambda/clipper/handler.py` |
| Video quality | best mp4 ≤1080p | format selector in `lambda/downloader/handler.py` |
| FFmpeg preset | `fast` | `_make_clip()` in clipper handler |

---

## Free-tier considerations

| Resource | Free tier | Typical usage |
|---|---|---|
| Lambda requests | 1 M/month | ~1 per download + 1 per clip job |
| Lambda GB-seconds | 400 K/month | ~45 s × 3 GB = 135 GB-s per video |
| S3 storage | 5 GB | Raw videos auto-expire after 2 days |
| API Gateway | 1 M calls/month | 1 per video request |

A 10-minute video at 3 GB memory uses ~1,800 GB-seconds for the clipper. **Free tier covers ~222 such videos per month.** After that, Lambda pricing is $0.0000166667 per GB-second (~$0.03/video).

---

## Known limitations & upgrade path

### Lambda limits

| Limit | Value |
|---|---|
| Max execution time | 15 minutes |
| Max /tmp storage | 10 GB (configured at 5 GB here) |
| Max response payload | 6 MB (sync) / 256 KB (async) |

Videos longer than ~60 minutes, or exceptionally large files, may hit the 15-minute timeout or /tmp limit.

### V2 upgrade path (for large videos)

```
POST /ingest
    │
    ▼
SQS Queue  ←──── dead-letter queue for failures
    │
    ▼
Step Functions Express Workflow
  ├─ Task: Download segment (Lambda)
  ├─ Task: Process clips (Lambda, one per segment)
  └─ Task: Notify completion (SNS / EventBridge)
```

Or use **AWS Batch** / **ECS Fargate** to avoid Lambda's time and storage limits entirely — same Docker image, no code changes needed for the Python functions.

---

## Project structure

```
AWSTest/
├── bin/
│   └── aws-test.ts          # CDK app entry point
├── lib/
│   └── aws-test-stack.ts    # CDK stack (all infrastructure)
├── lambda/
│   ├── downloader/
│   │   └── handler.py       # yt-dlp download → S3
│   └── clipper/
│       └── handler.py       # FFmpeg split/crop → S3
├── layers/
│   ├── yt-dlp/
│   │   └── bin/             # populated by build-layers.sh
│   └── ffmpeg/
│       └── bin/             # populated by build-layers.sh
├── scripts/
│   └── build-layers.sh      # downloads layer binaries
├── cdk.json
├── package.json
├── tsconfig.json
└── README.md
```

## Teardown

```bash
cdk destroy
```

This removes all stacks including S3 buckets (both configured with `autoDeleteObjects: true`).
