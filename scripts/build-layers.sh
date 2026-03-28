#!/usr/bin/env bash
# =============================================================================
# build-layers.sh
# Downloads / builds the Lambda layer binaries for yt-dlp and FFmpeg.
# Run this once before `cdk deploy`.
#
# Requirements (macOS / Linux):
#   curl, tar, xz-utils (or xz on macOS)
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$SCRIPT_DIR/.."

# ── yt-dlp ────────────────────────────────────────────────────────────────────
echo "▶ Building yt-dlp layer …"
YTDLP_BIN_DIR="$ROOT/layers/yt-dlp/bin"
mkdir -p "$YTDLP_BIN_DIR"

YTDLP_URL="https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux"
echo "  Downloading yt-dlp from $YTDLP_URL"
curl -L --progress-bar "$YTDLP_URL" -o "$YTDLP_BIN_DIR/yt-dlp"
chmod +x "$YTDLP_BIN_DIR/yt-dlp"
echo "  yt-dlp layer ready at layers/yt-dlp/bin/yt-dlp"

# ── FFmpeg ────────────────────────────────────────────────────────────────────
echo ""
echo "▶ Building FFmpeg layer …"
FFMPEG_BIN_DIR="$ROOT/layers/ffmpeg/bin"
mkdir -p "$FFMPEG_BIN_DIR"

# Use John Van Sickle's widely-trusted static AMD64 builds.
# These are compiled against glibc 2.17 — compatible with Amazon Linux 2.
FFMPEG_RELEASE_URL="https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz"
TMP_ARCHIVE="/tmp/ffmpeg-release-amd64-static.tar.xz"

echo "  Downloading FFmpeg static build (~75 MB) from $FFMPEG_RELEASE_URL"
curl -L --progress-bar "$FFMPEG_RELEASE_URL" -o "$TMP_ARCHIVE"

echo "  Extracting …"
TMP_EXTRACT="/tmp/ffmpeg-extract-$$"
mkdir -p "$TMP_EXTRACT"
tar -xf "$TMP_ARCHIVE" -C "$TMP_EXTRACT" --strip-components=1

cp "$TMP_EXTRACT/ffmpeg"  "$FFMPEG_BIN_DIR/ffmpeg"
cp "$TMP_EXTRACT/ffprobe" "$FFMPEG_BIN_DIR/ffprobe"
chmod +x "$FFMPEG_BIN_DIR/ffmpeg" "$FFMPEG_BIN_DIR/ffprobe"

# Clean up
rm -rf "$TMP_EXTRACT" "$TMP_ARCHIVE"

echo "  FFmpeg layer ready at layers/ffmpeg/bin/{ffmpeg,ffprobe}"

echo ""
echo "✅  All layers built successfully. You can now run: npm run deploy"
