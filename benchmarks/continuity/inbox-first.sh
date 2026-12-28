#!/usr/bin/env bash
# Compare pairs, two live teams at a time. All client state stays within a new private run.
set -euo pipefail
umask 077
suite=inbox-first
if [[ ${1:-} == --targeted ]]; then suite=targeted; shift; fi
if [[ $# != 2 || $1 != --live || ! -d $2 || ! -w $2 ]]; then
    echo "Usage: bash inbox-first.sh [--targeted] --live /mounted/writable/scratch-root" >&2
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
run=$(mktemp -d "$root/$suite-XXXXXXXX")
echo "Run directory: $run"
cd "$run"
mkdir results
{
    echo "budget_bytes=$budget"
    git -C "$repo" rev-parse HEAD
    (cd "$repo" && sha256sum hcom-project hco_context.py hco_inbox.py templates/*.md)
    python3 --version
} >results/provenance.txt
pids=()
stop_pair() {
    for pid in "${pids[@]}"; do kill -TERM "$pid" 2>/dev/null || true; done
    wait || true
}
trap 'stop_pair; exit 1' INT TERM
pair() {
    local variant=$1 spec task strategy bytes failed=0
    shift
    pids=()
    for spec in "$@"; do
        task=${spec%%:*}
        strategy=${spec#*:}
        echo "$task $variant $strategy"
        timeout 600 python3 -B "$here/run.py" --source "$repo" --live --scratch "$run" \
            --task "$task" --arm managed --case "$variant" --strategy "$strategy" \
            >"results/$task-$variant-$strategy.log" 2>&1 &
        pids+=("$!")
    done
    while kill -0 "${pids[0]}" 2>/dev/null || kill -0 "${pids[1]}" 2>/dev/null; do
        bytes=$(du -sb . 2>/dev/null | cut -f1 || true)
        echo "$(date +%s) $bytes" >>results/disk.log
        if [[ -z "$bytes" ]] || ((bytes>budget)); then
            stop_pair
            echo "Scratch usage unknown or over budget" >&2
            exit 1
        fi
        sleep 2
    done
    for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
    pids=()
    if ((failed)); then tail -n 16 results/"$task-$variant-"*.log >&2; exit 1; fi
}
if [[ $suite == targeted ]]; then
    pair gap ledger:history ledger:targeted
    pair gap lut:targeted lut:history
    pair gap ledger:targeted-status lut:targeted-status
else
    pair normal ledger:free ledger:inbox-first
    pair normal lut:inbox-first lut:free
    pair gap ledger:inbox-first ledger:free
    pair gap lut:free lut:inbox-first
fi
python3 -B "$here/report.py" "--$suite" --results results --save
