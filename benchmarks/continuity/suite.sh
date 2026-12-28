#!/usr/bin/env bash
# Six paid teams in a new private directory. Never default to a working repository.
set -euo pipefail
umask 077
if [[ $# != 2 || $1 != --live || ! -d $2 || ! -w $2 ]]; then
    echo "Usage: bash suite.sh --live /mounted/writable/scratch-root" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$here/../.." && pwd -P)
root=$(cd "$2" && pwd -P)
case "$root/" in "$repo/"*) echo "Use scratch outside HCO" >&2; exit 2;; esac
for tool in git hcom claude codex node bwrap python3 timeout; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
for file in "$repo/hco_inbox.py" "$HOME/.claude/.credentials.json" "$HOME/.codex/auth.json"; do
    test -r "$file" || { echo "Missing $file" >&2; exit 1; }
done
budget=$((1536*1024*1024))
echo "Budget for all teams: $budget bytes"
df -h "$root"
if (( $(df -PB1 "$root" | awk 'END {print $4}') < budget+2147483648 )); then
    echo "Insufficient headroom" >&2
    exit 1
fi
run=$(mktemp -d "$root/continuity-XXXXXXXX")
echo "Run directory: $run"
cd "$run"
mkdir results
{
    echo "budget_bytes=$budget"
    git -C "$repo" rev-parse HEAD
    (cd "$repo" && sha256sum hcom-project hco_context.py hco_inbox.py templates/*.md)
    python3 --version
} >results/provenance.txt
for task in ledger lut; do
    for arm in reference legacy managed; do
        echo "$task $arm"
        timeout 600 python3 -B "$here/run.py" --live --scratch "$run" --task "$task" --arm "$arm" \
            >"results/$task-$arm.log" 2>&1 &
        pid=$!
        while kill -0 "$pid" 2>/dev/null; do
            bytes=$(du -sb . 2>/dev/null | cut -f1 || true)
            echo "$(date +%s) $bytes" >>results/disk.log
            if [[ -z "$bytes" ]] || ((bytes>budget)); then
                kill -TERM "$pid" || true
                wait "$pid" || true
                echo "Scratch usage unknown or over budget" >&2
                exit 1
            fi
            sleep 2
        done
        wait "$pid" || { tail -20 "results/$task-$arm.log" >&2; exit 1; }
    done
done
python3 -B "$here/report.py" --results results --save
