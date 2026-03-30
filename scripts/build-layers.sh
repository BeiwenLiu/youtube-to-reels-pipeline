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

# ── yt-dlp (pip3 install with EJS scripts) ─────────────────────────────────────
echo "▶ Building yt-dlp layer …"
YTDLP_LAYER="$ROOT/layers/yt-dlp"
YTDLP_BIN_DIR="$YTDLP_LAYER/bin"
YTDLP_PYTHON_DIR="$YTDLP_LAYER/python"
mkdir -p "$YTDLP_BIN_DIR" "$YTDLP_PYTHON_DIR"

echo "  Installing yt-dlp + yt-dlp-ejs via pip …"
pip3 install --target "$YTDLP_PYTHON_DIR" --platform manylinux2014_x86_64 \
    --only-binary=:all: --python-version 3.11 \
    "yt-dlp[default]" 2>&1 | tail -5

# Create a wrapper script so yt-dlp can be called as /opt/bin/yt-dlp
cat > "$YTDLP_BIN_DIR/yt-dlp" << 'WRAPPER'
#!/usr/bin/env python3
import sys
sys.path.insert(0, '/opt/python')
from yt_dlp import main
main()
WRAPPER
chmod +x "$YTDLP_BIN_DIR/yt-dlp"
echo "  yt-dlp layer ready (pip3 install with EJS)"

# ── QuickJS (JS runtime for yt-dlp EJS challenge solving) ────────────────────
echo ""
echo "▶ Adding QuickJS to yt-dlp layer …"
QJS_URL="https://github.com/quickjs-ng/quickjs/releases/download/v0.13.0/qjs-linux-x86_64"
echo "  Downloading QuickJS from $QJS_URL"
curl -L --progress-bar "$QJS_URL" -o "$YTDLP_BIN_DIR/qjs"
chmod +x "$YTDLP_BIN_DIR/qjs"
echo "  QuickJS ready at layers/yt-dlp/bin/qjs"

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
