#!/usr/bin/env bash
# A series of runs through the Linux launcher, one after the other, and a table of what each did:
# the soak of docs/linux-macos-plan.md's Phase 3 (ten runs of 30 minutes without a fault).
#
#   scripts/soak-proton.sh [--pause <seconds>] [--table <file>] <runs> <minutes> [launcher options...]
#
# Each run is `play-proton.sh <launcher options> --close-on-fault --minutes <minutes> --set
# VICTORY_AUTOPILOT=1`, so a run ends from its own window: at the first stop sign, or after the
# minutes. The launcher options are passed on as they were typed (--game and the rest); the three
# things this script sets itself are refused where the caller gives them as well, as are --tool,
# --precompile, --dry-run and --help, which make no run. The launcher is the one beside this script.
#   --pause <seconds>   rest between runs, 0 to 3600, default 120. A guess, not a measurement: Wine's
#                       server and the driver let go of the last run's memory in some seconds after
#                       its process has ended, and 120 seconds are a fifteenth of the shortest run
#                       the plan asks for (30 minutes). Raise it if a run's first minutes show the
#                       card still full.
#   --table <file>      where the table is appended; default: soak-table.txt in the log folder the
#                       launcher names (the folder is found out from the first run)
#
# What it does with a run's results: the launcher prints where the run's record and log are (the
# line "the run's record and log: <folder>"), and that folder is read after the run, for the files
# newer than a mark made just before it: the newest run-record-*.txt, and every
# victory-nvidia-play-*.log (a run that restarts leaves several). Two series at once in one prefix
# would share them: not supported. From them, one row a run:
#   minutes   from the record's "started" and "ended" lines
#   lines     frame lines of the layer's once-a-second line that count (as many draws as
#             summarize-frame-log.py's own default asks for)
#   median    median frames a second of those lines, by summarize-frame-log.py's own code
#   least     the least frames a second among them, from the same code's own reading of the lines
#   slowest   the line with the most ms/frame, and how many minutes after the first line it was
#   ram       the least "MB free" the record has: today that is the one figure of the start
#             ("memory ... MB free at the start"), the launcher does not sample it during the run
#   stop signs   the record's "stop signs" line
# and the rows are printed at the end as a block with the date, the commit of this checkout and the
# launcher options (the title's folder and the home folder taken out), and the block is appended to
# the table file, so that several series can be laid side by side. A row is also said as the run ends.
#
# What it never does: end a run. No kill, no signal, no timeout around the launcher: the launcher
# starts in the background of this script, where Ctrl+C does not reach it (and the title is in a
# session of its own, as the launcher sees to), and what the launcher is told is only to ask the
# window to close, as its own options do. Ctrl+C or a closed terminal here ends the series after the
# run that is going, and the table is written. Nothing here starts a run after one that failed.
#
# Ends with:
#   0    every run was made and none failed
#   2    refused at the start (nothing was started)
#   3    stopped: a run had a stop sign (the launcher's status 3, or signs in the record)
#   4    stopped: the launcher ended a run with another status that is not 0 (it is said which)
#   5    stopped: a run ended with status 0 and left no record to read, so it cannot be shown clean
#   130  stopped by Ctrl+C or a closed terminal, between runs; no run had failed
# 3, 4 and 5 stop the series at once, with the table of the runs that were made.
set -uo pipefail
# (no -e: a failed run is a result here, and every path out of the loop ends with the table)

die() { echo "soak-proton: $*" >&2; exit 2; }
# (a terminal that was closed, or a pipe nobody reads, takes no more output: that ends nothing here)
say() { echo "soak-proton: $*" || true; }
warn() { echo "soak-proton: warning: $*" >&2 || true; }

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
launcher=$here/play-proton.sh
summarizer=$here/summarize-frame-log.py

pause=120 table=
need() { [[ $# -ge 2 && -n $2 ]] || die "$1 needs a value"; }
while (($#)); do
    case $1 in
        --pause) need "$@"; pause=$2; shift ;;
        --table) need "$@"; table=$2; shift ;;
        -h|--help) sed -n '2,/^set -uo/p' "${BASH_SOURCE[0]}" | sed -E '$d; s/^# ?//'; exit 0 ;;
        -*) die "not an option of the soak: $1 (its own go before the two numbers, the launcher's after them; --help lists them)" ;;
        *) break ;;
    esac
    shift
done
(($# >= 2)) || die "usage: soak-proton.sh [--pause <seconds>] [--table <file>] <runs> <minutes> [launcher options...]"
runs=$1 minutes=$2
shift 2
args=("$@")

# ---- what cannot work ----
[[ $runs =~ ^[1-9][0-9]{0,2}$ ]] || die "<runs> is a whole number from 1 to 999"
[[ $minutes =~ ^[1-9][0-9]{0,3}$ ]] && ((minutes <= 1440)) || die "<minutes> is a whole number from 1 to 1440"
[[ $pause =~ ^(0|[1-9][0-9]{0,3})$ ]] && ((pause <= 3600)) || die "--pause is a whole number of seconds from 0 to 3600"
[[ -f $launcher && -x $launcher ]] || die "no play-proton.sh beside this script (it makes the runs)"
[[ -f $summarizer ]] || die "no summarize-frame-log.py beside this script (it reads the layer's lines)"
command -v python3 >/dev/null || die "python3 is not installed (it reads the layer's lines)"
if [[ -n $table ]]; then
    # a series of hours must not end at a table it cannot write
    [[ ! -d $table ]] || die "--table names a folder, not a file"
    dir=$(dirname -- "$table")
    [[ -d $dir && -w $dir ]] || die "--table: the folder $dir is not there or cannot be written"
    [[ ! -e $table || -w $table ]] || die "--table: $table cannot be written"
fi
has_game=
i=0
while ((i < ${#args[@]})); do
    a=${args[$i]}
    case $a in
        --close-on-fault|--minutes) die "$a is set here (every run gets --close-on-fault and --minutes <minutes>)" ;;
        --tool|--precompile|--dry-run|-h|--help) die "$a makes no run: the soak is for runs of the title" ;;
        --game) has_game=1 ;;
        --set)
            i=$((i + 1))
            [[ ${args[$i]:-} != VICTORY_AUTOPILOT=* ]] || die "VICTORY_AUTOPILOT is set here (every run gets it on, through --set)"
            ;;
    esac
    i=$((i + 1))
done
[[ -n $has_game ]] || die "--game is missing: every run needs the title's folder (the launcher's own option)"

# ---- what is said in the table ----
# the title's folder can carry the title's name, and a home folder a person's: a table is made to be
# laid beside others and passed on, so neither is in it
options=
for ((i = 0; i < ${#args[@]}; i++)); do
    a=${args[$i]}
    if [[ $a == --game && $((i + 1)) -lt ${#args[@]} ]]; then
        options+="--game <the title's folder> "
        i=$((i + 1))
        continue
    fi
    q=$(printf '%q' "$a")
    options+="${q//"$HOME"/\~} "
done
options=${options% }
commit=$(git -C "$here" rev-parse --short HEAD 2>/dev/null || echo unknown)
series_started=$(date '+%F %T')

work=$(mktemp -d "${TMPDIR:-/tmp}/soak-proton.XXXXXX") || die "no folder for this series' own files"
trap 'rm -rf "$work"' EXIT
# Ctrl+C and a closed terminal end the series between runs; a run is never reached (see above)
interrupted=
trap 'interrupted=1' INT HUP

# measure <log folder> <mark>: the figures of the run that made files newer than the mark, on one
# line, fields apart by |, "-" where there is none:
#   minutes|lines|median|least|slowest|ram|signs|record
# where the last field is "yes" when a record of the run was found
measure() {
    local folder=$1 mark=$2 record
    local logs=()
    record=$(find "$folder" -maxdepth 1 -name 'run-record-*.txt' -newer "$mark" 2>/dev/null | sort | tail -n 1)
    mapfile -t logs < <(find "$folder" -maxdepth 1 -name 'victory-nvidia-play-*.log' -newer "$mark" 2>/dev/null | sort)
    # (-I: the files it reads are the title's runs' own, and this folder's modules must not be taken in)
    ( trap '' INT HUP; python3 -I - "$summarizer" "$record" "${logs[@]}" ) <<'PY'
import importlib.util, inspect, re, sys
from datetime import datetime

module, record, *logs = sys.argv[1:]
spec = importlib.util.spec_from_file_location("summarize_frame_log", module)
frame_log = importlib.util.module_from_spec(spec)
spec.loader.exec_module(frame_log)


def lines():
    for path in logs:
        with open(path, encoding="utf-8-sig", errors="replace") as log:
            yield from log


# the same lines summarize() counts: a world with this many draws a frame, nothing of the menus
min_draws = inspect.signature(frame_log.summarize).parameters["min_draws"].default
report = frame_log.summarize(lines())
frames = frame_log.read_samples(lines())[0]
world = [f for f in frames if f[4] >= min_draws]
out = {"lines": "-", "median": "-", "least": "-", "slowest": "-", "minutes": "-", "ram": "-", "signs": "-", "record": "-"}
if report["samples"] and world:
    slow = max(world, key=lambda f: f[2])
    out["lines"] = str(report["samples"])
    out["median"] = f'{report["median_fps"]:g}'
    out["least"] = f"{min(f[1] for f in world):g}"
    out["slowest"] = f"{slow[2]:g} ms at {(slow[0] - frames[0][0]) / 60:.1f} min"
if record:
    out["record"] = "yes"
    text = open(record, encoding="utf-8", errors="replace").read()
    began = re.search(r"^started (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)$", text, re.M)
    ended = re.search(r"^ended (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) status \d+$", text, re.M)
    if began and ended:
        span = datetime.fromisoformat(ended[1]) - datetime.fromisoformat(began[1])
        out["minutes"] = f"{span.total_seconds() / 60:.1f}"
    free = [int(n) for n in re.findall(r"^memory .*?(\d+) MB free", text, re.M)]
    if free:
        out["ram"] = str(min(free))
    signs = re.search(r"^stop signs (.+)$", text, re.M)
    if signs:
        out["signs"] = signs[1]
print("|".join(out[k] for k in ("minutes", "lines", "median", "least", "slowest", "ram", "signs", "record")))
PY
}

row_format='%-4s %-6s %-8s %-6s %-8s %-8s %-24s %-8s %s\n'
rows=()
logs_folder=
made=0
result=
exit_with=0

for ((n = 1; n <= runs; n++)); do
    if ((n > 1)); then
        say "resting $pause seconds before run $n"
        sleep "$pause"
        if [[ -n $interrupted ]]; then
            result="interrupted (Ctrl+C or a closed terminal) after run $made of $runs; no run had failed"
            exit_with=130
            break
        fi
    fi
    mark=$work/mark-$n out=$work/out-$n status_file=$work/status-$n
    : > "$mark"
    : > "$out"
    say "run $n of $runs: $minutes minutes"
    # In the background, with Ctrl+C and a closed terminal ignored: a non-interactive shell does that
    # for background jobs, and it is written here as well so that nobody takes it out. Its own status
    # goes to a file, so that a signal this script gets cannot be taken for it.
    ( trap '' INT HUP; "$launcher" "${args[@]}" --close-on-fault --minutes "$minutes" --set VICTORY_AUTOPILOT=1 >"$out" 2>&1 </dev/null; echo "$?" >"$status_file" ) &
    runner=$!
    # the launcher's lines, as they come; it ends when the launcher's shell has (tail only reads)
    tail -n +1 -f --pid="$runner" "$out" &
    follower=$!
    while [[ ! -s $status_file ]]; do
        wait "$runner" 2>/dev/null
        if [[ ! -s $status_file ]] && ! kill -0 "$runner" 2>/dev/null; then
            echo 255 > "$status_file"
            warn "the launcher's shell went away without a status"
        fi
    done
    wait "$follower" 2>/dev/null
    status=$(<"$status_file")
    made=$n

    # where the run's record and log are: the line the launcher printed (the one at the end, else the
    # one at the start); no path is made up
    folder=$(sed -n "s/^play-proton: the run's record and log: //p" "$out" | tail -n 1)
    [[ -n $folder ]] || folder=$(sed -n 's/^play-proton: starting; its log goes to //p' "$out" | tail -n 1)
    measured='-|-|-|-|-|-|-|-'
    if [[ -n $folder && -d $folder ]]; then
        [[ -n $logs_folder ]] || logs_folder=$folder
        if got=$(measure "$folder" "$mark") && [[ -n $got ]]; then
            measured=$got
        else
            warn "the files of run $n in $folder could not be read"
        fi
    else
        warn "the launcher named no log folder for run $n"
    fi
    IFS='|' read -r r_minutes r_lines r_median r_least r_slowest r_ram r_signs r_record <<<"$measured"
    # shellcheck disable=SC2059
    rows+=("$(printf "$row_format" "$n" "$status" "$r_minutes" "$r_lines" "$r_median" "$r_least" "$r_slowest" "$r_ram" "$r_signs")")
    say "run $n ended with status $status: ${r_minutes} minutes, median ${r_median} fps, least ${r_least} fps, stop signs ${r_signs}"
    # (a run that is stopped by a sign, or by another status, is meant to end early: no word on it)
    if [[ $status == 0 && $r_minutes =~ ^[0-9.]+$ ]] && ((${r_minutes%.*} < minutes)); then
        warn "run $n ran $r_minutes of the $minutes minutes (it ended earlier, from its own window or by itself)"
    fi
    [[ $r_lines != - ]] || warn "run $n has no frame lines of the world to count"

    # the stop: a sign in the kernel's log (the launcher says it with 3; the record is read too, in
    # case another status hid it), another status, or a run that left nothing to be shown clean by
    has_signs=
    [[ $r_signs == - || $r_signs == none || $r_signs == "not known"* ]] || has_signs=1
    if [[ $status == 3 || -n $has_signs ]]; then
        result="stopped after run $n of $runs: a stop sign (launcher status $status, stop signs: $r_signs)"
        exit_with=3
        break
    elif [[ $status != 0 ]]; then
        result="stopped after run $n of $runs: the launcher ended it with status $status (not a stop sign of the kernel's log)"
        exit_with=4
        break
    elif [[ $r_record != yes ]]; then
        result="stopped after run $n of $runs: it ended with status 0 and left no record to read"
        exit_with=5
        break
    fi
    if [[ -n $interrupted ]]; then
        result="interrupted (Ctrl+C or a closed terminal) after run $n of $runs; no run had failed"
        exit_with=130
        break
    fi
done
[[ -n $result ]] || result="all $runs runs made, none failed"

# ---- the table ----
block=$(
    echo "series $series_started, commit $commit (of this script's checkout), $made of $runs runs of $minutes minutes, pause $pause seconds"
    echo "options $options"
    echo "set by the soak: --close-on-fault --minutes $minutes --set VICTORY_AUTOPILOT=1"
    # shellcheck disable=SC2059
    printf "$row_format" run status minutes lines median least slowest "ram MB" "stop signs"
    printf '%s\n' "${rows[@]}"
    echo "result: $result"
)
echo "$block" || true
if [[ -z $table && -n $logs_folder ]]; then table=$logs_folder/soak-table.txt; fi
if [[ -z $table ]]; then
    warn "no log folder was named by the launcher and no --table given: the table is not kept in a file"
else
    # (a blank line between two series)
    if { [[ ! -s $table ]] || echo; echo "$block"; } >> "$table" 2>/dev/null; then
        say "the table is appended to $table"
    else
        warn "the table could not be appended to $table"
    fi
fi
exit "$exit_with"
