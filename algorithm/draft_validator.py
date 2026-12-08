"""把草稿按确定性规则收敛成正式偏好，或给出定位到字段的追问。"""

import json
from pathlib import Path

from core.transport_codes import CANONICAL, normalize_transports

ROOT = Path(__file__).resolve().parents[1]
POI = json.loads((ROOT / "data/poi.json").read_text(encoding="utf-8"))
CODES = json.loads((ROOT / "schemas/transport-codes.json").read_text(
    encoding="utf-8"))

KNOWN_TAGS = frozenset(
    {p["category"] for p in POI["pois"] if p.get("category")}
    | {p["environment"] for p in POI["pois"] if p.get("environment")}
    | {"gallery", "bookstore", "museum", "library", "park", "landmark"}
)
TRANSPORT_ALIASES = CODES["aliases"]
TIME_RELATIVE = ("昨天", "今天", "明天", "前天", "后天", "上周", "这周", "下周")
VAGUE_CHOICE = ("都行", "随便", "均可", "都可以", "任意")
SCOPE_WORDS = ("总共", "一共", "全体", "四人", "全组", "我们")
REQUIRED = ("available_windows", "budget_cap", "budget_basis",
            "allowed_transport", "taboo_tags")
OPTIONAL_DEFAULT = {
    "must_visit_tags": list,
    "interest_tags": list,
    "interest_weight": dict,
    "walk_tolerance": int,
    "declared_level": dict,
}


def field_of(draft, name):
    return draft["fields"][name]


def status_of(draft, name):
    return field_of(draft, name)["status"]


def value_of(draft, name):
    return field_of(draft, name)["value"]


def raw_of(draft, name):
    return field_of(draft, name).get("raw_text")


def make_issue(name, code, question, evidence, options=None):
    issue = {
        "field": "/fields/" + name,
        "code": code,
        "question": question,
    }
    if options is not None:
        issue["options"] = options
    issue["evidence"] = evidence
    return issue


def check_windows(draft, room_date):
    status = status_of(draft, "available_windows")
    value = value_of(draft, "available_windows")
    raw = raw_of(draft, "available_windows")
    if status == "conflict" or (
        isinstance(value, list) and value and any(
            w.get("end", "") <= w.get("start", "") for w in value
        )
    ):
        return [make_issue(
            "available_windows", "TIME_REVERSED",
            "结束时间早于开始时间，请确认正确的时段。", raw,
            ["13:30-17:00", "13:30-18:00"])]
    if status in ("missing", "ambiguous") or not value:
        if raw and any(w in raw for w in TIME_RELATIVE):
            return [make_issue(
                "available_windows", "DATE_CONFLICT",
                "房间出行日期是 " + room_date + "，您说的日期是指哪一天？",
                raw, [room_date, room_date])]
        return [make_issue(
            "available_windows", "TIME_INCOMPLETE",
            "请给出完整的开始和结束时间，例如下午一点半到五点半。",
            raw, ["13:30-17:00", "13:30-18:00"])]
    bad_dates = [w for w in value if w["start"][:10] != room_date
                 or w["end"][:10] != room_date]
    if bad_dates:
        return [make_issue(
            "available_windows", "DATE_CONFLICT",
            "房间出行日期是 " + room_date + "，请确认时间窗日期。",
            raw, [room_date])]
    return []


def check_budget(draft):
    status = status_of(draft, "budget_cap")
    value = value_of(draft, "budget_cap")
    raw = raw_of(draft, "budget_cap")
    if status == "missing" and value is None and not raw:
        return [make_issue(
            "budget_cap", "FIELD_MISSING",
            "请填写个人预算上限，以人民币整数分计。", None)]
    if status == "ambiguous" and value is None:
        return [make_issue(
            "budget_cap", "BUDGET_UNIT_UNCLEAR",
            "预算请给一个确定的整数金额，是否以元计？", raw,
            ["80", "90", "100"])]
    basis = value_of(draft, "budget_basis")
    if (status == "ambiguous" or
        not isinstance(basis, dict) or
        basis.get("includes_transport") is not True or
        basis.get("scope") != "per_person"):
        if raw and any(w in raw for w in SCOPE_WORDS):
            question = "这是您个人的上限吗，是否包含来回交通？"
        else:
            question = "请确认预算是个人上限并包含往返交通。"
        return [make_issue(
            "budget_cap", "BUDGET_SCOPE_UNCLEAR", question, raw,
            ["个人上限且含往返交通", "个人上限但不含交通", "四人总预算"])]
    return []


def check_transport(draft):
    status = status_of(draft, "allowed_transport")
    value = value_of(draft, "allowed_transport") or []
    raw = raw_of(draft, "allowed_transport")
    if status == "missing" or not value:
        if raw and any(w in raw for w in VAGUE_CHOICE):
            return [make_issue(
                "allowed_transport", "TRANSPORT_VAGUE",
                "请确认可以接受哪些交通方式。", raw,
                ["地铁", "公交", "打车", "步行", "自行车"])]
        return [make_issue(
            "allowed_transport", "FIELD_MISSING",
            "请选择至少一种可接受的交通方式。", raw)]
    unknown = [v for v in value
               if v not in CANONICAL and v not in TRANSPORT_ALIASES]
    if unknown:
        word = unknown[0]
        return [make_issue(
            "allowed_transport", "TRANSPORT_UNKNOWN",
            word + "不在可选交通中，请从地铁、公交、打车、步行、"
            "自行车中选择。", raw,
            ["地铁", "公交", "打车", "步行", "自行车"])]
    if status == "ambiguous" and any(w in raw for w in VAGUE_CHOICE):
        return [make_issue(
            "allowed_transport", "TRANSPORT_VAGUE",
            "请确认可以接受哪些交通方式。", raw,
            ["地铁", "公交", "打车", "步行", "自行车"])]
    return []


def check_taboo(draft):
    status = status_of(draft, "taboo_tags")
    value = value_of(draft, "taboo_tags")
    raw = raw_of(draft, "taboo_tags")
    must = value_of(draft, "must_visit_tags") or []
    overlap = sorted(set(value or []) & set(must))
    if status == "conflict" or overlap:
        word = overlap[0] if overlap else ""
        return [make_issue(
            "taboo_tags", "TABOO_CONFLICT",
            word + "同时出现在想去和不想去中，请保留其中一项。", raw,
            ["想去 " + word, "不去 " + word])]
    if status == "missing" and value is None:
        return [make_issue(
            "taboo_tags", "TABOO_MISSING",
            "有没有不去的场所类型？没有可以回答无。", raw,
            ["无", "射手馆", "手工坊"])]
    return []


def check_unknown_tags(draft):
    issues = []
    for name in ("must_visit_tags", "interest_tags"):
        status = status_of(draft, name)
        value = value_of(draft, name) or []
        if status not in ("ambiguous", "conflict"):
            continue
        unknown = [v for v in value if v not in KNOWN_TAGS]
        if unknown:
            word = unknown[0]
            issues.append(make_issue(
                name, "TAG_UNKNOWN",
                word + "不在数据字典的标签中，请确认想去的地点类型。",
                raw_of(draft, name), []))
    return issues


def build_dto(draft):
    fields = draft["fields"]
    dto = {
        "available_windows": [
            {"start": w["start"], "end": w["end"]}
            for w in value_of(draft, "available_windows")
        ],
        "budget_cap": value_of(draft, "budget_cap"),
        "budget_basis": {
            "includes_transport": True,
            "scope": "per_person",
            "share_rule": None,
        },
        "allowed_transport": normalize_transports(
            list(value_of(draft, "allowed_transport"))),
        "taboo_tags": list(value_of(draft, "taboo_tags")),
    }
    for name, maker in OPTIONAL_DEFAULT.items():
        field = fields.get(name)
        if field and field["value"] is not None:
            dto[name] = field["value"]
        else:
            dto[name] = maker()
    return dto


def validate_draft(draft, room_date):
    issues = []
    issues.extend(check_windows(draft, room_date))
    issues.extend(check_budget(draft))
    issues.extend(check_transport(draft))
    issues.extend(check_taboo(draft))
    issues.extend(check_unknown_tags(draft))
    ready = not issues
    return {
        "ready": ready,
        "issues": issues,
        "dto": build_dto(draft) if ready else None,
    }


def canonical_dto(dto):
    copy = json.loads(json.dumps(dto, sort_keys=True, ensure_ascii=False))
    copy["allowed_transport"] = sorted(normalize_transports(
        copy["allowed_transport"]))
    for key in ("taboo_tags", "must_visit_tags", "interest_tags"):
        if key in copy:
            copy[key] = sorted(copy[key])
    return json.dumps(copy, sort_keys=True, ensure_ascii=False)


def dto_equal(left, right):
    return canonical_dto(left) == canonical_dto(right)
