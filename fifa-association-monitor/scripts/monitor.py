#!/usr/bin/env python3
"""Fetch and validate FIFA association decisions; queue new/changed records for human review."""
from __future__ import annotations
import csv
import json
import os
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "data" / "fifa_full_snapshot.json"
QUEUE_PATH = ROOT / "data" / "review_queue.json"
CSV_PATH = ROOT / "pending_review.csv"
API_BASE = "https://jurisprudence.fifa.com/api/fkmpsupport/change-of-association-platform"
PAGE_SIZE = 500


def norm(value):
    if isinstance(value, str):
        return " ".join(value.split())
    return value


def identity(record):
    return (norm(record.get("playerConcerned", "")).casefold(),
            norm(record.get("nationalityCode", "")).casefold(),
            norm(record.get("decisionDate", "")))


def material(record):
    return {
        "playerConcerned": norm(record.get("playerConcerned", "")),
        "nationalityName": norm(record.get("nationalityName", "")),
        "nationalityCode": norm(record.get("nationalityCode", "")),
        "formerMa": [norm(x) for x in (record.get("formerMa") or [])],
        "newMa": norm(record.get("newMa", "")),
        "decisionDate": norm(record.get("decisionDate", "")),
    }


def fetch_json(offset=0):
    params = urllib.parse.urlencode({
        "offset": offset,
        "pageSize": PAGE_SIZE,
        "sort": "decisionDate",
        "dir": "desc",
    })
    url = f"{API_BASE}?{params}"
    req = urllib.request.Request(url, headers={
        "User-Agent": "fifa-association-monitor/1.0 (GitHub Actions)",
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            if response.status != 200:
                raise RuntimeError(f"Unexpected HTTP status {response.status} for {url}")
            raw = response.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"FIFA API connection failed: {exc}") from exc
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"FIFA API did not return valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("FIFA API JSON root is not an object")
    for field in ("content", "totalElements", "totalPages"):
        if field not in payload:
            raise RuntimeError(f"FIFA API response missing required field: {field}")
    if not isinstance(payload["content"], list):
        raise RuntimeError("FIFA API content is not a list")
    if not isinstance(payload["totalElements"], int) or payload["totalElements"] < 0:
        raise RuntimeError("FIFA API totalElements is invalid")
    if not isinstance(payload["totalPages"], int) or payload["totalPages"] < 1:
        raise RuntimeError("FIFA API totalPages is invalid")
    return payload


def atomic_json_write(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
        temp = Path(f.name)
    temp.replace(path)


def main():
    if not BASELINE_PATH.exists():
        raise RuntimeError("Original baseline file is missing; refusing to create a replacement")
    with BASELINE_PATH.open(encoding="utf-8") as f:
        baseline = json.load(f)
    if not isinstance(baseline, dict) or not isinstance(baseline.get("content"), list):
        raise RuntimeError("Stored baseline has an unexpected format")
    if len(baseline["content"]) != baseline.get("totalElements"):
        raise RuntimeError("Stored baseline is internally incomplete; refusing to proceed")

    payload = fetch_json(0)
    records = payload["content"]
    expected = payload["totalElements"]
    pages = payload["totalPages"]
    if len(records) != expected:
        raise RuntimeError(f"Incomplete FIFA response: received {len(records)} records but totalElements={expected}; baseline unchanged")
    if pages != 1:
        raise RuntimeError(f"Unexpected pagination metadata: totalPages={pages} with pageSize={PAGE_SIZE}; baseline unchanged")
    if any(not isinstance(r, dict) for r in records):
        raise RuntimeError("FIFA content contains a non-object record; baseline unchanged")
    required = ("playerConcerned", "nationalityName", "nationalityCode", "formerMa", "newMa", "decisionDate")
    for i, rec in enumerate(records):
        missing = [k for k in required if k not in rec]
        if missing:
            raise RuntimeError(f"Record {i} missing required fields {missing}; baseline unchanged")

    old_by_id = {identity(r): material(r) for r in baseline["content"]}
    new_by_id = {identity(r): material(r) for r in records}
    changes = []
    for key, current in new_by_id.items():
        if key not in old_by_id:
            changes.append({"change_type": "new_record", "record": current, "review_status": "needs_manual_review"})
        elif old_by_id[key] != current:
            changes.append({"change_type": "material_update", "record": current, "previous_record": old_by_id[key], "review_status": "needs_manual_review"})

    # A per-run file lets GitHub Actions notify only about genuinely new candidates.
    atomic_json_write(ROOT / "new_candidates.json", {"new_candidates": changes})

    try:
        queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8")) if QUEUE_PATH.exists() else {"pending_review": []}
    except Exception as exc:
        raise RuntimeError(f"Review queue cannot be read; baseline unchanged: {exc}") from exc
    pending = queue.get("pending_review")
    if not isinstance(pending, list):
        raise RuntimeError("Review queue has invalid format; baseline unchanged")
    seen = {(identity(x.get("record", {})), x.get("change_type")) for x in pending if isinstance(x, dict)}
    for item in changes:
        marker = (identity(item["record"]), item["change_type"])
        if marker not in seen:
            pending.append(item)
            seen.add(marker)

    # Write review queue first, then replace baseline only after all validation and comparison succeeds.
    atomic_json_write(QUEUE_PATH, {"pending_review": pending})
    atomic_json_write(BASELINE_PATH, payload)

    with CSV_PATH.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["Player", "New association", "Current club", "Date of change", "Previous association", "Gender verification", "Review status"])
        for item in pending:
            rec = item.get("record", {})
            prev = item.get("previous_record", {})
            former = rec.get("formerMa") or prev.get("formerMa") or []
            writer.writerow([rec.get("playerConcerned", ""), rec.get("newMa", ""), "TO VERIFY", rec.get("decisionDate", ""), "; ".join(former), "TO VERIFY", item.get("review_status", "needs_manual_review")])

    print(f"Validated complete FIFA response: {expected} records; totalPages={pages}.")
    print(f"New/materially changed records added to manual review queue: {len(changes)}.")
    print(f"Total outstanding review items: {len(pending)}.")
    if changes:
        print("REVIEW REQUIRED: these are unclassified candidates, not confirmed male-player changes.")
    else:
        print("No new or materially changed records detected in this successful complete retrieval.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
