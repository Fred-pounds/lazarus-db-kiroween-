#!/usr/bin/env bash
# Builds the demo video. Usage: demo-video/build.sh [voice_dir] [out.mp4]
#   voice_dir: your recordings named s01_hook.wav ... s11_outro.wav, as listed in script.json (any of wav/mp3/m4a/ogg/webm/flac).
#              Lines you have not recorded fall back to text-to-speech.
#   SCENES="s07_cex s11_outro" re-records only those scenes and reuses the other clips.
# Needs: ffmpeg, Google Chrome, node with frontend/node_modules installed, backend/.venv, a built frontend.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; ROOT="$(dirname "$HERE")"
VOICE="${1:-}"; OUT="${2:-$ROOT/lazarus-db-demo.mp4}"
BUILD="$HERE/build"; PORT=8010
mkdir -p "$BUILD"
[ -f "$ROOT/backend/static/index.html" ] || (cd "$ROOT/frontend" && npm run build)
JOBS="$BUILD/jobs"; rm -rf "$JOBS"; mkdir -p "$JOBS"
if curl -s "http://localhost:$PORT/health" >/dev/null; then echo "port $PORT is already in use; stop that server first" >&2; exit 1; fi
cd "$ROOT/backend"
JOBS_ROOT="$JOBS" LAZARUS_DEMO_MODE=restricted .venv/bin/python -m uvicorn lazarus.main:app --port $PORT >"$BUILD/server.log" 2>&1 &
SERVER=$!; cd "$ROOT"; trap 'kill $SERVER 2>/dev/null' EXIT
for _ in $(seq 30); do curl -sf "http://localhost:$PORT/health" >/dev/null && break; sleep 1; done
PYTTS="${TTS_PYTHON:-python3}"
"$PYTTS" "$HERE/prepare_audio.py" "$VOICE" "$BUILD"
python3 "$HERE/build_kiro.py" "$BUILD/kiro.html"
BASE="http://localhost:$PORT" BUILD_DIR="$BUILD" AUDIO_DIR="$BUILD/audio" node "$HERE/record.mjs" ${SCENES:-}
python3 "$HERE/assemble.py" "$OUT" "$BUILD"
