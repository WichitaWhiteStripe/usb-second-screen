#!/usr/bin/env bash
# 下载 gyan.dev 的 ffmpeg release essentials（Windows x64），校验官方 SHA256，解出 ffmpeg/ffplay/ffprobe 到目标目录（默认 bin/）
# 先直连；直连速度低于 100KB/s 持续 10 秒就放弃，改走环境变量里的代理。SHA256 校验必须通过，否则退出。
set -euo pipefail
DEST="${1:-bin}"
URL=https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
fetch() { # fetch <url> <out>
  curl -fsSL --noproxy '*' --connect-timeout 15 --speed-limit 100000 --speed-time 10 -o "$2" "$1" \
    || { echo "直连失败或太慢，改走代理" >&2; curl -fsSL --connect-timeout 15 --max-time 1800 --retry 5 --retry-delay 3 --retry-all-errors -o "$2" "$1"; }
}
fetch "$URL" "$TMP/ff.zip"
fetch "$URL.sha256" "$TMP/ff.zip.sha256"
echo "$(tr -d '[:space:]' < "$TMP/ff.zip.sha256")  $TMP/ff.zip" | sha256sum -c -
mkdir -p "$DEST"
unzip -j -o "$TMP/ff.zip" '*/bin/ffmpeg.exe' '*/bin/ffplay.exe' '*/bin/ffprobe.exe' -d "$DEST"
sha256sum "$TMP/ff.zip" "$DEST/ffmpeg.exe"
