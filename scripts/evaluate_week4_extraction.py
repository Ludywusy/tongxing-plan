"""Validate D's gold cases or score offline, manually normalized capture JSON."""

import argparse
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'fixtures/week4-extraction-cases.json'
FIELDS = ('available_windows', 'budget_cap', 'budget_basis', 'allowed_transport', 'taboo_tags')
SPLITS = ('development', 'holdout')
CASE_TYPES = {'normal', 'missing', 'ambiguous', 'conflict', 'boundary'}
STATES = {'exact', 'missing', 'ambiguous', 'conflict'}
OUTCOMES = {'ok', 'timeout', 'upstream_error', 'invalid_response'}
SHANGHAI = timezone(timedelta(hours=8))


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def normalize(field, value, day, codes):
    """Define semantic equality after explicit adapter projection, not API shape."""
    if field == 'budget_cap':
        check(type(value) is int and value >= 0, 'budget must be a nonnegative integer in cents')
        return value
    if field == 'budget_basis':
        check(isinstance(value, dict) and set(value) == {'scope', 'includes_transport'} and
              value['scope'] in {'per_person', 'per_group'} and type(value['includes_transport']) is bool,
              'expected only explicit budget scope and transport flag')
        return value
    check(isinstance(value, list), f'{field} must be a list')
    if field == 'available_windows':
        result = []
        for row in value:
            check(isinstance(row, dict) and set(row) == {'start', 'end'}, 'expected start and end')
            parsed = [datetime.fromisoformat(row[key]) for key in ('start', 'end')]
            check(all(dt.utcoffset() is not None for dt in parsed), 'window endpoints need explicit offsets')
            start, end = (dt.astimezone(SHANGHAI) for dt in parsed)
            check(start.date() == end.date() == day and start < end,
                  'windows need aware increasing endpoints on the room date')
            result.append((start, end))
        check(result and len(result) == len(set(result)), 'empty or duplicate windows')
        return tuple(sorted(result))
    check(all(isinstance(item, str) and item.strip() for item in value) and len(value) == len(set(value)),
          f'{field} must contain unique nonempty strings')
    if field == 'allowed_transport':
        check(value and set(value) <= codes, 'transport must be nonempty and use canonical codes')
    return tuple(sorted(value))


def field_set(values, context):
    check(isinstance(values, list) and all(isinstance(field, str) and field in FIELDS for field in values)
          and len(values) == len(set(values)), f'{context}: invalid or repeated follow-up field')
    return set(values)


def load_cases(path=FIXTURE):
    fixture = read_json(path)
    codes = set(read_json(ROOT / 'schemas/transport-codes.json')['canonical'])
    check(fixture['context']['timezone'] == 'Asia/Shanghai', 'wrong room timezone')
    day = date.fromisoformat(fixture['context']['room_date'])
    rows = {}
    seen_text = set()
    for item in fixture['cases']:
        key, text = item['id'], item['text']
        check(re.fullmatch(r'D04-\d{2}', key) and key not in rows, f'{key}: invalid or duplicate ID')
        check(isinstance(text, str) and text.strip() and text not in seen_text, f'{key}: empty or duplicate input')
        check(item['origin'] == 'synthetic' and item['type'] in CASE_TYPES and item['split'] in SPLITS,
              f'{key}: invalid origin / type / split')
        expected = item['expected']
        check(set(expected['fields']) == set(FIELDS), f'{key}: all five fields must be labeled')
        field_set(expected['follow_ups'], key)
        for field, gold in expected['fields'].items():
            state = gold['state']
            check(state in STATES and set(gold) == ({'state', 'value'} if state == 'exact' else {'state'}),
                  f'{key}/{field}: state/value mismatch')
            if state == 'exact':
                normalize(field, gold['value'], day, codes)
        seen_text.add(text)
        rows[key] = item
    check(Counter(row['split'] for row in rows.values()) == {'development': 30, 'holdout': 10},
          'expected 30 development and 10 holdout cases')
    for split in SPLITS:
        check({row['type'] for row in rows.values() if row['split'] == split} == CASE_TYPES,
              f'{split}: missing a case type')
    return fixture, rows, day, codes


def count(hits, total):
    return {'hits': hits, 'total': total, 'rate': hits / total if total else None}


def evaluate(catalogue, capture, split):
    fixture, cases, day, codes = catalogue
    check(split in SPLITS and capture['dataset_version'] == fixture['version'], 'split or dataset version mismatch')
    check(capture['split'] == split, 'capture split does not match requested split')
    check(capture['stage'] in {'model_raw', 'service_validated', 'after_user'}, 'unknown capture stage')
    check(capture['run_kind'] in {'real', 'synthetic'}, 'run_kind must be real or synthetic')
    for key in ('model_version', 'prompt_version', 'command'):
        check(isinstance(capture[key], str) and capture[key].strip(), f'{key} must be recorded')
    if capture['stage'] == 'after_user':
        raise ValueError('user-edited forms must be observed separately, not scored against pre-answer gold')
    outcomes, expected_n, correct, unsupported, eligible = (Counter() for _ in range(5))
    follow_expected = follow_correct = follow_extra = 0
    elapsed = []
    details = []
    used = set()
    for observation in capture['observations']:
        case_id, status = observation['case_id'], observation['status']
        check(case_id in cases and cases[case_id]['split'] == split and case_id not in used,
              f'{case_id}: missing, duplicate or outside selected split')
        check(status in OUTCOMES, f'{case_id}: unknown outcome')
        outcomes[status] += 1
        used.add(case_id)
        duration = observation.get('duration_ms')
        if duration is not None:
            check(type(duration) is int and duration >= 0, f'{case_id}: invalid duration_ms')
            elapsed.append(duration)
        status_ok = status == 'ok'
        actual = observation.get('fields', {})
        questions = field_set(observation.get('follow_ups', []), case_id)
        check(isinstance(actual, dict) and actual.keys() <= set(FIELDS), f'{case_id}: unknown projected field')
        check(status_ok or (not actual and not questions), f'{case_id}: failed response cannot carry scored output')
        gold = cases[case_id]['expected']
        target = set(gold['follow_ups'])
        follow_correct += len(target & questions)
        follow_expected += len(target)
        follow_extra += len(questions - target)
        problems = []
        for field, expected in gold['fields'].items():
            value = actual.get(field)
            if expected['state'] == 'exact':
                expected_n[field] += 1
                if value is None:
                    problems.append((field, 'missing'))
                    continue
                try:
                    matched = normalize(field, value, day, codes) == normalize(field, expected['value'], day, codes)
                except (TypeError, ValueError):
                    matched = False
                correct[field] += matched
                if not matched:
                    problems.append((field, 'wrong_value'))
            elif status_ok:
                eligible[field] += 1
                if value is not None:
                    unsupported[field] += 1
                    problems.append((field, 'unsupported_value'))
        if problems or target != questions or not status_ok:
            details.append({'case_id': case_id, 'outcome': status, 'field_issues': problems,
                            'missed_follow_ups': sorted(target - questions), 'extra_follow_ups': sorted(questions - target)})
    available = sum(item['split'] == split for item in cases.values())
    return {'run_kind': capture['run_kind'], 'stage': capture['stage'], 'split': split,
            'dataset_version': fixture['version'], 'model_version': capture['model_version'],
            'prompt_version': capture['prompt_version'], 'command': capture['command'],
            'outcomes': {k: outcomes[k] for k in sorted(OUTCOMES)}, 'attempted': len(used),
            'available_cases': available, 'not_run': available - len(used),
            'valid_response': count(outcomes['ok'], len(used)),
            'fields': {field: count(correct[field], expected_n[field]) for field in FIELDS},
            'field_micro_average': count(sum(correct.values()), sum(expected_n.values())),
            'follow_up_coverage': count(follow_correct, follow_expected), 'extra_follow_ups': follow_extra,
            'unsupported_values': count(sum(unsupported.values()), sum(eligible.values())),
            'latency_ms': {'count': len(elapsed), 'min': min(elapsed, default=None), 'max': max(elapsed, default=None)},
            'cases_with_issues': details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path, help='JSON with normalized observations; without this only validate gold')
    parser.add_argument('--split', choices=SPLITS, default='development')
    args = parser.parse_args()
    try:
        catalogue = load_cases()
        fixture, rows, _, _ = catalogue
        result = (evaluate(catalogue, read_json(args.capture), args.split) if args.capture else
                  {'dataset_version': fixture['version'], 'annotation_status': fixture['annotation_status'],
                   'splits': Counter(row['split'] for row in rows.values()),
                   'types': Counter(row['type'] for row in rows.values()), 'model_called': False})
    except (TypeError, ValueError, OSError, KeyError) as exc:
        parser.exit(1, f'extraction QA failed: {exc}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
