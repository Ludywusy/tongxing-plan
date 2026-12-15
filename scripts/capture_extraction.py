"""对固定合成样例各请求一次，生成 D 的两份脱敏评分输入。默认只检查环境。"""

import argparse
import asyncio
import hashlib
import json
from datetime import datetime, timezone
from time import monotonic
from uuid import uuid4

from algorithm.draft_validator import KNOWN_TAGS
from backend.extraction import DRAFT, checked_fields
from backend.extraction_provider import PROMPT, PROMPT_VERSION, ExtractionFailure, ExtractionProvider
from core.transport_codes import CANONICAL
from scripts.evaluate_week4_extraction import FIELDS, ROOT, SPLITS, evaluate, load_cases

STAGES = ("model_raw", "service_validated")
PROJECTION_VERSION = "extraction-projection-v1"
FIELD_NAMES = frozenset(DRAFT.schema["properties"]["fields"]["properties"])
# 凭证、余额、访问权限、接口地址或限流问题通常会影响整个批次。
STOP_HTTP = {401, 402, 403, 404, 407, 429}


def rule_version():
    digest = hashlib.sha256()
    for path in ("algorithm/draft_validator.py", "backend/extraction.py", "backend/models.py",
                 "schemas/preference-draft.schema.json", "core/transport_codes.py",
                 "schemas/transport-codes.json", "data/poi.json"):
        digest.update((ROOT / path).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def projected_value(name, field):
    """两阶段共用规范码白名单。别名只在服务校验时转换，不能改写原始阶段。"""
    if field["state"] != "resolved":
        return None
    value = field["value"]
    if name == "budget_basis":
        if value.get("scope") is None or value.get("includes_transport") is None:
            return None
        return {k: value[k] for k in ("scope", "includes_transport")}
    if name in ("allowed_transport", "taboo_tags"):
        known = CANONICAL if name == "allowed_transport" else KNOWN_TAGS
        return [item if item in known else "<unknown>" for item in value]
    if name == "available_windows":
        return [{k: datetime.fromisoformat(row[k]).isoformat() for k in ("start", "end")}
                for row in value]
    return value


def project(result):
    fields = {name: projected_value(name, result["fields"][name]) for name in FIELDS}
    questions = set()
    for issue in result["issues"]:
        key = issue["field"].split("/")[2]
        if issue["code"] == "BUDGET_SCOPE_UNCLEAR":
            key = "budget_basis"
        if key in FIELDS:
            questions.add(key)
    return {"status": "ok", "fields": fields, "follow_ups": sorted(questions)}


def schema_failure(error):
    """只保留受控位置和模式关键字。错误消息、动态属性名与错误值可能包含原文。"""
    path = list(error.absolute_path)
    section = "root"
    if path and path[0] in ("schema_version", "fields", "issues"):
        section = path[0]
        if section == "fields" and len(path) > 1 and path[1] in FIELD_NAMES:
            section = path[1]
    return {"status": "invalid_response", "failure_stage": "draft_schema",
            "section": section, "schema_rule": error.validator}


async def measure(provider, item, context):
    start = monotonic()
    raw = None
    stage = "provider_output"
    try:
        raw = await provider.extract(item["text"], context["room_date"], context["timezone"])
        stage = "draft_schema"
        error = next(DRAFT.iter_errors(raw), None)
        if error is not None:
            before = schema_failure(error)
        else:
            stage = "raw_projection"
            before = project(raw)
    except ExtractionFailure as exc:
        status = {"timeout": "timeout", "invalid_output": "invalid_response"}.get(str(exc), "upstream_error")
        before = {"status": status}
        if status == "invalid_response":
            before["failure_stage"] = stage
        elif status == "upstream_error":
            if exc.http_status is not None:
                before["http_status"] = exc.http_status
            if exc.category is not None:
                before["upstream_category"] = exc.category
    except (ValueError, TypeError, OverflowError, RecursionError):
        before = {"status": "invalid_response", "failure_stage": stage}
    model_ms = round((monotonic() - start) * 1000)
    after = before.copy()
    if before["status"] == "ok":
        try:
            stage = "service_validation"
            checked = checked_fields(raw, item["text"], context["room_date"])
            stage = "service_projection"
            after = project(checked)
        except (ExtractionFailure, ValueError, TypeError, OverflowError, RecursionError):
            after = {"status": "invalid_response", "failure_stage": stage}
    return (dict(before, case_id=item["id"], duration_ms=model_ms),
            dict(after, case_id=item["id"], duration_ms=round((monotonic() - start) * 1000)))


async def capture(provider, catalogue, split, limit=None):
    if provider.mode != "model" or not provider.model or not provider.url:
        raise ValueError("未配置真实模型，未调用上游。请检查模式、模型名和完整请求 URL。")
    fixture, cases, _, _ = catalogue
    items = [case for case in cases.values() if case["split"] == split][:limit]
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]
    target = ROOT / "tmp" / "extraction" / run_id
    target.mkdir(parents=True, exist_ok=False)
    metadata = {
        "run_id": run_id, "dataset_version": fixture["version"], "split": split, "run_kind": "real",
        "model_version": provider.model, "prompt_version": PROMPT_VERSION, "rule_version": rule_version(),
        "projection_version": PROJECTION_VERSION,
        "prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest(),
        "command": f"python -m scripts.capture_extraction --run --split {split}"
                   + (f" --limit {limit}" if limit else ""),
    }
    captures = [dict(metadata, stage=stage, observations=[]) for stage in STAGES]
    for item in items:
        pair = await measure(provider, item, fixture["context"])
        for batch, observation in zip(captures, pair):
            batch["observations"].append(observation)
            # 长任务中断时，每个已请求的样例仍有对应记录。
            path = target / (batch["stage"] + ".json")
            pending = path.with_suffix(".tmp")
            pending.write_text(json.dumps(batch, ensure_ascii=False, indent=2), encoding="utf-8")
            pending.replace(path)
        if pair[0].get("http_status") in STOP_HTTP:
            break
    results = {}
    for batch in captures:
        score = evaluate(catalogue, batch, split)
        results[batch["stage"]] = score["outcomes"]
        (target / (batch["stage"] + "-score.json")).write_text(
            json.dumps(score, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"split": split, "attempted": len(captures[0]["observations"]), "planned": len(items),
            "output": target.relative_to(ROOT).as_posix(), "outcomes": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="向已配置的模型发送合成样例")
    parser.add_argument("--split", choices=SPLITS, default="development")
    parser.add_argument("--limit", type=int, help="仅测所选集合的前 N 项，用于检查连通性")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit 需要正整数")
    provider = ExtractionProvider()
    catalogue = load_cases()
    if args.run:
        try:
            result = asyncio.run(capture(provider, catalogue, args.split, args.limit))
        except ValueError as exc:
            parser.error(str(exc))
    else:
        result = {"model_called": False, "mode_is_model": provider.mode == "model",
                  "has_model": bool(provider.model), "has_url": bool(provider.url),
                  "has_key": bool(provider.api_key), "prompt_version": PROMPT_VERSION,
                  "prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest(),
                  "projection_version": PROJECTION_VERSION,
                  "rule_version": rule_version(), "dataset_version": catalogue[0]["version"]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.run and result["attempted"] < result["planned"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
