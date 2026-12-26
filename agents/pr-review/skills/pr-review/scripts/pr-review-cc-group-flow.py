#!/usr/bin/env python3
# Adapted from GGGODLIN/gggodlin-cc-harness scripts/pr-review-cc-group-flow.py (MIT).
"""Plan and reduce the Claude reviewer seats of a multi-target, range or local review set.

`plan` builds one dispatch per selected Claude angle (never one per target); `reduce` folds the
initial replies and at most one repair reply into a fixed ledger and the group-report payload.
"""

import argparse
import errno
import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
from pathlib import Path

TARGETS_SCRIPT = Path(__file__).with_name("pr-review-targets.py")
SAFE_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
# Claude seats only. spec-compliance is a plain Claude seat fed with imp Contracts and issues.
CC_INITIAL_ANGLES = {"context-aware primary", "security", "spec-compliance"}
VALID_DISPOSITIONS = {None, "reviewed", "skipped"}
RESPONSE_LIST_FIELDS = (
    "findings",
    "missed_files",
    "new_interfaces",
    "accounted_files",
    "checks",
)
# Targets whose files every reply must account for (accounted_files), not only the ones it flags.
COVERAGE_KINDS = {"range", "local"}
# Only the primary reviewer covers files; a security or spec reply never stands in for it.
PRIMARY_ANGLE = "context-aware primary"


def is_valid_disposition(item):
    if not isinstance(item, dict):
        return False
    disposition = item.get("disposition")
    return (disposition is None or isinstance(disposition, str)) and (
        disposition in VALID_DISPOSITIONS
    )


def load_targets_module():
    spec = importlib.util.spec_from_file_location("pr_review_targets", TARGETS_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TARGETS = load_targets_module()


def selected_cells(selection):
    if not isinstance(selection, list):
        return []
    result = []
    seen = set()
    for cell in selection:
        if not isinstance(cell, dict):
            continue
        if cell.get("status") not in (None, "selected"):
            continue
        seat = str(cell.get("seat") or "")
        angle = str(cell.get("angle") or seat)
        key = (seat, angle)
        if not seat or angle not in CC_INITIAL_ANGLES or key in seen:
            continue
        seen.add(key)
        result.append({**cell, "seat": seat, "angle": angle})
    return result


def is_range(target):
    return target.get("kind") == "range"


def needs_coverage(target):
    return target.get("kind") in COVERAGE_KINDS


def range_material(target):
    return {
        "kind": "range",
        "target_identity": target["target_identity"],
        "destination_repo": target.get("destination_repo"),
        "target_branch": target.get("target_branch"),
        "review_root": target.get("review_root"),
        "start": dict(target.get("start") or {}),
        "end": dict(target.get("end") or {}),
        "review_diff": dict(target.get("review_diff") or {}),
        "entry_files": list(target.get("entry_files") or []),
        "excluded_files": list(target.get("excluded_files") or []),
        "related_prs": list(target.get("related_prs") or []),
        "changed_files": list(target.get("changed_files") or []),
        "rules": dict(target.get("rules") or {}),
        "materials": dict(target.get("materials") or {}),
    }


def target_material(target):
    if is_range(target):
        return range_material(target)
    material = {
        "target_identity": target["target_identity"],
        "destination_repo": target.get("destination_repo"),
        "review_root": target.get("review_root"),
        "head": target.get("head"),
        "base": target.get("base"),
        "authored_diff_base": target.get("authored_diff_base"),
        "changed_files": list(target.get("changed_files") or []),
        "rules": dict(target.get("rules") or {}),
        "materials": dict(target.get("materials") or {}),
    }
    if target.get("kind") == "local":
        material.update(
            {
                "kind": "local",
                "ref": target.get("ref"),
                "review_diff": dict(target.get("review_diff") or {}),
                "worktree_dirty": bool(target.get("worktree_dirty")),
            }
        )
    return material


def ownership_for(state, cell):
    rows = state.get("division_of_labor") or []
    row = next(
        (item for item in rows if str(item.get("seat") or "") == cell["seat"]), None
    )
    if row is not None:
        return list(row.get("primary_material") or [])
    return [
        {
            "target_identity": target["target_identity"],
            "changed_files": list(target.get("changed_files") or []),
        }
        for target in state.get("targets") or []
    ]


def dispatch_id(cell, index):
    value = f"{index}\0{cell['seat']}\0{cell['angle']}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def flow_mode(targets):
    if any(is_range(target) for target in targets):
        return "range"
    if any(target.get("kind") == "local" for target in targets):
        return "local"
    return "multi-target"


def unaccounted_files(targets, accounted):
    return [
        {"target_identity": target["target_identity"], "file": path}
        for target in targets
        if needs_coverage(target)
        for path in target.get("changed_files") or []
        if (target["target_identity"], path) not in accounted
    ]


def primary_accounted(dispatch, response):
    if dispatch["angle"] != PRIMARY_ANGLE:
        return []
    return (response or {}).get("accounted_files") or []


def coverage_counts(targets, accounted_items, unverified_files):
    # Replies without a disposition count as reviewed; a reviewed claim from one primary outranks
    # another primary's skip because the file was read. Any other value (a typo like "SKIPPED")
    # stays unaccounted: counting it as reviewed inflates coverage.
    buckets = {None: set(), "reviewed": set(), "skipped": set()}
    for item in accounted_items:
        if not isinstance(item, dict):
            continue
        disposition = item.get("disposition")
        if disposition is not None and not isinstance(disposition, str):
            continue
        bucket = buckets.get(disposition)
        if bucket is not None:
            bucket.add(item_key(item))
    reviewed = buckets[None] | buckets["reviewed"]
    skipped = buckets["skipped"]
    unverified = {item_key(item) for item in unverified_files if isinstance(item, dict)}
    counts = {"total": 0, "reviewed": 0, "skipped": 0, "unaccounted": 0}
    for key in (
        (target["target_identity"], path)
        for target in targets
        if needs_coverage(target)
        for path in target.get("changed_files") or []
    ):
        counts["total"] += 1
        if key in unverified or key not in reviewed | skipped:
            counts["unaccounted"] += 1
        elif key in reviewed:
            counts["reviewed"] += 1
        else:
            counts["skipped"] += 1
    return counts


def blocked(mode, reason, status="BLOCKED", coverage_state="UNVERIFIED"):
    return {
        "status": status,
        "mode": mode,
        "reason": reason,
        "dispatches": [],
        "coverage": {"state": coverage_state, "unverified": []},
    }


def plan_dispatch(state, selection, confirmation):
    raw_targets = state.get("targets") if isinstance(state, dict) else None
    targets = (
        [t for t in raw_targets if isinstance(t, dict)]
        if isinstance(raw_targets, list)
        else []
    )
    if not targets:
        return blocked("multi-target", "targets-missing")
    mode = flow_mode(targets)
    if len(targets) == 1 and mode == "multi-target":
        return blocked(
            "legacy-single-target",
            "single-target-uses-existing-flow",
            "SKIPPED",
            "LEGACY",
        )
    decision = TARGETS.dispatch_decision(state, bool(confirmation))
    if not decision["allowed"]:
        return blocked(mode, decision["reason"])
    cells = selected_cells(selection)
    if not cells:
        return blocked(mode, "cc-not-selected", "SKIPPED")
    dispatches = []
    for index, cell in enumerate(cells, start=1):
        dispatches.append(
            {
                "dispatch_id": dispatch_id(cell, index),
                "phase": "initial",
                "seat": cell["seat"],
                "angle": cell["angle"],
                "targets": [target_material(target) for target in targets],
                "file_ownership": ownership_for(state, cell),
                "extra_context": next(
                    (
                        list(item.get("extra_context") or [])
                        for item in state.get("division_of_labor") or []
                        if str(item.get("seat") or "") == cell["seat"]
                    ),
                    [],
                ),
            }
        )
    return {
        "status": "READY",
        "mode": mode,
        "reason": "confirmed",
        "dispatches": dispatches,
        "coverage": {"state": "PENDING", "unverified": []},
    }


def failed_entry(dispatch, status, error):
    return {
        "dispatch_id": dispatch["dispatch_id"],
        "seat": dispatch["seat"],
        "angle": dispatch["angle"],
        "phase": dispatch["phase"],
        "status": status,
        "error": str(error),
    }


def invoke_reviewer(reviewer, dispatch):
    try:
        response = reviewer(dispatch)
    except TimeoutError as error:
        return None, failed_entry(dispatch, "TIMEOUT", error)
    except Exception as error:  # noqa: BLE001 - any reviewer crash is a failed seat, not a crash
        return None, failed_entry(dispatch, "FAILED", error)
    if not isinstance(response, dict) or response.get("status") != "ok":
        reason = (
            response.get("reason") if isinstance(response, dict) else "invalid-response"
        )
        return None, failed_entry(dispatch, "FAILED", reason or "reviewer-failed")
    for field in RESPONSE_LIST_FIELDS:
        value = response.get(field)
        if value is not None and (
            not isinstance(value, list)
            or not all(isinstance(item, dict) for item in value)
        ):
            return None, failed_entry(
                dispatch, "FAILED", f"invalid-response-field:{field}"
            )
    return response, None


def item_key(item):
    return str(item.get("target_identity") or ""), str(item.get("file") or "")


def interface_checks(interfaces, repair_response):
    returned = {
        str(item.get("interface_id") or ""): item
        for item in (repair_response or {}).get("checks") or []
        if isinstance(item, dict) and item.get("interface_id")
    }
    result = []
    for interface in interfaces:
        interface_id = str(interface.get("interface_id") or "")
        check = returned.get(interface_id) or {}
        status = (
            "completed"
            if check.get("status") == "completed" and check.get("evidence")
            else "unverified"
        )
        result.append(
            {
                **interface,
                "status": status,
                "evidence": str(check.get("evidence") or ""),
            }
        )
    return result


def ledger_path(state):
    run_id = str(state.get("run_id") or "")
    preparation_path = state.get("preparation_path")
    if not preparation_path or not SAFE_RUN_ID.fullmatch(run_id) or ".." in run_id:
        return None
    root = Path(str(preparation_path)).expanduser().resolve(strict=False).parent
    path = root / "materials" / run_id / "cc-group-ledger.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def write_ledger(state, result):
    path = ledger_path(state)
    if path is None:
        return None
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", dir=path.parent, delete=False, encoding="utf-8"
        ) as handle:
            temporary = Path(handle.name)
            handle.write(json.dumps(result, ensure_ascii=False, sort_keys=True))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return str(path)


def run_group_review(request, reviewer):
    state = request.get("state") if isinstance(request.get("state"), dict) else {}
    # Same selection source as `plan`: the request, else the finalized preparation state.
    selection = request.get("selection") or state.get("selection") or []
    plan = plan_dispatch(state, selection, request.get("confirmation"))
    if plan["status"] != "READY":
        return {
            **plan,
            "dispatch_ledger": [],
            "failed_seats": [],
            "new_interface_checks": [],
            "repair_rounds": 0,
            "group_payload": None,
            "reviewer_call_count": 0,
        }

    dispatch_ledger = []
    failed_seats = []
    findings = []
    missed_files = []
    missed_keys = set()
    new_interfaces = []
    seen_interface_ids = set()
    initial_accounted = set()
    accounted_items = []
    reviewer_call_count = 0
    for dispatch in plan["dispatches"]:
        reviewer_call_count += 1
        response, failure = invoke_reviewer(reviewer, dispatch)
        if failure:
            failed_seats.append(failure)
            dispatch_ledger.append(failure)
            continue
        dispatch_ledger.append(
            {
                "dispatch_id": dispatch["dispatch_id"],
                "seat": dispatch["seat"],
                "angle": dispatch["angle"],
                "phase": "initial",
                "status": "COMPLETED",
                "targets": dispatch["targets"],
                "file_ownership": dispatch["file_ownership"],
            }
        )
        findings.extend(response.get("findings") or [])
        for item in response.get("missed_files") or []:
            key = item_key(item)
            if key not in missed_keys:
                missed_keys.add(key)
                missed_files.append(item)
        for item in response.get("new_interfaces") or []:
            iface_id = str(item.get("interface_id") or "")
            if iface_id and iface_id in seen_interface_ids:
                continue
            if iface_id:
                seen_interface_ids.add(iface_id)
            new_interfaces.append(item)
        reply_accounted = primary_accounted(dispatch, response)
        accounted_items.extend(reply_accounted)
        initial_accounted.update(
            item_key(item) for item in reply_accounted if is_valid_disposition(item)
        )
    # Without a selected primary there is no coverage to claim or to repair (steps/verify.md 4.5).
    primary_selected = any(
        item["angle"] == PRIMARY_ANGLE for item in plan["dispatches"]
    )
    for item in (
        unaccounted_files(state.get("targets") or [], initial_accounted)
        if primary_selected
        else []
    ):
        key = item_key(item)
        if key not in missed_keys:
            missed_keys.add(key)
            missed_files.append(item)

    repair_response = None
    repair_rounds = 0
    repair_seat = str(request.get("repair_seat") or "")
    repair_source = next(
        (item for item in plan["dispatches"] if item["seat"] == repair_seat), None
    )
    if (missed_files or new_interfaces) and repair_source is not None:
        repair_rounds = 1
        repair = {
            **repair_source,
            "dispatch_id": hashlib.sha256(
                f"repair\0{repair_source['dispatch_id']}".encode()
            ).hexdigest()[:16],
            "phase": "repair",
            "missed_files": missed_files,
            "new_interfaces": new_interfaces,
        }
        reviewer_call_count += 1
        repair_response, failure = invoke_reviewer(reviewer, repair)
        if failure:
            failed_seats.append(failure)
            dispatch_ledger.append(failure)
        else:
            findings.extend(repair_response.get("findings") or [])
            dispatch_ledger.append(
                {
                    "dispatch_id": repair["dispatch_id"],
                    "seat": repair["seat"],
                    "angle": repair["angle"],
                    "phase": "repair",
                    "status": "COMPLETED",
                    "missed_files": missed_files,
                    "new_interfaces": new_interfaces,
                }
            )

    checks = interface_checks(new_interfaces, repair_response)
    repair_accounted = (
        primary_accounted(repair_source, repair_response) if repair_source else []
    )
    accounted = {
        item_key(item) for item in repair_accounted if is_valid_disposition(item)
    }
    unverified_files = [
        item for item in missed_files if item_key(item) not in accounted
    ]
    coverage = {
        "state": "UNVERIFIED"
        if unverified_files
        else ("COMPLETE" if primary_selected else "N-A"),
        "unverified": unverified_files,
    }
    if primary_selected and plan["mode"] in ("range", "local"):
        accounted_items.extend(repair_accounted)
        coverage["counts"] = coverage_counts(
            state.get("targets") or [], accounted_items, unverified_files
        )
    group_payload = {
        "set_identity": state.get("set_identity"),
        "targets": [
            {
                "target_identity": target["target_identity"],
                "head": target.get("head"),
                "base": target.get("base"),
                "version_state": target.get("version_state") or "current",
            }
            for target in state.get("targets") or []
        ],
        "findings": findings,
    }
    partial = (
        failed_seats
        or any(item["status"] == "unverified" for item in checks)
        or unverified_files
    )
    result = {
        "status": "PARTIAL" if partial else "COMPLETE",
        "mode": plan["mode"],
        "dispatch_ledger": dispatch_ledger,
        "failed_seats": failed_seats,
        "new_interface_checks": checks,
        "repair_rounds": repair_rounds,
        "coverage": coverage,
        "group_payload": group_payload,
        "reviewer_call_count": reviewer_call_count,
    }
    result["ledger_path"] = write_ledger(state, result)
    return result


def load_state(payload):
    if isinstance(payload.get("state"), dict):
        return payload["state"]
    path = payload.get("preparation_path")
    if not path:
        return {}
    try:
        loaded = json.loads(Path(str(path)).expanduser().read_text())
    except (OSError, ValueError, TypeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def error_exit():
    json.dump({"status": "ERROR", "reason_codes": ["INVALID_INPUT_JSON"]}, sys.stdout)
    sys.stdout.write("\n")
    return 1


def state_write_exit(error):
    """The ledger under the state root could not be written (often the agent sandbox)."""
    denied = error.errno in (errno.EACCES, errno.EPERM, errno.EROFS)
    json.dump(
        {
            "status": "BLOCKED",
            "reason_codes": ["STATE_NOT_WRITABLE" if denied else "STATE_WRITE_FAILED"],
            "path": error.filename,
            "detail": error.strerror or str(error),
        },
        sys.stdout,
        ensure_ascii=False,
    )
    sys.stdout.write("\n")
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "reduce"))
    args = parser.parse_args(argv)
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return error_exit()
    if not isinstance(payload, dict):
        return error_exit()
    state = load_state(payload)
    if args.mode == "plan":
        result = plan_dispatch(
            state,
            payload.get("selection") or state.get("selection") or [],
            payload.get("confirmation"),
        )
    else:
        raw_responses = payload.get("responses")
        if raw_responses is not None and not isinstance(raw_responses, list):
            return error_exit()
        responses = list(raw_responses or [])

        def reviewer(_request):
            if not responses:
                return {"status": "error", "reason": "missing-fixed-response"}
            return responses.pop(0)

        try:
            result = run_group_review({**payload, "state": state}, reviewer)
        except OSError as error:
            return state_write_exit(error)
        if responses and result.get("reviewer_call_count"):
            # A mistyped or missing repair_seat would otherwise drop that reply's findings.
            json.dump(
                {
                    "status": "ERROR",
                    "reason_codes": ["UNUSED_RESPONSES"],
                    "unused": len(responses),
                    "detail": "more responses than dispatches; check repair_seat",
                },
                sys.stdout,
            )
            sys.stdout.write("\n")
            return 1
    json.dump(result, sys.stdout, ensure_ascii=False, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
