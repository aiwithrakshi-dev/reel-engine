#!/usr/bin/env bash
# One-command setup on any machine (Linux / macOS / WSL). Safe to re-run.
#   ./setup.sh            python deps + fonts + matte model
#   ./setup.sh --no-model skip the 100 MB RVM model (templates 2-7 don't need it)
set -euo pipefail
# only --no-model exists: anything else used to be ignored, so a typo such as --nomodel still downloaded the 100 MB model
case "${1:-}" in
  "" | --no-model) ;;
  -h | --help) sed -n '2,4p' "$0"; exit 0 ;;
  *) echo "!! unknown option '$1' (the only one is --no-model, see ./setup.sh --help)" >&2; exit 2 ;;
esac
cd "$(dirname "$0")"
ROOT=$(pwd); FONTS=${REEL_FONTS:-$ROOT/work/fonts}; MODELS=${REEL_MODELS:-$ROOT/work/models}
mkdir -p "$FONTS" "$MODELS" work memory
command -v ffmpeg >/dev/null || { echo "!! install ffmpeg first (apt install ffmpeg / brew install ffmpeg)"; exit 1; }
# the QC and package tools read the reel with ffprobe, which some packages ship apart from ffmpeg
command -v ffprobe >/dev/null || { echo "!! ffmpeg is here but ffprobe is not: install it too (apt install ffmpeg usually brings both)"; exit 1; }
PIP="python3 -m pip install -q -r requirements.txt"
$PIP 2>/dev/null || $PIP --break-system-packages
G=https://raw.githubusercontent.com/google/fonts/main/ofl
# fetch URL FILE: download through FILE.part and rename when complete, so a download that stops half-way is never taken
# for a finished file by the -s test below (it used to stay in work/fonts or work/models and was never fetched again)
fetch() { curl -fsSL "$1" -o "$2.part" && mv "$2.part" "$2" || { rm -f "$2.part"; echo "!! could not download $1 (check the connection, then re-run ./setup.sh)"; return 1; }; }
get() { [ -s "$FONTS/$2" ] || fetch "$G/$1/$2" "$FONTS/$2" && echo "font $2"; }
get intertight 'InterTight%5Bwght%5D.ttf';  get intertight 'InterTight-Italic%5Bwght%5D.ttf'
get inter 'Inter%5Bopsz,wght%5D.ttf';        get anton 'Anton-Regular.ttf'
get playfairdisplay 'PlayfairDisplay%5Bwght%5D.ttf'; get playfairdisplay 'PlayfairDisplay-Italic%5Bwght%5D.ttf'
get montserrat 'Montserrat%5Bwght%5D.ttf';   get montserrat 'Montserrat-Italic%5Bwght%5D.ttf'
get spacemono 'SpaceMono-Regular.ttf';       get spacemono 'SpaceMono-Bold.ttf'
get notosanskannada 'NotoSansKannada%5Bwdth,wght%5D.ttf'
if [ "${1:-}" != "--no-model" ] && [ ! -s "$MODELS/rvm_resnet50_fp32.onnx" ]; then
  fetch https://github.com/PeterL1n/RobustVideoMatting/releases/download/v1.0.0/rvm_resnet50_fp32.onnx "$MODELS/rvm_resnet50_fp32.onnx"
fi
# DM documents (tools/dm_doc.js): Node + docx, LibreOffice for the PDF copy
if command -v node >/dev/null; then node -e "require('docx')" 2>/dev/null || npm install --no-save --silent docx || echo "!! npm install docx failed"
else echo "!! install Node.js for DM documents (tools/dm_doc.js)"; fi
command -v soffice >/dev/null || echo "!! install LibreOffice (soffice) for the DM document PDF"
command -v zip >/dev/null || echo "!! install zip: tools/reel_outputs.py runs it on the DM document (.docx) after Node writes it"
[ -f memory/content_log.json ] || echo '{"reels": []}' > memory/content_log.json
python3 tools/doctor.py
