#!/bin/sh
# Every state at once, in separate copies of the app: shoot.sh OUTDIR SCALE
export QT_QPA_PLATFORM=offscreen QT_SCALE_FACTOR=$2
cd "$(dirname "$0")/../.."
for g in "start_page running" "record dark" "review" "summary ask" "translation export"; do
  set -- "$1" "$2" $g; out=$1; shift 2
  ${PY:-python} scripts/film/shoot.py "$out" "$@" > "$out-$1.log" 2>&1 &
  set -- "$out" "$QT_SCALE_FACTOR"
done
wait
grep -l Traceback "$1"-*.log && tail -n 4 "$1"-*.log
ls "$1" | wc -l
