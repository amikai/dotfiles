#!/usr/bin/env python3
# Adapted from GGGODLIN/gggodlin-cc-harness scripts/pr-review-group-report.py (MIT).
"""Reconcile, render and clean up a /pr-review review set (schema 3 group report).

Subcommands read one JSON object on stdin: reconcile (JSON), render (Markdown draft), cleanup (JSON).
"""

import argparse
import errno
import hashlib
import json
import os
import re
import sys
from pathlib import Path

SCHEMA_LINE = "**Report projection schema**: 3"
SET_IDENTITY_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")
LOCATIONS_TITLE = "跨目標位置"
LOCATION_HEADERS = (
    "group_id",
    "finding_uid",
    "target_identity",
    "file",
    "line",
    "source",
)
ZERO_FINDING_MARKER = (
    "本輪零 finding：跨目標位置表沒有資料列，這是正常結果，不是表格損壞。"
)
PRIOR_REVIEW_TITLE = "上一輪 findings 對帳"
INLINE_TITLE = "Inline Comments per Finding"
SUMMARY_NOTICE = (
    "auto-fix 只是處置建議；沒有使用者另行下令，不修改 code、commit、push 或 PR。"
)
LINE_SENTINEL = "需人工確認（anchor 未在綁定來源中比中或證據 binding 失效）"
# Native orchestrator seats (including spec-compliance) vs external CLI seats.
CC_SOURCES = ("cc", "spec-compliance")
NON_CC_SOURCES = ("claude", "codex", "gemini")
ACTIONS = ("auto-fix", "ask-user", "no-op")
ACTIONABLE_ACTIONS = ("auto-fix", "ask-user")
VERIFICATION_VERDICTS = (
    "CONFIRMED",
    "REFUTED",
    "PARTIAL",
    "OUT_OF_SCOPE",
    "INCONCLUSIVE",
)
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
PRIORITY_RANK = {"Must Fix": 0, "Should Fix": 1, "Nice to Have": 2, "參考用": 3}
STATUSES = ("FIXED", "STILL_OPEN", "STALE")
VERSION_STATES = ("current", "drifted", "unavailable")
VERSION_ENTRY = re.compile(
    r"(\S+)=head:([0-9a-f]{40}|none)\|base:([0-9a-f]{40}|none)\|state:(current|drifted|unavailable)"
)
SAFE_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
MATERIALS_DIRNAME = "materials"
RANGE_MODE = "merged-range"
RANGE_SCOPE_RULE = "landed-files-in-range-v1"
FULL_SHA = re.compile(r"[0-9a-f]{40}")
ATTRIBUTION_TITLE = "歸因三欄"
ATTRIBUTION_HEADERS = (
    "finding_uid",
    "target_identity",
    "目前問題位置",
    "相關程式來源",
    "缺陷引入歸因",
)
MISSING_REASON = "缺失型 finding：不指派引入者，附近程式作者不是責任人"


class ReportInputError(ValueError):
    """The reconcile/render payload does not describe a valid review set."""


def normalize_root_cause(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def single_pr_finding_uid(file_path, anchor, root_cause):
    payload = "\0".join((str(file_path), str(anchor), normalize_root_cause(root_cause)))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def normalized_choice(allowed, *values):
    for value in values:
        normalized = str(value or "").strip().upper()
        if normalized in allowed:
            return normalized
    return ""


def first_text(*values):
    for value in values:
        text = str(value or "").strip()
        if text:
            return text
    return ""


def verification_fields(finding):
    return {
        "verification_verdict": normalized_choice(
            VERIFICATION_VERDICTS,
            finding.get("verification_verdict"),
            finding.get("cc_verdict"),
            finding.get("codex_verdict"),
        ),
        "verification_evidence": first_text(
            finding.get("verification_evidence"),
            finding.get("cc_evidence"),
            finding.get("codex_evidence"),
        ),
        "original_severity": normalized_choice(
            SEVERITIES,
            finding.get("original_severity"),
            finding.get("severity"),
        ),
        "corrected_severity": normalized_choice(
            SEVERITIES, finding.get("corrected_severity")
        ),
        "severity_reason": first_text(finding.get("severity_reason")),
    }


def finding_uid(file_path, anchor, root_cause, target_identity=None):
    if not target_identity:
        return single_pr_finding_uid(file_path, anchor, root_cause)
    payload = "\0".join(
        (
            str(target_identity),
            str(file_path),
            str(anchor),
            normalize_root_cause(root_cause),
        )
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def location_key(location):
    return (
        str(location.get("target_identity") or ""),
        str(location.get("file") or ""),
        location.get("line"),
    )


def normalize_location(finding):
    return {
        "target_identity": finding["target_identity"],
        "file": finding["file"],
        "line": finding.get("line"),
        "anchor": str(finding.get("anchor") or ""),
        "source": str(finding.get("source") or ""),
        "finding_uid": finding_uid(
            finding["file"],
            finding.get("anchor") or "",
            finding["root_cause"],
            finding["target_identity"],
        ),
    }


def group_disposition(sources, strict_liability):
    if strict_liability:
        return "stand"
    has_cc = any(source in CC_SOURCES for source in sources)
    has_non_cc = any(source in NON_CC_SOURCES for source in sources)
    if has_cc and has_non_cc:
        return "baseline_check"
    return "independent_recheck"


def group_id_for(root_cause, locations, chain_id=None, anchor=""):
    keys = sorted(
        "\0".join(str(part) for part in location_key(location))
        for location in locations
    )
    discriminator = f"chain:{chain_id}" if chain_id else f"solo:{anchor}"
    payload = "\0".join((normalize_root_cause(root_cause), discriminator, *keys))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def normalize_targets(targets):
    result = []
    seen = set()
    for target in targets or []:
        identity = str(target.get("target_identity") or "")
        if not identity or identity in seen:
            continue
        seen.add(identity)
        state = str(target.get("version_state") or "current")
        if state not in VERSION_STATES:
            state = "unavailable"
        result.append(
            {
                "target_identity": identity,
                "head": target.get("head"),
                "base": target.get("base"),
                "version_state": state,
            }
        )
    return sorted(result, key=lambda target: target["target_identity"])


def version_entry(target):
    key = target.get("case_token") or target["target_identity"]
    head = (
        target["head"]
        if re.fullmatch(r"[0-9a-f]{40}", str(target["head"] or ""))
        else "none"
    )
    base = (
        target["base"]
        if re.fullmatch(r"[0-9a-f]{40}", str(target["base"] or ""))
        else "none"
    )
    return f"{key}=head:{head}|base:{base}|state:{target['version_state']}"


def valid_line_number(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def refusal(reason_code, finding):
    return {
        "reason_code": reason_code,
        "target_identity": finding.get("target_identity"),
        "file": finding.get("file"),
    }


def route_findings(findings, declared_targets, attribute=None):
    declared = set(declared_targets)
    admitted = []
    refused = []
    for finding in findings or []:
        if not isinstance(finding, dict):
            refused.append(
                {
                    "reason_code": "FINDING_INCOMPLETE",
                    "target_identity": None,
                    "file": None,
                }
            )
            continue
        target_id = str(finding.get("target_identity") or "").strip()
        file_path = str(finding.get("file") or "").strip()
        cause = normalize_root_cause(finding.get("root_cause"))
        if not target_id or not file_path or not cause:
            refused.append(refusal("FINDING_INCOMPLETE", finding))
            continue
        if target_id not in declared:
            refused.append(refusal("UNDECLARED_TARGET", finding))
            continue
        admitted.append(finding)

    buckets = {}
    order = []
    for finding in admitted:
        chain_id = str(finding.get("failure_chain_id") or "").strip()
        if chain_id:
            key = ("chain", chain_id, normalize_root_cause(finding["root_cause"]))
        else:
            key = (
                "solo",
                str(finding["target_identity"]),
                str(finding["file"]),
                str(finding.get("anchor") or ""),
                normalize_root_cause(finding["root_cause"]),
            )
        bucket = buckets.get(key)
        if bucket is None:
            bucket = {
                "anchor": str(finding.get("anchor") or "") if not chain_id else "",
                "root_cause": key[-1],
                "chain_id": chain_id or None,
                "locations": [],
                "sources": [],
                "perspectives": [],
                "strict_liability": False,
            }
            buckets[key] = bucket
            order.append(key)
        bucket["strict_liability"] = bucket["strict_liability"] or bool(
            finding.get("strict_liability")
        )
        bucket["sources"].append(str(finding.get("source") or ""))
        raw_suggestion = str(finding.get("suggestion") or "")
        suggestion = raw_suggestion if raw_suggestion in PRIORITY_RANK else "參考用"
        raw_action = str(finding.get("action") or "")
        action = raw_action if raw_action in ACTIONS else "ask-user"
        location = normalize_location(finding)
        existing = next(
            (
                item
                for item in bucket["locations"]
                if location_key(item) == location_key(location)
                or item["finding_uid"] == location["finding_uid"]
            ),
            None,
        )
        if existing is None:
            if attribute:
                location["attribution"] = attribute(finding)
            bucket["locations"].append(location)
            existing = location
        elif not valid_line_number(existing.get("line")) and valid_line_number(
            location.get("line")
        ):
            existing["line"] = location["line"]
        raw_comment = str(finding.get("comment") or "")
        comment = (
            raw_comment
            if raw_comment.strip()
            else normalize_root_cause(finding["root_cause"])
        )
        raw_title = normalize_root_cause(finding.get("title") or finding["root_cause"])
        # One repo can hold several locations, so the UID is bound here; looking it up by
        # target_identity while rendering would let a later location overwrite an earlier one.
        bucket["perspectives"].append(
            {
                "source": str(finding.get("source") or ""),
                "target_identity": str(finding["target_identity"]),
                "finding_uid": existing["finding_uid"],
                "suggestion": suggestion,
                "action": action,
                "action_reason": str(finding.get("action_reason") or "需人工判斷"),
                "title": raw_title,
                "comment": comment,
                **verification_fields(finding),
            }
        )

    groups = []
    for key in order:
        bucket = buckets[key]
        locations = sorted(bucket["locations"], key=location_key)
        sources = sorted({source for source in bucket["sources"] if source})
        perspectives = bucket["perspectives"]
        top = min(
            perspectives,
            key=lambda item: (PRIORITY_RANK.get(item["suggestion"], 3), item["source"]),
        )
        groups.append(
            {
                "group_id": group_id_for(
                    bucket["root_cause"],
                    locations,
                    bucket["chain_id"],
                    bucket["anchor"],
                ),
                "root_cause": bucket["root_cause"],
                "anchor": bucket["anchor"],
                "title": top["title"],
                "sources": sources,
                "routed_to": group_disposition(sources, bucket["strict_liability"]),
                "suggestion": min(
                    (item["suggestion"] for item in perspectives),
                    key=lambda value: PRIORITY_RANK.get(value, 3),
                ),
                "action": top["action"],
                "action_reason": top["action_reason"],
                "comment": top["comment"],
                "perspectives": perspectives,
                "chain_id": bucket["chain_id"],
                "locations": locations,
            }
        )
    groups.sort(
        key=lambda group: (PRIORITY_RANK[group["suggestion"]], group["group_id"])
    )
    return {"groups": groups, "refused": refused}


def prior_rows_are_loadable(prior):
    for row in prior.get("findings") or []:
        if str(row.get("action") or "") not in ACTIONABLE_ACTIONS:
            continue
        if (
            not row.get("finding_uid")
            or not row.get("file")
            or not row.get("root_cause")
        ):
            return False
        if not re.fullmatch(r"[0-9a-f]{20}", str(row["finding_uid"])):
            return False
    return True


def empty_history(continuity, reason=None):
    return {
        "continuity": continuity,
        "scope": None,
        "reason": reason,
        "rows": [],
        "tally": dict.fromkeys(STATUSES, 0),
        "prior_inputs": [],
        "expanded_targets": [],
    }


def reconcile_prior(
    prior, targets, fresh_findings, recheck_responses, current_set_identity
):
    prior = prior if isinstance(prior, dict) else {}
    recheck_responses = recheck_responses if isinstance(recheck_responses, dict) else {}
    rows = [
        row
        for row in prior.get("findings") or []
        if isinstance(row, dict) and str(row.get("action") or "") in ACTIONABLE_ACTIONS
    ]
    if not rows:
        return empty_history("n-a")
    if not prior_rows_are_loadable(prior):
        return empty_history(
            "skipped", "prior audit rows lack stable uid / action / problem / file"
        )

    prior_set = prior.get("set_identity")
    if not prior_set:
        scope = "legacy"
    else:
        scope = "set" if prior_set == current_set_identity else "stale-set"
    current = {target["target_identity"] for target in targets}
    fresh = {
        finding_uid(
            finding.get("file"),
            finding.get("anchor") or "",
            finding.get("root_cause") or "",
            finding.get("target_identity"),
        )
        for finding in fresh_findings or []
        if isinstance(finding, dict)
    }

    disposition = []
    for row in rows:
        target_identity = str(row.get("target_identity") or "")
        legacy_uid = str(row["finding_uid"])
        group_uid = None
        if target_identity in current:
            group_uid = finding_uid(
                row.get("file"),
                row.get("anchor") or "",
                row.get("root_cause") or "",
                target_identity,
            )
        display_uid = group_uid or legacy_uid
        response = recheck_responses.get(display_uid)
        if response is None and group_uid is not None:
            response = recheck_responses.get(legacy_uid)
        verdict = (
            str(response.get("status") or "") if isinstance(response, dict) else ""
        )
        evidence = (
            str(response.get("evidence") or "").strip()
            if isinstance(response, dict)
            else ""
        )
        if scope == "stale-set":
            status, evidence = (
                "STALE",
                "set identity changed; prior finding not carried forward",
            )
        elif group_uid is None:
            status, evidence = (
                "STALE",
                "target of prior finding absent this round (missing target / material)",
            )
        elif verdict in STATUSES:
            status = verdict
        else:
            status, evidence = "STALE", "no independent recheck evidence"
        if status == "FIXED" and not evidence:
            status, evidence = "STALE", "recheck claimed fixed without current evidence"
        disposition.append(
            {
                "finding_uid": display_uid,
                "legacy_uid": legacy_uid,
                "target_identity": target_identity,
                "problem": normalize_root_cause(row.get("root_cause")),
                "status": status,
                "evidence": evidence,
                "rediscovered": bool(group_uid and group_uid in fresh),
            }
        )

    tally = {
        status: sum(row["status"] == status for row in disposition)
        for status in STATUSES
    }
    return {
        "continuity": "checked",
        "scope": scope,
        "reason": None,
        "rows": disposition,
        "tally": tally,
        "prior_inputs": [],
        "expanded_targets": [],
    }


def canonical_set_identity(targets):
    joined = "\n".join(sorted(target["target_identity"] for target in targets))
    return f"sha256:{hashlib.sha256(joined.encode('utf-8')).hexdigest()}"


def is_range_payload(payload):
    entries = list(payload.get("targets") or []) + list(
        payload.get("no_net_diff") or []
    )
    return bool(payload.get("no_net_diff")) or any(
        entry.get("kind") == "range" for entry in entries
    )


def range_case_token(identity, prs):
    joined = ",".join(str(pr) for pr in prs)
    return f"{identity}+prs:{joined}+scope:{RANGE_SCOPE_RULE}"


def normalize_range_target(entry, net_diff):
    if not isinstance(entry, dict):
        raise ReportInputError("range target entry must be an object")
    identity = str(entry.get("target_identity") or "")
    start = entry.get("start") if isinstance(entry.get("start"), dict) else {}
    end = entry.get("end") if isinstance(entry.get("end"), dict) else {}
    prs = []
    for pr in entry.get("related_prs") or []:
        if not isinstance(pr, dict) or pr.get("pr") is None:
            continue
        pr_val = pr["pr"]
        if isinstance(pr_val, bool):
            raise ReportInputError("range target PR number must not be boolean")
        prs.append(int(pr_val))
    prs = sorted(set(prs))
    if not identity or not prs:
        raise ReportInputError("range target requires target identity and source PRs")
    if not FULL_SHA.fullmatch(str(start.get("sha") or "")) or not FULL_SHA.fullmatch(
        str(end.get("sha") or "")
    ):
        raise ReportInputError("range target requires full R/T SHAs")
    state = str(entry.get("version_state") or "current")
    entry_files = sorted(
        entry.get("entry_files") or [], key=lambda item: str(item.get("path") or "")
    )
    return {
        "target_identity": identity,
        "case_token": range_case_token(identity, prs),
        "head": end["sha"],
        "base": start["sha"],
        "version_state": state if state in VERSION_STATES else "unavailable",
        "target_branch": str(entry.get("target_branch") or ""),
        "start": {
            "sha": start["sha"],
            "source": str(start.get("source") or ""),
            "detail": str(start.get("detail") or ""),
        },
        "end": {
            "sha": end["sha"],
            "ref": str(end.get("ref") or ""),
            "source": str(end.get("source") or "target-branch"),
            "pr": str(end.get("pr") or ""),
        },
        "source_prs": prs,
        "net_diff": net_diff,
        "entry_file_count": len(entry_files),
    }


def normalize_range_targets(payload):
    entries = [(entry, True) for entry in payload.get("targets") or []]
    entries += [(entry, False) for entry in payload.get("no_net_diff") or []]
    if any(net_diff and entry.get("kind") != "range" for entry, net_diff in entries):
        raise ReportInputError("range report cannot mix PR targets")
    result = {}
    for entry, net_diff in entries:
        target = normalize_range_target(entry, net_diff)
        result.setdefault(target["target_identity"], target)
    return sorted(result.values(), key=lambda target: target["target_identity"])


def range_attribution(finding, target):
    missing = bool(finding.get("missing"))
    current = {
        "file": str(finding["file"]),
        "line": finding.get("line"),
        "commit": target["head"],
    }
    evidence = finding.get("r_evidence")
    if isinstance(evidence, dict) and evidence.get("file"):
        current["r_evidence"] = {
            "file": str(evidence["file"]),
            "line": evidence.get("line"),
            "commit": target["base"],
        }
    sources = []
    for entry in finding.get("code_source") or []:
        prs = []
        for pr in entry.get("prs") or []:
            item = {"pr": pr.get("pr")}
            if pr.get("author"):
                item["author"] = str(pr["author"])
            if pr.get("base_ref"):
                item["target_branch_match"] = (
                    str(pr["base_ref"]) == target["target_branch"]
                )
            prs.append(item)
        sources.append({"commit": str(entry.get("commit") or ""), "prs": prs})
    claim = (
        finding.get("introduction")
        if isinstance(finding.get("introduction"), dict)
        else {}
    )
    confirmed = (
        not missing
        and str(claim.get("status") or "") == "confirmed"
        and FULL_SHA.fullmatch(str(claim.get("commit") or ""))
        and claim.get("pr") is not None
    )
    if confirmed:
        introduction = {
            "status": "confirmed",
            "commit": claim["commit"],
            "pr": claim["pr"],
            "evidence": str(claim.get("evidence") or ""),
        }
        if claim.get("author"):
            introduction["author"] = str(claim["author"])
    else:
        reason = (
            MISSING_REASON
            if missing
            else first_text(claim.get("reason"), "未提供可核對的引入 commit 與 PR")
        )
        introduction = {"status": "unconfirmed", "reason": reason}
    return {
        "missing": missing,
        "current_location": current,
        "code_source": sources,
        "introduction": introduction,
    }


def build_range_set(payload):
    targets = normalize_range_targets(payload)
    if not targets:
        raise ReportInputError("range report requires at least one range target")
    joined = "\n".join(sorted(target["case_token"] for target in targets))
    set_identity = f"sha256:{hashlib.sha256(joined.encode('utf-8')).hexdigest()}"
    by_identity = {target["target_identity"]: target for target in targets}
    routed = route_findings(
        payload.get("findings") or [],
        list(by_identity),
        lambda finding: range_attribution(
            finding, by_identity[str(finding["target_identity"])]
        ),
    )
    return finish_set(
        payload,
        set_identity,
        targets,
        routed,
        {
            "mode": RANGE_MODE,
            "scope_rule": RANGE_SCOPE_RULE,
            "report_stem": f"set-{set_identity[7:19]}-review",
        },
    )


def finish_set(payload, set_identity, targets, routed, extra=None):
    history = reconcile_prior(
        payload.get("prior_report"),
        targets,
        payload.get("findings") or [],
        payload.get("recheck_responses") or {},
        set_identity,
    )
    incomplete = sorted(
        target["target_identity"]
        for target in targets
        if target["version_state"] == "unavailable"
    )
    return {
        "set_identity": set_identity,
        "stable_id": set_identity[7:19],
        **(extra or {}),
        "targets": targets,
        "groups": routed["groups"],
        "refused": routed["refused"],
        "history": history,
        "completeness": "INCOMPLETE" if incomplete else "COMPLETE",
        "incomplete_targets": incomplete,
        "grants": {
            "modify_code": False,
            "comment_on_prs": False,
            "multi_target_fanout": False,
        },
    }


def build_set(payload):
    if is_range_payload(payload):
        return build_range_set(payload)
    set_identity = str(payload.get("set_identity") or "")
    if not SET_IDENTITY_PATTERN.fullmatch(set_identity):
        raise ReportInputError("set identity must be sha256:<64-hex>")
    targets = normalize_targets(payload.get("targets") or [])
    if not targets:
        raise ReportInputError("group report requires at least one bound target")
    derived = canonical_set_identity(targets)
    if set_identity != derived:
        raise ReportInputError(
            "set identity does not match canonical target identities"
        )
    routed = route_findings(
        payload.get("findings") or [], [target["target_identity"] for target in targets]
    )
    return finish_set(payload, set_identity, targets, routed)


def cell(value):
    text = str(value if value is not None else "")
    text = re.sub(r"\r\n|\r|\n", " ", text)
    return text.replace("|", "\\|")


def comment_fence(text):
    runs = re.findall(r"`+", str(text or ""))
    longest = max((len(run) for run in runs), default=0)
    return "`" * max(3, longest + 1)


def continuity_header(history):
    if history["continuity"] == "n-a":
        return "**Prior review continuity**: N-A (no prior audit)"
    if history["continuity"] == "skipped":
        return f"**Prior review continuity**: SKIPPED ({history['reason']})"
    tally = history["tally"]
    return (
        f"**Prior review continuity**: CHECKED (fixed {tally['FIXED']} / "
        f"still-open {tally['STILL_OPEN']} / stale {tally['STALE']})"
    )


def continuity_section(history):
    if history["continuity"] == "n-a":
        return "N-A — no prior audit"
    if history["continuity"] == "skipped":
        return f"SKIPPED — {history['reason']}"
    if sum(history["tally"].values()) == 0:
        return "CHECKED — 0 actionable findings"
    lines = ["| 前輪 finding_uid | 問題 | 狀態 | 本輪證據 |", "|---|---|---|---|"]
    lines.extend(
        "| {} | {} | {} | {} |".format(
            cell(row["finding_uid"]),
            cell(row["problem"]),
            cell(row["status"]),
            cell(row["evidence"]),
        )
        for row in sorted(
            history["rows"], key=lambda item: (item["status"], item["finding_uid"])
        )
    )
    return "\n".join(lines)


def line_value(location):
    line = location.get("line")
    if isinstance(line, int) and not isinstance(line, bool) and line >= 1:
        return str(line)
    return LINE_SENTINEL


def end_ref_text(end):
    # An open PR head as T means the review holds only while that head stays put.
    if end.get("source") == "open-pr-head":
        return f"{end['ref']}（未合併 PR #{end['pr']} 的 head）"
    return end["ref"]


def range_header(targets):
    return [
        "**Range R/T**: "
        + "; ".join(
            f"{target['target_identity']}=R:{target['base']}|T:{target['head']}"
            f"|T-ref:{end_ref_text(target['end'])}"
            for target in targets
        ),
        "**Range R source**: "
        + "; ".join(
            f"{target['target_identity']}={target['start']['source']}"
            f"（{target['start']['detail']}）"
            for target in targets
        ),
        f"**Range scope**: rule={RANGE_SCOPE_RULE}; "
        + "; ".join(
            "{}=prs:{}|entry-files:{}|net-diff:{}".format(
                target["target_identity"],
                ",".join(f"#{pr}" for pr in target["source_prs"]),
                target["entry_file_count"],
                "yes" if target["net_diff"] else "no",
            )
            for target in targets
        ),
    ]


def location_text(file_path, line):
    return f"{file_path}:{line_value({'line': line})}"


def attribution_cells(attribution):
    current = attribution["current_location"]
    place = location_text(current["file"], current["line"])
    evidence = current.get("r_evidence")
    if evidence:
        place = (
            f"{place}（T 受影響位置）；R 舊證據 "
            f"{location_text(evidence['file'], evidence['line'])} @ {evidence['commit']}"
        )
    sources = []
    for entry in attribution["code_source"]:
        prs = []
        for pr in entry["prs"]:
            text = f"#{pr['pr']}" + (f" @{pr['author']}" if pr.get("author") else "")
            if pr.get("target_branch_match") is False:
                text += "（目的分支不符）"
            prs.append(text)
        sources.append(
            f"{entry['commit'][:12]} → " + ", ".join(prs)
            if prs
            else entry["commit"][:12]
        )
    source_text = "; ".join(sources) or "未提供"
    if attribution["missing"] and sources:
        source_text = f"附近程式，僅供定位：{source_text}"
    introduction = attribution["introduction"]
    if introduction["status"] == "confirmed":
        intro_text = f"已確認：{introduction['commit'][:12]} #{introduction['pr']}"
        if introduction.get("evidence"):
            intro_text += f"（{introduction['evidence']}）"
    else:
        intro_text = f"未確認：{introduction['reason']}"
    return place, source_text, intro_text


def attribution_section(groups):
    lines = [
        f"## {ATTRIBUTION_TITLE}",
        "",
        "| " + " | ".join(ATTRIBUTION_HEADERS) + " |",
        "|" + "---|" * len(ATTRIBUTION_HEADERS),
    ]
    lines.extend(
        "| {} | {} | {} | {} | {} |".format(
            cell(location["finding_uid"]),
            cell(location["target_identity"]),
            *(cell(value) for value in attribution_cells(location["attribution"])),
        )
        for group in groups
        for location in group["locations"]
    )
    return lines


def render_draft(payload):
    data = build_set(payload)
    ranged = data.get("mode") == RANGE_MODE
    lines = [
        f"# Review set {data['stable_id']} Code Review 比較報告",
        "",
        SCHEMA_LINE,
        *([f"**Review mode**: {RANGE_MODE}"] if ranged else []),
        f"**Review set identity**: {data['set_identity']}",
        "**Review set targets**: "
        + " · ".join(
            target.get("case_token") or target["target_identity"]
            for target in data["targets"]
        ),
        "**Target versions**: "
        + "; ".join(version_entry(target) for target in data["targets"]),
        *(range_header(data["targets"]) if ranged else []),
        continuity_header(data["history"]),
    ]
    lines.extend(str(extra) for extra in payload.get("state_lines") or [])

    lines.extend(
        [
            "",
            f"## {LOCATIONS_TITLE}",
            "",
            "| " + " | ".join(LOCATION_HEADERS) + " |",
            "|" + "---|" * len(LOCATION_HEADERS),
        ]
    )
    if not any(group["locations"] for group in data["groups"]):
        lines.append(ZERO_FINDING_MARKER)
    lines.extend(
        "| {} | {} | {} | {} | {} | {} |".format(
            cell(group["group_id"]),
            cell(location["finding_uid"]),
            cell(location["target_identity"]),
            cell(location["file"]),
            cell(line_value(location)),
            cell(location["source"]),
        )
        for group in data["groups"]
        for location in group["locations"]
    )

    lines.extend(
        ["", f"## {PRIOR_REVIEW_TITLE}", "", continuity_section(data["history"])]
    )

    lines.extend(
        [
            "",
            "## 來源與分歧",
            "",
            (
                "| finding_uid | target_identity | source | 驗證裁決 | 驗證證據 | 原始 severity "
                "| 校正 severity | severity 理由 | 最終建議 | Action | Action 理由 | 修法 |"
            ),
            "|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
    )
    lines.extend(
        "| {} | {} | {} | {} | {} | {} | {} | {} | {} | `{}` | {} | {} |".format(
            cell(perspective["finding_uid"]),
            cell(perspective["target_identity"]),
            cell(perspective["source"]),
            cell(perspective["verification_verdict"]),
            cell(perspective["verification_evidence"]),
            cell(perspective["original_severity"]),
            cell(perspective["corrected_severity"]),
            cell(perspective["severity_reason"]),
            cell(perspective["suggestion"]),
            perspective["action"],
            cell(perspective["action_reason"]),
            cell(perspective["comment"]),
        )
        for group in data["groups"]
        for perspective in group["perspectives"]
    )

    if ranged:
        lines.extend(["", *attribution_section(data["groups"])])

    lines.extend(
        [
            "",
            "## 發現總覽",
            "",
            "| # | 問題 | 最終建議 | Action | Action 理由 |",
            "|---|---|---|---|---|",
        ]
    )
    lines.extend(
        "| F-{:02d} | {} | {} | `{}` | {} |".format(
            index,
            cell(group["root_cause"]),
            cell(group["suggestion"]),
            group["action"],
            cell(group["action_reason"]),
        )
        for index, group in enumerate(data["groups"], start=1)
    )
    lines.extend(["", SUMMARY_NOTICE, ""])
    lines.extend(
        "F-{:02d} finding_uid: {} action={}{}".format(
            index,
            group["group_id"],
            group["action"],
            " inline=none" if group["action"] == "no-op" else "",
        )
        for index, group in enumerate(data["groups"], start=1)
    )

    lines.extend(["", f"### {INLINE_TITLE}", ""])
    for index, group in enumerate(data["groups"], start=1):
        if group["action"] == "no-op":
            continue
        primary = group["locations"][0]
        comment_text = str(group["comment"])
        fence = comment_fence(comment_text)
        lines.extend(
            [
                f"#### #{index} {group['title']}",
                f"**File**: {primary['file']}",
                f"**Line**: {line_value(primary)}",
                "",
                "**Comment**:",
                fence,
                comment_text,
                fence,
                "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def default_state_root():
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return str(Path(state) / "pr-review" / "runs")


def cleanup_result(keep, code, removed=()):
    return {
        "removed": list(removed),
        "kept": keep,
        "reason_codes": [code] if code else [],
    }


def cleanup(payload):
    state_root = payload.get("state_root") or default_state_root()
    run_id = str(payload.get("run_id") or "")
    keep = sorted({str(value) for value in payload.get("keep") or []})
    if not SAFE_SLUG.match(run_id) or ".." in run_id:
        return cleanup_result(keep, "CLEANUP_NOT_FOUND")
    resolved_state_root = Path(str(state_root)).expanduser().resolve(strict=False)
    materials_root = resolved_state_root / MATERIALS_DIRNAME
    lexical_base = materials_root / run_id
    if lexical_base.is_symlink():
        return cleanup_result(keep, "CLEANUP_ROOT_OUT_OF_SCOPE")
    try:
        materials_base = lexical_base.resolve(strict=False)
    except (OSError, RuntimeError):
        return cleanup_result(keep, "CLEANUP_ROOT_OUT_OF_SCOPE")
    if materials_base.parent != materials_root:
        return cleanup_result(keep, "CLEANUP_ROOT_OUT_OF_SCOPE")
    recorded = payload.get("run_root")
    if recorded:
        try:
            run_root = Path(str(recorded)).expanduser().resolve(strict=False)
        except (OSError, RuntimeError):
            return cleanup_result(keep, "CLEANUP_ROOT_OUT_OF_SCOPE")
        if run_root != materials_base:
            return cleanup_result(keep, "CLEANUP_ROOT_OUT_OF_SCOPE")
    if not materials_base.is_dir():
        return cleanup_result(keep, "CLEANUP_NOT_FOUND")
    removed = []
    for entry in sorted(materials_base.rglob("*"), reverse=True):
        if not entry.is_file() or entry.is_symlink() or entry.name in keep:
            continue
        removed.append(str(entry))
        entry.unlink()
    for entry in sorted(materials_base.rglob("*"), reverse=True):
        if entry.is_dir() and not entry.is_symlink() and not any(entry.iterdir()):
            entry.rmdir()
    if any(materials_base.iterdir()):
        return cleanup_result(keep, "MATERIALS_PARTIALLY_RETAINED", removed)
    materials_base.rmdir()
    return cleanup_result(keep, None, removed)


def error_exit(code):
    json.dump(
        {"status": "ERROR", "reason_codes": [code]}, sys.stdout, ensure_ascii=False
    )
    sys.stdout.write("\n")
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("reconcile", "render", "cleanup"))
    args = parser.parse_args(argv)
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return error_exit("INVALID_INPUT_JSON")
    if not isinstance(payload, dict):
        return error_exit("INVALID_INPUT_JSON")
    try:
        if args.mode == "render":
            sys.stdout.write(render_draft(payload))
            return 0
        result = build_set(payload) if args.mode == "reconcile" else cleanup(payload)
    except ValueError as error:
        return error_exit(str(error))
    except OSError as error:
        # cleanup deletes under the state root; the agent sandbox may refuse that path.
        denied = error.errno in (errno.EACCES, errno.EPERM, errno.EROFS)
        json.dump(
            {
                "status": "BLOCKED",
                "reason_codes": [
                    "STATE_NOT_WRITABLE" if denied else "STATE_WRITE_FAILED"
                ],
                "path": error.filename,
                "detail": error.strerror or str(error),
            },
            sys.stdout,
            ensure_ascii=False,
        )
        sys.stdout.write("\n")
        return 1
    result["status"] = "OK"
    json.dump(result, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
