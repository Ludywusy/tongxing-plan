"""导出第四周三套候选的独立快照，并核对批次标识与指纹。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from algorithm.planner_service import build_service_result, load_request

INPUT = "fixtures/week4-benchmark-input.json"
OUTPUT = "reproduction/week6/week4-candidate-snapshots.json"
SNAPSHOT_VERSION = "week4-candidates-1.0"
EXPECTED_BATCH = "service-batch-aa68a680"
EXPECTED_SERVICE = "48a1b08c"
EXPECTED_BASELINE = "93a4b109"
EXPECTED_IDS = [
    "w2-93d032f1",
    "w2-8a15b113",
    "w2-6f5ed2b9",
]


def snapshot_payload(result: dict[str, Any]) -> dict[str, Any]:
    batch = result["candidate_batch"]
    return {
        "snapshot_version": SNAPSHOT_VERSION,
        "source_input": INPUT,
        "generated_by": "reproduction/week6/export_week4_candidates.py",
        "candidate_batch_id": batch["candidate_batch_id"],
        "preference_revision": batch["preference_revision"],
        "input_hash": batch["input_hash"],
        "dataset_version": batch["dataset_version"],
        "planner_version": result["planner_version"],
        "service_version": result["service_version"],
        "service_fingerprint": result["service_fingerprint"],
        "baseline_fingerprint": result["baseline_fingerprint"],
        "feasible_count": batch["feasible_count"],
        "shortage": list(batch["shortage"]),
        "candidate_count": len(result["candidates"]),
        "candidates": result["candidates"],
        "note": "三套候选为固定输入的可复跑结果，费用与营业均为模拟值。",
    }


def check_payload(payload: dict[str, Any]) -> list[str]:
    failures = []
    batch_id = payload["candidate_batch_id"]
    service = payload["service_fingerprint"]
    baseline = payload["baseline_fingerprint"]
    ids = [item["candidate_id"] for item in payload["candidates"]]
    if batch_id != EXPECTED_BATCH:
        failures.append("批次标识不符: " + batch_id)
    if service != EXPECTED_SERVICE:
        failures.append("服务指纹不符: " + service)
    if baseline != EXPECTED_BASELINE:
        failures.append("基线指纹不符: " + baseline)
    if ids != EXPECTED_IDS:
        failures.append("候选顺序不符: " + "/".join(ids))
    if payload["candidate_count"] != len(EXPECTED_IDS):
        failures.append("候选数量不符")
    return failures


def main() -> int:
    request = load_request(ROOT / INPUT)
    result = build_service_result(request, data_root=ROOT)
    payload = snapshot_payload(result)
    failures = check_payload(payload)
    if failures:
        for item in failures:
            print("校验失败:", item)
        return 1
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    (ROOT / OUTPUT).write_text(text + "\n", encoding="utf-8", newline="\n")
    print("快照:", OUTPUT)
    print("批次:", payload["candidate_batch_id"])
    print("服务:", payload["service_fingerprint"])
    print("基线:", payload["baseline_fingerprint"])
    print("候选:", "/".join(item["candidate_id"] for item in payload["candidates"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
