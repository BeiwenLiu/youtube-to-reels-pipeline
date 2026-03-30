# Project Highlights — YouTube → Vertical Reels Pipeline

## One-Liner

A fully serverless AWS pipeline that takes a YouTube URL and automatically produces vertical 9:16 short-form clips ready for Reels, Shorts, or TikTok.

---

## Architecture

```
POST /ingest {"url": "..."}
      │
      ▼
 API Gateway (rate-limited, validated)
      │
      ▼
 Lambda 1: Downloader (yt-dlp + QuickJS + cookies)
      │  Downloads full video → S3 raw bucket
      ▼
 S3 Event Notification (automatic trigger)
      │
      ▼
 Lambda 2: Clipper (FFmpeg)
      │  Splits into 30-60s clips
      │  Crops to 9:16 vertical (1080×1920)
      │  Re-encodes H.264 + AAC
      ▼
 S3 Output Bucket → clips/<id>/clip_000.mp4, clip_001.mp4, ...
```

---

## Key Technical Highlights

- **100% serverless** — no servers, no containers, scales to zero, pay-per-use
- **Event-driven architecture** — S3 PUT triggers the clipper automatically, no polling or queues
- **Infrastructure as Code** — entire stack defined in AWS CDK (TypeScript), one-command deploy with `cdk deploy`
- **Custom Lambda Layers** — yt-dlp (pip + EJS), QuickJS (JS runtime), FFmpeg (static binary), all packaged as reusable layers
- **Solved real engineering challenges:**
  - YouTube bot detection → cookie-based auth loaded from S3
  - YouTube JS signature decryption → QuickJS-NG runtime + yt-dlp-ejs challenge solver scripts
  - glibc compatibility on Lambda (Amazon Linux 2) → chose QuickJS static binary over Node.js (Node 18+ requires glibc 2.28, Lambda AL2 has 2.26)
  - Lambda concurrency limits on new AWS accounts → removed reserved concurrency
  - Silent audio loss → added FFmpeg to the downloader Lambda so yt-dlp can merge separate video+audio streams
- **Cost-optimized** — raw videos auto-expire after 2 days, API rate-limited at 10 req/s, CloudWatch logs expire after 1 week, free tier covers ~222 videos/month
- **Security** — S3 buckets block all public access, YouTube URL regex allowlist, CORS configured

---

## Tech Stack

| Component | Technology |
|-----------|-----------|
| IaC | AWS CDK (TypeScript) |
| Compute | AWS Lambda (Python 3.11, x86_64) |
| Storage | Amazon S3 (lifecycle rules, auto-delete) |
| API | API Gateway REST (request validation, throttling) |
| Video Download | yt-dlp + QuickJS-NG + yt-dlp-ejs |
| Video Processing | FFmpeg 7.0 (static build, H.264/AAC encoding) |
| Monitoring | CloudWatch Logs (1-week retention) |

---

## What I Learned / Demonstrated

1. **End-to-end cloud architecture** — designed and deployed a multi-service AWS pipeline from scratch
2. **Lambda layer engineering** — packaged third-party binaries (yt-dlp, FFmpeg, QuickJS) as reusable Lambda layers with correct glibc compatibility
3. **Debugging production issues** — diagnosed and fixed a chain of deployment failures (glibc mismatch, missing JS runtime, EJS challenge scripts, audio stream merging) by reading CloudWatch logs and iterating
4. **IaC best practices** — used CDK with TypeScript for type-safe infrastructure, proper IAM scoping, and automated resource cleanup
5. **Cost awareness** — designed for free-tier viability with lifecycle rules, log retention policies, and API throttling
