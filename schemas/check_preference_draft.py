"""校验草稿 schema 与三类样例；纯本地运行，不写文件。"""

import copy
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent
SCHEMA_PATH = ROOT / "preference-draft.schema.json"
CASES_PATH = ROOT / "preference-draft-cases.json"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def check_schema(validator: Draft202012Validator, cases: dict) -> list[str]:
    failures: list[str] = []
    for case in cases["cases"]:
        errors = sorted(
            validator.iter_errors(case["draft"]),
            key=lambda item: list(item.path),
        )
        state = "PASS" if not errors else "FAIL"
        print(
            f"[{state}] {case['case_id']} "
            f"{case['focus']} 问题数={len(case['draft']['issues'])}"
        )
        for error in errors:
            failures.append(f"{case['case_id']}: {list(error.path)} {error.message}")
    return failures


def check_rejections(validator: Draft202012Validator, cases: dict) -> list[str]:
    base = cases["cases"][0]["draft"]

    def missing_value() -> dict:
        draft = copy.deepcopy(base)
        del draft["fields"]["budget_cap"]["value"]
        return draft

    def no_offset() -> dict:
        draft = copy.deepcopy(base)
        draft["fields"]["available_windows"]["value"][0]["start"] = (
            "2026-12-05T13:30:00"
        )
        return draft

    def negative_budget() -> dict:
        draft = copy.deepcopy(base)
        draft["fields"]["budget_cap"]["value"] = -1
        return draft

    def float_budget() -> dict:
        draft = copy.deepcopy(base)
        draft["fields"]["budget_cap"]["value"] = 80.5
        return draft

    def extra_field() -> dict:
        draft = copy.deepcopy(base)
        draft["extra"] = 1
        return draft

    def issue_without_field() -> dict:
        draft = copy.deepcopy(base)
        draft["issues"] = [{"code": "FIELD_MISSING", "question": "?"}]
        return draft

    def bad_code() -> dict:
        draft = copy.deepcopy(base)
        draft["issues"] = [
            {"field": "/x", "code": "BAD_CODE", "question": "?"}
        ]
        return draft

    def wrong_version() -> dict:
        draft = copy.deepcopy(base)
        draft["schema_version"] = "2.0"
        return draft

    builders = [
        ("缺 value", missing_value),
        ("时间无偏移", no_offset),
        ("预算负数", negative_budget),
        ("预算浮点", float_budget),
        ("顶层多字段", extra_field),
        ("issue 缺 field", issue_without_field),
        ("未知原因码", bad_code),
        ("版本错误", wrong_version),
    ]
    failures: list[str] = []
    for name, build in builders:
        errors = list(validator.iter_errors(build()))
        state = "挡住" if errors else "漏过"
        print(f"[{state}] 非法样例：{name}")
        if not errors:
            failures.append(f"非法样例未被挡住：{name}")
    return failures


def main() -> int:
    schema = load_json(SCHEMA_PATH)
    cases = load_json(CASES_PATH)
    Draft202012Validator.check_schema(schema)
    print("schema 自身合法")
    validator = Draft202012Validator(schema)
    failures = check_schema(validator, cases)
    failures.extend(check_rejections(validator, cases))
    if failures:
        print(f"失败 {len(failures)} 项")
        for text in failures:
            print(f"  {text}")
        return 1
    print(f"全部通过：{len(cases['cases'])} 个样例、8 个非法输入")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
