"""Check the public-fact layer; opt in to simulated route and budget QA with --demo."""

import argparse
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from algorithm.conflict_detector import REQUIRED_MEMBER_IDS, detect_resolved

ROOT = Path(__file__).resolve().parents[1]
FILES = ('sources', 'poi', 'travel_times', 'demo_routes')
SHANGHAI = timezone(timedelta(hours=8))
SHARE_RULE = 'equal_then_remainder_by_member_id'
ID = re.compile(r'[a-z][a-z0-9-]*')


class DataError(ValueError):
    """Unusable dataset or inconsistent scenario."""


def require(ok, context, message):
    if not ok:
        raise DataError(f'{context}: {message}')


def load_package(root=ROOT):
    def read(path):
        return json.loads(path.read_text(encoding='utf-8'))

    return ({key: read(root / 'data' / f'{key}.json') for key in FILES},
            read(root / 'schemas' / 'transport-codes.json'))


def index(rows, label):
    require(isinstance(rows, list) and rows, label, 'expected nonempty list')
    result = {}
    for row in rows:
        key = row['id']
        require(isinstance(key, str) and ID.fullmatch(key), label, 'invalid ID')
        require(key not in result, key, f'duplicate ID in {label}')
        result[key] = row
    return result


def integer(value, ctx, minimum=0):
    require(type(value) is int and value >= minimum, ctx, f'expected integer >= {minimum}')
    return value


def text(value, ctx):
    require(isinstance(value, str) and value.strip(), ctx, 'expected nonempty text')


def stamp(value, ctx):
    parsed = datetime.fromisoformat(value)
    require(parsed.utcoffset() == SHANGHAI.utcoffset(None) and 'T' in value,
            ctx, 'expected ISO timestamp with +08:00')
    return parsed


def local_minute(value, ctx):
    require(isinstance(value, str) and re.fullmatch(r'\d{2}:\d{2}', value), ctx, 'expected HH:MM')
    hour, minute = map(int, value.split(':'))
    require(hour < 24 and minute < 60 or (hour, minute) == (24, 0), ctx, 'invalid HH:MM')
    return 60 * hour + minute


def opening_bounds(window, ctx):
    opens = local_minute(window['opens'], ctx)
    closes = local_minute(window['closes'], ctx)
    cutoff = window['admission_cutoff']
    if cutoff is not None:
        cutoff = local_minute(cutoff, ctx)
        require(opens < cutoff <= closes, ctx, 'cutoff outside opening window')
    require(opens < closes, ctx, 'opening window must be positive')
    return opens, closes, cutoff


def actual_cost(cost, allowed, ctx):
    status, amount = cost['status'], cost['amount_cents']
    require(status in allowed, ctx, 'unexpected factual cost status')
    require(cost['basis'] in {'per_person', 'group_total'}, ctx, 'unknown cost basis')
    if status == 'unknown':
        require(amount is None, ctx, 'unknown cost must be null (not zero)')
        text(cost['note'], ctx)
    else:
        integer(amount, ctx, 1 if status == 'confirmed_paid' else 0)
        require(status == 'confirmed_paid' or amount == 0, ctx, 'free/not applicable must be zero')


def validate(package, codes, *, demo=False):
    source_data, poi_data, travel, scenario = (package[key] for key in FILES)
    version = poi_data['data_version']
    text(version, 'data_version')
    require(all(doc['schema_version'] == '1.0' and doc['data_version'] == version
                for doc in (source_data, poi_data, travel, scenario)), version, 'version mismatch')
    reviewed_on = date.fromisoformat(poi_data['reviewed_on'])
    require(travel['reviewed_on'] == poi_data['reviewed_on'], version, 'review date mismatch')
    require(travel['transport_codes_version'] == codes['version'], version, 'transport code mismatch')
    canonical = set(codes['canonical'])
    sources = index(source_data['sources'], 'sources')
    for sid, src in sources.items():
        text(src['publisher'], sid)
        text(src['supports'], sid)
        reviewed = date.fromisoformat(src['reviewed_on'])
        published = src['published_on']
        require(reviewed <= reviewed_on and (published is None or date.fromisoformat(published) <= reviewed),
                sid, 'publication/review date inconsistent')
        if src['reuse_status'] == 'synthetic':
            require(src['url'] is None, sid, 'synthetic source must not use an external URL')
        else:
            require(src['reuse_status'] == 'permission_unconfirmed', sid, 'unexpected reuse status')
            require(isinstance(src['url'], str) and src['url'].startswith('https://'), sid, 'missing source URL')

    def refs(row, *, required):
        ids = row['source_ids']
        require(isinstance(ids, list) and (not required or ids), row['id'], 'missing source refs')
        require(len(ids) == len(set(ids)) and all(
            sid in sources and sources[sid]['reuse_status'] != 'synthetic' for sid in ids
        ), row['id'], 'invalid public source reference')

    def synthetic(row, ctx):
        src = sources.get(row['source_id'], {})
        require(src.get('reuse_status') == 'synthetic', ctx, 'missing synthetic source')

    origin = poi_data['origin']
    campus = next(iter(index([origin], 'origin')))
    places = index(poi_data['pois'], 'POIs')
    require(campus not in places and origin['category'] == 'campus_origin', campus, 'origin must be separate')
    for place in [origin, *places.values()]:
        for field in ('name', 'location', 'category'):
            text(place[field], place['id'])
        refs(place, required=True)
        require(place['coordinates'] is None, place['id'], 'v1 has no sourced coordinates')
    counts = Counter(place['environment'] for place in places.values())
    require(counts.keys() <= {'indoor', 'outdoor'} and len(places) >= 12
            and min(counts['indoor'], counts['outdoor']) >= 4, version, 'POI coverage below target')

    active = set()
    for pid, place in places.items():
        fact = place['opening']
        state = fact['status']
        require(state in {'regular_reference', 'unknown', 'closure_notice'}, pid, 'bad opening status')
        text(fact['note'], pid)
        if state == 'regular_reference':
            days = fact['weekdays']
            require(isinstance(days, list) and days and len(days) == len(set(days))
                    and all(type(d) is int and 1 <= d <= 7 for d in days), pid, 'invalid opening weekdays')
            opening_bounds(fact['window'], pid)
        else:
            require(fact['weekdays'] is None and fact['window'] is None, pid,
                    'unknown/closed must not contain a factual opening window')
        actual_cost(place['admission'], {'unknown', 'confirmed_free', 'confirmed_paid'}, pid)
        require(place['admission']['basis'] == 'per_person', pid, 'admission must be per person')
        assumption = place['demonstration']
        if state == 'closure_notice':
            require(assumption is None, pid, 'closed POI cannot be a demo option')
            continue
        active.add(pid)
        synthetic(assumption, pid)
        integer(assumption['duration_minutes'], pid, 1)
        opening_bounds(assumption['opening'], pid)
        if state == 'regular_reference':
            require(assumption['opening_status'] == state and assumption['opening'] == fact['window'],
                    pid, 'demo must preserve the published regular window')
        else:
            require(assumption['opening_status'] == 'simulated', pid, 'unsourced hours must be simulated')
        if place['admission']['status'] == 'unknown':
            integer(assumption['reserve_cents'], pid, 1)
        else:
            require(assumption['reserve_cents'] is None, pid, 'cannot also reserve for known admission')

    edges = index(travel['segments'], 'segments')
    require(len(edges) >= 30, version, 'directed segment count below target')
    keys = set()
    all_nodes = active | {campus}
    scenario_day = date.fromisoformat(scenario['scenario_date'])
    for tid, edge in edges.items():
        a, b, mode = (edge[k] for k in ('from_id', 'to_id', 'mode'))
        require(a in all_nodes and b in all_nodes and a != b, tid, 'invalid endpoint or closed POI')
        require(mode in canonical, tid, 'noncanonical transport mode')
        require((a, b, mode) not in keys, tid, 'duplicate directed segment')
        keys.add((a, b, mode))
        refs(edge, required=False)
        require(edge['duration_minutes'] is None, tid, 'v1 has no observed durations')
        actual_cost(edge['fare'], {'not_applicable'} if mode == 'walk' else {'unknown'}, tid)
        assumption = edge['demonstration']
        synthetic(assumption, tid)
        require(assumption['status'] == 'simulated', tid, 'missing simulation flag')
        start, end = (stamp(assumption[k], tid) for k in ('valid_from', 'valid_until'))
        require(start.date() == end.date() == scenario_day and start < end, tid, 'invalid segment date/window')
        integer(assumption['minutes'], tid, 1)
        fare = integer(assumption['fare_cents'], tid)
        scope = 'group_total' if mode == 'taxi' else 'per_person'
        require(assumption['fare_basis'] == edge['fare']['basis'] == scope, tid, 'fare basis mismatch')
        require((fare == 0) == (mode == 'walk'), tid, 'unexpected zero/nonzero demo fare')
    for tid, edge in edges.items():
        require((edge['to_id'], edge['from_id'], edge['mode']) in keys, tid, 'missing reverse segment')
    reachable = {campus}
    while True:
        added = {b for a, b, _ in keys if a in reachable} - reachable
        if not added:
            break
        reachable.update(added)
    require(reachable == all_nodes, version, 'an active POI cannot be reached from campus')

    result = dict(data_version=version, poi_count=len(places), indoor=counts['indoor'],
                  outdoor=counts['outdoor'], catalogued_not_selectable=sorted(places.keys() - active),
                  directed_segments=len(edges), actual_durations_known=0,
                  actual_purchased_fares_known=0)
    if demo:
        result['simulation'] = validate_scenario(scenario, campus, places, edges, canonical, scenario_day)
    return result


def split_cost(cents, basis, members):
    if basis == 'per_person':
        return dict.fromkeys(members, cents)
    base, remainder = divmod(cents, len(members))
    return {mid: base + (i < remainder) for i, mid in enumerate(sorted(members))}


def validate_scenario(scenario, campus, places, edges, canonical, day):
    require(scenario['status'] == 'simulated' and scenario['campus_id'] == campus,
            'scenario', 'invalid simulation label or campus')
    start, deadline = (stamp(scenario[k], 'scenario') for k in ('start', 'return_by'))
    rain_start, rain_end = (stamp(scenario['simulated_rain'][k], 'rain') for k in ('start', 'end'))
    require(start.date() == deadline.date() == day and start <= rain_start < rain_end <= deadline,
            'scenario', 'invalid date, deadline or rain window')
    members = index(scenario['members'], 'members')
    require(set(members) == set(REQUIRED_MEMBER_IDS), 'members', 'expected exactly m01 through m04')
    caps = {mid: integer(m['budget_cap_cents'], mid) for mid, m in sorted(members.items())}
    basis = scenario['budget_basis']
    require(basis['includes_transport'] is True and basis['includes_admission'] is True
            and basis['includes_demo_reserves'] is True and basis['scope'] == 'per_person'
            and basis['share_rule'] == SHARE_RULE and sorted(basis['excludes']) == ['guide', 'meal', 'shopping'],
            'scenario', 'unexpected demo budget basis')
    routes = index(scenario['routes'], 'routes')
    require(sum(route['alternative_for'] is None for route in routes.values()) >= 3,
            'routes', 'expected >= 3 full base routes')
    fixture = dict(fixture_version=scenario['data_version'], members=[
        dict(member_id=mid, budget_cap=cap, budget_basis=dict(includes_transport=True,
             scope='per_person', share_rule=None), taboo_tags=[], allowed_transport=sorted(canonical),
             available_windows=[dict(start=start.isoformat(), end=deadline.isoformat())])
        for mid, cap in caps.items()])
    reports = {rid: evaluate_route(route, campus, places, edges, fixture,
                                   start, deadline, rain_start, rain_end)
               for rid, route in routes.items()}
    alternatives = 0
    path_shapes = set()
    for rid, route in routes.items():
        shape = tuple(row['poi_id'] for row in reports[rid]['visits'])
        require(shape not in path_shapes, rid, 'duplicate stop sequence')
        path_shapes.add(shape)
        parent_id = route['alternative_for']
        if parent_id is None:
            continue
        alternatives += 1
        require(parent_id in routes and routes[parent_id]['alternative_for'] is None, rid, 'invalid base route')
        child, parent = reports[rid], reports[parent_id]
        require(parent['rain_conflicts'] and not child['rain_conflicts']
                and any(v['environment'] == 'indoor' and v['poi_id'] not in parent['rain_conflicts']
                        for v in child['visits'])
                and not set(shape).intersection(parent['rain_conflicts']),
                rid, 'rain substitute must replace the affected outdoor stop with an indoor option')
    require(alternatives > 0, 'routes', 'missing rain substitute')
    return dict(status='simulated', caps_cents=caps, budget_basis=basis, routes=list(reports.values()))


def evaluate_route(route, campus, places, edges, fixture, start, deadline, rain_start, rain_end):
    rid = route['id']
    text(route['name'], rid)
    ids = route['segment_ids']
    require(isinstance(ids, list) and len(ids) >= 2 and len(ids) == len(set(ids)),
            rid, 'short route or duplicate segment charge')
    mids = [m['member_id'] for m in fixture['members']]
    totals = dict.fromkeys(mids, 0)
    group_total = 0
    nodes, charges, visits, rain_conflicts = [], [], [], []
    seen = set()
    now, location = start, campus
    midnight = start.replace(hour=0, minute=0, second=0, microsecond=0)

    def charge(key, kind, cents, basis, status):
        nonlocal group_total
        allocations = split_cost(cents, basis, mids)
        expected = cents if basis == 'group_total' else cents * len(mids)
        require(sum(allocations.values()) == expected, key, 'shared split does not reconcile')
        group_total += expected
        for mid, amount in allocations.items():
            totals[mid] += amount
        charges.append(dict(id=key, kind=kind, basis=basis, amount_cents=cents,
                            status=status, allocated_cents=allocations))

    for index_, tid in enumerate(ids):
        require(tid in edges, rid, f'missing segment {tid}')
        edge = edges[tid]
        require(edge['from_id'] == location, rid, f'{tid} breaks route continuity')
        assumed = edge['demonstration']
        arrival = now + timedelta(minutes=assumed['minutes'])
        require(stamp(assumed['valid_from'], tid) <= now < arrival <= stamp(assumed['valid_until'], tid),
                rid, f'{tid} outside simulated transport window')
        nodes.append(dict(node_id=tid, kind='transit', transport=edge['mode'], from_id=location,
                          to_id=edge['to_id'], start=now.isoformat(), end=arrival.isoformat()))
        charge(tid, 'transport', assumed['fare_cents'], assumed['fare_basis'], 'simulated')
        location, now = edge['to_id'], arrival
        final = index_ == len(ids) - 1
        require((location == campus) == final, rid, 'route must return to the same campus only at the end')
        if final:
            continue
        require(location not in seen, rid, 'duplicate visit charge')
        seen.add(location)
        place = places[location]
        opening = place['opening']
        require(opening['status'] != 'closure_notice', rid, f'{location} closed')
        if opening['status'] == 'regular_reference':
            require(now.isoweekday() in opening['weekdays'], rid, f'{location} closed on scenario weekday')
        poi = place['demonstration']
        opens, closes, cutoff = opening_bounds(poi['opening'], location)
        departure = now + timedelta(minutes=poi['duration_minutes'])
        require(midnight + timedelta(minutes=opens) <= now < departure <= midnight + timedelta(minutes=closes),
                rid, f'{location} outside opening window')
        if cutoff is not None:
            require(now < midnight + timedelta(minutes=cutoff), rid, f'{location} at/after admission cutoff')
        if place['environment'] == 'outdoor' and max(now, rain_start) < min(departure, rain_end):
            rain_conflicts.append(location)
        visits.append(dict(poi_id=location, start=now.isoformat(), end=departure.isoformat(),
                           environment=place['environment'], opening_status=poi['opening_status']))
        nodes.append(dict(node_id=location, kind='activity', place_tag=place['category'],
                          indoor=place['environment'] == 'indoor', start=now.isoformat(), end=departure.isoformat()))
        admission = place['admission']
        if admission['amount_cents'] is None:
            charge(location, 'reserve', poi['reserve_cents'], 'per_person', 'simulated')
        else:
            charge(location, 'admission', admission['amount_cents'], 'per_person', admission['status'])
        now = departure

    require(now <= deadline, rid, 'late return')
    require(sum(totals.values()) == group_total, rid, 'member and group totals differ')
    projection = dict(candidate_id=rid, window=dict(start=start.isoformat(), end=now.isoformat()),
                      nodes=nodes, cost_per_member=totals,
                      source=dict(type='simulated', note='Offline D QA; not a backend candidate'))
    assessment = detect_resolved(fixture, projection)
    require(assessment['status'] == 'feasible', rid,
            f"B detector: {assessment['status']}: {assessment['reasons'] or assessment['missing_fields']}")
    return dict(id=rid, name=route['name'], alternative_for=route['alternative_for'],
                status='simulated', returned_at=now.isoformat(), group_total_cents=group_total,
                rain_conflicts=rain_conflicts, visits=visits, charges=charges,
                detector_status=assessment['status'], candidate_projection=projection)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true', help='explicitly opt in to simulated times, fares and routes')
    parser.add_argument('--json', action='store_true', help='output full QA results as JSON')
    args = parser.parse_args()
    try:
        result = validate(*load_package(), demo=args.demo)
    except (ValueError, KeyError, OSError, TypeError) as exc:
        parser.exit(1, f'QA failed: {exc}\n')
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print(f"QA OK {result['data_version']}: {result['poi_count']} POIs "
          f"({result['indoor']} indoor, {result['outdoor']} outdoor), "
          f"{result['directed_segments']} directed segments")
    for row in result.get('simulation', {}).get('routes', []):
        costs = row['candidate_projection']['cost_per_member']
        print(f"  [simulated] {row['id']} return {row['returned_at'][11:16]}; "
              f"member cents {list(costs.values())}; group cents {row['group_total_cents']}; "
              f"rain conflicts {row['rain_conflicts']}; detector {row['detector_status']}")


if __name__ == '__main__':
    main()
