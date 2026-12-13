#!/usr/bin/env bash
# Adapted from GGGODLIN/gggodlin-cc-harness scripts/poll-liveness.sh (MIT).
#
# poll-liveness.sh: three-signal liveness poll for a background reviewer (done / dead / stuck).
#
# Invariants:
#   1. success marker in an artifact -> final, exit 0
#   2. process gone (pgrep finds nothing) and no marker -> final, exit 2 (tokens are spent;
#      retrying is the only option)
#   3. artifact mtime idle -> only a prompt to check (2) and report; this script never kills.
#      Idle with the process alive may be long reasoning; a wrong kill doubles the tokens.
#   Artifacts are located by content (the workdir string), not by session id: wrapper and main
#   session ids need not share a prefix, and a global glob in a multi-session machine picks up
#   other sessions' rollouts (a false "alive" signal).
#
# Usage 1: locate codex rollouts (all matches, wrapper included; poll disambiguates them)
#   poll-liveness.sh find-rollout <workdir> [<since-epoch>]
#   Looks under ${CODEX_HOME:-~/.codex}/sessions. exit 1 when nothing matches.
#
# Usage 2: poll (one round of at most --deadline seconds; keep it under the caller's timeout)
#   poll-liveness.sh poll --pgrep <pattern> --success <grep-ERE> \
#     [--idle 300] [--stuck 900] [--deadline 540] [--interval 10] <artifact-file...>
#   exit 0 = DONE           any artifact holds the success pattern
#   exit 1 = STILL_RUNNING  deadline reached, signals healthy -> poll again in the next call
#   exit 2 = DEAD           process gone, no success marker -> caller retries
#   exit 3 = STUCK_SUSPECT  idle > stuck with the process alive -> ask the user; killing is
#                           the caller's decision
#   exit 64 = usage error

set -u

mode="${1:-}"
shift || true

# GNU first: GNU `stat -f` means file-system status and would print a non-number.
mtime() {
  stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null || echo 0
}

newest_mtime() {
  local newest=0 file stamp
  for file in "$@"; do
    [ -f "$file" ] || continue
    stamp=$(mtime "$file")
    [ "$stamp" -gt "$newest" ] && newest=$stamp
  done
  echo "$newest"
}

case "$mode" in
  find-rollout)
    workdir="${1:?usage: find-rollout <workdir> [<since-epoch>]}"
    since="${2:-0}"
    sessions="${CODEX_HOME:-$HOME/.codex}/sessions"
    found=0
    for file in "$sessions"/*/*/*/rollout-*.jsonl; do
      [ -f "$file" ] || continue
      [ "$(mtime "$file")" -ge "$since" ] || continue
      if head -5 "$file" | grep -qF -- "$workdir"; then
        echo "$file"
        found=1
      fi
    done
    [ "$found" -eq 1 ] || {
      echo "NO_ROLLOUT_FOUND for $workdir (since=$since)" >&2
      exit 1
    }
    ;;

  poll)
    idle=300
    stuck=900
    deadline=540
    interval=10
    pgrep_pat=""
    success_pat=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --pgrep) pgrep_pat="${2:-}"; shift 2 ;;
        --success) success_pat="${2:-}"; shift 2 ;;
        --idle) idle="${2:-}"; shift 2 ;;
        --stuck) stuck="${2:-}"; shift 2 ;;
        --deadline) deadline="${2:-}"; shift 2 ;;
        --interval) interval="${2:-}"; shift 2 ;;
        --) shift; break ;;
        *) break ;;
      esac
    done
    if [ -z "$pgrep_pat" ] || [ -z "$success_pat" ] || [ $# -lt 1 ]; then
      echo "usage: poll --pgrep <pat> --success <pat> [--idle N] [--stuck N] [--deadline N] [--interval N] <file...>" >&2
      exit 64
    fi
    for number in "$idle" "$stuck" "$deadline" "$interval"; do
      case "$number" in
        '' | *[!0-9]*)
          echo "poll: numeric options must be non-negative integers" >&2
          exit 64
          ;;
      esac
    done

    end=$(($(date +%s) + deadline))
    warned=0
    warned_pgrep=0
    while [ "$(date +%s)" -lt "$end" ]; do
      if grep -qE -- "$success_pat" "$@" 2>/dev/null; then
        echo "DONE at $(date '+%H:%M:%S')"
        exit 0
      fi
      # pgrep: 0 = found, 1 = none. Anything else (a sandbox without a process list answers 3)
      # proves nothing, so the death signal is skipped rather than reported as DEAD.
      pgrep -f -- "$pgrep_pat" >/dev/null 2>&1
      pgrep_rc=$?
      if [ "$pgrep_rc" -gt 1 ] && [ "$warned_pgrep" -eq 0 ]; then
        echo "warn: pgrep cannot list processes (exit $pgrep_rc); liveness unknown, relying on marker and idle time"
        warned_pgrep=1
      fi
      if [ "$pgrep_rc" -eq 1 ]; then
        sleep 2 # a process that just ended may still be flushing; check the marker once more
        if grep -qE -- "$success_pat" "$@" 2>/dev/null; then
          echo "DONE (process exited) at $(date '+%H:%M:%S')"
          exit 0
        fi
        echo "DEAD — process gone, no success marker, at $(date '+%H:%M:%S')"
        exit 2
      fi
      age=$(($(date +%s) - $(newest_mtime "$@")))
      if [ "$age" -gt "$stuck" ]; then
        echo "STUCK_SUSPECT — idle ${age}s, process alive or unknown; NOT killing (ask the user)"
        exit 3
      fi
      if [ "$age" -gt "$idle" ] && [ "$warned" -eq 0 ]; then
        echo "warn: artifact idle ${age}s, process alive — may be long reasoning, still waiting"
        warned=1
      fi
      sleep "$interval"
    done
    echo "STILL_RUNNING — deadline reached, signals healthy (idle $(($(date +%s) - $(newest_mtime "$@")))s)"
    exit 1
    ;;

  *)
    echo "usage: poll-liveness.sh find-rollout|poll ..." >&2
    exit 64
    ;;
esac
