"""把草稿按确定性规则收敛成正式偏好，或给出定位到字段的追问。"""

import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from algorithm.conflict_detector import parse_time
from core.transport_codes import ALIASES, CANONICAL, LABELS_ZH, normalize_transports

ROOT = Path(__file__).resolve().parents[1]
POI = json.loads((ROOT / "data/poi.json").read_text(encoding="utf-8"))
ROOM_ZONE = ZoneInfo("Asia/Shanghai")

KNOWN_TAGS = frozenset(
    {p["category"] for p in POI["pois"] if p.get("category")}
    | {p["environment"] for p in POI["pois"] if p.get("environment")}
    | {"gallery", "bookstore", "museum", "library", "park", "landmark"}
)
INTEREST_TAGS = KNOWN_TAGS | {"photo", "exhibition", "craft"}
TIME_RELATIVE = ("昨天", "今天", "明天", "前天", "后天", "上周", "这周", "下周")
VAGUE_CHOICE = ("都行", "随便", "均可", "都可以", "任意")
TRANSPORT_LIST_END = r"[，,]?(?:这([一两二三四五六七八九十0-9]+)种)?(?:都可以|都行|均可)"
TRANSPORT_COUNTS = {"两": "2", "二": "2", "三": "3", "四": "4", "五": "5"}
TRANSPORT_NAMES = {
    **{code: code for code in CANONICAL},
    **{label: code for code, label in LABELS_ZH.items()},
    **ALIASES,
}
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
    return draft["fields"].get(name, {})


def status_of(draft, name):
    field = field_of(draft, name)
    # 早期离线样例使用 status，新草稿和响应统一使用 state。
    return field.get("state", field.get("status", "missing"))


def value_of(draft, name):
    return field_of(draft, name).get("value")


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
    state = status_of(draft, "available_windows")
    windows = value_of(draft, "available_windows") or []
    raw = raw_of(draft, "available_windows")
    issues = []
    for index, window in enumerate(windows):
        times = {}
        for key in ("start", "end"):
            path = f"available_windows/value/{index}/{key}"
            try:
                instant = parse_time(window[key]).astimezone(ROOM_ZONE)
            except (KeyError, ValueError, OverflowError):
                issues.append(make_issue(path, "TIME_INCOMPLETE",
                                         "请核对时间和时区。", raw))
                continue
            times[key] = instant
            if instant.date().isoformat() != room_date:
                issues.append(make_issue(path, "DATE_CONFLICT",
                                         f"请确认时间是否在房间日期 {room_date} 内。", raw))
        if len(times) == 2 and times["end"] <= times["start"]:
            issues.append(make_issue(
                f"available_windows/value/{index}/end", "TIME_REVERSED",
                "结束时间必须晚于开始时间，请确认正确的起止时间。", raw))
    if issues:
        return issues
    if state != "resolved" or not windows:
        if raw and any(word in raw for word in TIME_RELATIVE):
            return [make_issue(
                "available_windows", "DATE_CONFLICT",
                f"房间出行日期是 {room_date}，请确认时间窗日期。", raw, [room_date])]
        return [make_issue(
            "available_windows", "TIME_INCOMPLETE",
            "请给出完整的开始和结束时间，例如下午一点半到五点半。", raw)]
    return []


def check_budget(draft):
    state = status_of(draft, "budget_cap")
    value = value_of(draft, "budget_cap")
    raw = raw_of(draft, "budget_cap")
    basis = value_of(draft, "budget_basis") or {}
    basis_state = status_of(draft, "budget_basis")
    valid_basis = (basis_state == "resolved" and basis.get("includes_transport") is True
                   and basis.get("scope") == "per_person" and basis.get("share_rule") is None)
    if state == basis_state == "missing" and value is None:
        return [
            make_issue("budget_cap", "FIELD_MISSING", "请填写本次出行的预算上限和单位。", raw),
            make_issue("budget_basis", "FIELD_MISSING",
                       "这个上限是每人还是全组的？是否包含往返交通费？", raw_of(draft, "budget_basis")),
        ]
    if not valid_basis and (value is not None or basis_state != "missing"):
        return [make_issue(
            "budget_cap", "BUDGET_SCOPE_UNCLEAR",
            "请确认预算是个人上限并包含往返交通。", raw or raw_of(draft, "budget_basis"))]
    if state == "missing":
        return [make_issue("budget_cap", "FIELD_MISSING",
                           "请填写含往返交通的个人预算上限。", raw)]
    if state != "resolved" or value is None:
        return [make_issue("budget_cap", "BUDGET_UNIT_UNCLEAR",
                           "请确认具体的预算金额和单位。", raw)]
    return []


def explicit_transport_list(raw, value):
    """只放行有明确分隔符、完整肯定句且与已解析集合一致的枚举。"""
    if len(value) < 2:
        return False
    # 不从任意长句中截取子串，避免忽略否定、例外或另一个未识别的方式。
    phrase = raw.strip().rstrip("。！!，,").strip()
    match = re.fullmatch(
        r"(?:我)?(?:这次|本次)?(?:只接受|只考虑|只选|接受|可选|可坐|坐)?"
        r"(.+?)" + TRANSPORT_LIST_END, phrase)
    if not match:
        return False
    names, count = match.groups()
    if count and TRANSPORT_COUNTS.get(count, count) != str(len(value)):
        return False
    parts = re.split(r"以及|或者|[、，,和与或/]", names)
    listed = {TRANSPORT_NAMES.get(part.strip()) for part in parts}
    return listed == set(value)


def check_transport(draft):
    state = status_of(draft, "allowed_transport")
    value = normalize_transports(value_of(draft, "allowed_transport") or [])
    raw = raw_of(draft, "allowed_transport")
    if any(code not in CANONICAL for code in value):
        code = "TRANSPORT_UNKNOWN"
    elif state in ("ambiguous", "conflict"):
        code = "TRANSPORT_VAGUE"
    elif any(word in (raw or "") for word in VAGUE_CHOICE) and not explicit_transport_list(raw, value):
        code = "TRANSPORT_VAGUE"
    elif state == "missing" or not value:
        code = "FIELD_MISSING"
    else:
        return []
    return [make_issue("allowed_transport", code, "请确认可以接受哪些交通方式。",
                       raw, list(CANONICAL))]


def check_taboo(draft):
    state = status_of(draft, "taboo_tags")
    value = value_of(draft, "taboo_tags")
    raw = raw_of(draft, "taboo_tags")
    must = value_of(draft, "must_visit_tags") or []
    if state == "conflict" or set(value or []) & set(must):
        return [make_issue("taboo_tags", "TABOO_CONFLICT",
                           "想去和不想去的地点类型有冲突，请确认保留哪一项。", raw)]
    if state == "ambiguous" and value is None:
        return [make_issue("taboo_tags", "TAG_UNKNOWN",
                           "请具体说明需要避开的地点类型，或确认没有禁忌。", raw)]
    if state == "missing" or value is None:
        return [make_issue("taboo_tags", "TABOO_MISSING",
                           "有没有不去的场所类型？没有可以回答无。", raw)]
    return []


def check_unknown_tags(draft):
    issues = []
    for name in ("taboo_tags", "must_visit_tags", "interest_tags"):
        value = value_of(draft, name) or []
        known = INTEREST_TAGS if name == "interest_tags" else KNOWN_TAGS
        if any(tag not in known for tag in value):
            issues.append(make_issue(name, "TAG_UNKNOWN",
                                     "请确认无法映射到地点类型的标签。", raw_of(draft, name)))
    return issues


def normalized_value(name, value):
    if name == "allowed_transport":
        return normalize_transports(value)
    if name == "budget_basis":
        return {**value, "share_rule": None}
    if name.endswith("_tags"):
        return list(dict.fromkeys(value))
    return value


def build_dto(draft):
    dto = {name: maker() for name, maker in OPTIONAL_DEFAULT.items()}
    for name in (*REQUIRED, *OPTIONAL_DEFAULT):
        if status_of(draft, name) == "resolved":
            dto[name] = normalized_value(name, value_of(draft, name))
    return dto


def validate_draft(draft, room_date):
    issues = []
    issues.extend(check_windows(draft, room_date))
    issues.extend(check_budget(draft))
    issues.extend(check_transport(draft))
    issues.extend(check_taboo(draft))
    issues.extend(check_unknown_tags(draft))
    covered = {issue["field"].split("/")[2] for issue in issues}
    if "budget_cap" in covered:
        covered.add("budget_basis")
    if any(issue["code"] == "TABOO_CONFLICT" for issue in issues):
        covered.add("must_visit_tags")
    for name in draft["fields"]:
        state = status_of(draft, name)
        if name not in covered and state in ("ambiguous", "conflict"):
            code = "TAG_UNKNOWN" if name.endswith("_tags") else "FIELD_MISSING"
            issues.append(make_issue(name, code, "请核对该项偏好。", raw_of(draft, name)))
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
