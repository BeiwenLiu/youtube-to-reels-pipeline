# YouTube → Vertical Reels Pipeline

A fully serverless AWS pipeline that takes a YouTube URL and automatically produces **vertical 9:16 short-form clips** ready for Reels, Shorts, or TikTok.

```
POST /ingest {"url": "https://youtu.be/…"}
      │
      ▼
 API Gateway (rate-limited, request validated)
      │
      ▼
 Lambda 1: Downloader
   yt-dlp + QuickJS + cookies + FFmpeg (merge)
   Downloads full video → S3 raw bucket
      │
      ▼  S3 PutObject event (automatic trigger)
      │
 Lambda 2: Clipper
   FFmpeg: split → crop 9:16 → scale 1080×1920 → H.264/AAC
   Uploads clips → S3 output bucket
      │
      ▼
 S3: clips/<video_id>/clip_000.mp4, clip_001.mp4, ...
```

---

## Architecture

| Component | Details |
|---|---|
| **API Gateway** | REST API, POST `/v1/ingest`, rate-limited (10 req/s) |
| **Downloader Lambda** | Python 3.11, 1 GB RAM, 15 min timeout, 5 GB /tmp |
| **Clipper Lambda** | Python 3.11, 3 GB RAM, 15 min timeout, 5 GB /tmp |
| **Raw bucket** | Holds downloaded mp4s; auto-deleted after 2 days |
| **Output bucket** | Holds processed vertical clips |
| **yt-dlp layer** | pip install with EJS challenge scripts + QuickJS runtime |
| **FFmpeg layer** | Static ffmpeg + ffprobe binaries (glibc 2.17 compatible) |

---

## Prerequisites

- **Node.js >= 18** and **npm**
- **AWS CLI** configured (`aws configure`)
- **AWS CDK CLI** (`npx cdk` or `npm install -g aws-cdk`)
- `curl`, `tar`, `xz` (for building layers on macOS/Linux)
- `pip3` (for installing yt-dlp Python package into the layer)

---

## Quick Start

### 1. Install dependencies

```bash
npm install
```

### 2. Build Lambda layers

Downloads yt-dlp (via pip), QuickJS, and FFmpeg static binaries into the `layers/` directories.

```bash
npm run layers:build
```

### 3. Bootstrap CDK (first time only)

```bash
cdk bootstrap
```

### 4. Upload YouTube cookies (required)

YouTube blocks requests from cloud IPs. You need to export cookies from your browser:

1. Install the **"Get cookies.txt LOCALLY"** Chrome extension
2. Go to **youtube.com** (make sure you're logged in)
3. Click the extension → **Export**
4. Deploy first (step 5), then upload:

```bash
aws s3 cp ~/Downloads/cookies.txt s3://<RAW_BUCKET_NAME>/config/cookies.txt
```

### 5. Deploy

```bash
npm run deploy
```

After a successful deploy you'll see:

```
Outputs:
AwsTestStack.ApiEndpoint       = https://abc123.execute-api.us-east-1.amazonaws.com/v1/ingest
AwsTestStack.RawBucketName     = awsteststack-rawvideobucket-XXXXXXXX
AwsTestStack.OutputBucketName  = awsteststack-processedclipsbucket-XXXXXXXX
```

---

## Usage

### Ingest a video

```bash
curl -X POST https://<API_ENDPOINT>/v1/ingest \
  -H "Content-Type: application/json" \
  -d '{"url": "https://www.youtube.com/watch?v=VIDEO_ID"}'
```

**Response (200):**
```json
{
  "video_id": "ec41da58-b94a-475e-b594-dd41bd2df729",
  "s3_key": "raw/ec41da58-b94a-475e-b594-dd41bd2df729.mp4",
  "bucket": "awsteststack-rawvideobucket-XXXXXXXX",
  "message": "Video downloaded and queued for clipping."
}
```

### Check clip status

The clipper runs automatically via S3 event trigger. Wait 1-3 minutes, then:

```bash
aws s3 ls s3://<OUTPUT_BUCKET>/clips/<video_id>/
```

### Download clips

```bash
# Download a single clip
aws s3 cp s3://<OUTPUT_BUCKET>/clips/<video_id>/clip_000.mp4 ~/Downloads/clip_000.mp4

# Download all clips for a video
aws s3 cp s3://<OUTPUT_BUCKET>/clips/<video_id>/ ~/Downloads/clips/ --recursive
```

### Generate a temporary download URL (shareable, expires in 1 hour)

```bash
aws s3 presign s3://<OUTPUT_BUCKET>/clips/<video_id>/clip_000.mp4 --expires-in 3600
```

### Monitoring

```bash
# Downloader logs
aws logs tail /aws/lambda/yt-downloader --follow

# Clipper logs
aws logs tail /aws/lambda/yt-clipper --follow
```

---

## Clip Parameters

| Parameter | Value | Where to change |
|---|---|---|
| Target clip duration | 45 s | `CLIP_DURATION` env var in `lib/aws-test-stack.ts` |
| Output resolution | 1080x1920 (9:16) | `_make_clip()` in `lambda/clipper/handler.py` |
| Video quality | best mp4 <= 1080p | format selector in `lambda/downloader/handler.py` |
| FFmpeg preset | `fast` | `_make_clip()` in clipper handler |

---

## Free-Tier Considerations

| Resource | Free tier | Typical usage per video |
|---|---|---|
| Lambda requests | 1M/month | 2 (1 download + 1 clip job) |
| Lambda GB-seconds | 400K/month | ~135 GB-s (clipper: ~45s x 3GB) |
| S3 storage | 5 GB | Raw videos auto-expire after 2 days |
| API Gateway | 1M calls/month (first 12 months) | 1 per video |

A 10-minute video uses ~1,800 GB-seconds for the clipper. **Free tier covers ~222 videos/month.** After that, ~$0.03/video.

---

## Project Structure

```
youtube-to-reels-pipeline/
├── bin/
│   └── aws-test.ts              # CDK app entry point
├── lib/
│   └── aws-test-stack.ts        # CDK stack (all infrastructure)
├── lambda/
│   ├── downloader/
│   │   └── handler.py           # yt-dlp download → S3
│   └── clipper/
│       └── handler.py           # FFmpeg split/crop → S3
├── layers/
│   ├── yt-dlp/                  # populated by layers:build
│   └── ffmpeg/                  # populated by layers:build
├── scripts/
│   └── build-layers.sh          # downloads all layer binaries
├── cdk.json
├── package.json
├── tsconfig.json
└── README.md
```

---

## Teardown

```bash
cdk destroy
```

This removes all resources including S3 buckets (both configured with `autoDeleteObjects: true`).
