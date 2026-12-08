"""Offline D deliverables; no model, backend, map provider, or handset is called."""

import unittest
from copy import deepcopy
from datetime import datetime

from scripts.evaluate_week4_extraction import ROOT, evaluate, load_cases, read_json
from scripts.validate_poi_data import DataError, load_package, validate


class ExtractionEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = load_cases()
        _, cls.rows, _, _ = cls.catalogue

    def capture(self, rows, **overrides):
        return dict(dataset_version='d-extraction-0.1.0', model_version='handwritten',
                    prompt_version='none', command='unit test, no model', stage='service_validated',
                    run_kind='synthetic', split='development', observations=rows) | overrides

    def test_gold_size_and_key_semantics(self):
        self.assertEqual(len(self.rows), 40)
        self.assertEqual(self.rows['D04-01']['expected']['fields']['taboo_tags']['value'], [])
        self.assertEqual(self.rows['D04-07']['expected']['fields']['taboo_tags'], {'state': 'missing'})
        self.assertEqual(self.rows['D04-04']['expected']['fields']['budget_cap'], {'state': 'ambiguous'})
        self.assertEqual(self.rows['D04-10']['expected']['fields']['budget_cap']['value'], 8001)
        self.assertEqual(self.rows['D04-28']['expected']['fields']['budget_cap']['value'], 0)

    def test_correct_semantic_normalization(self):
        expected = self.rows['D04-01']['expected']['fields']
        values = {key: deepcopy(row['value']) for key, row in expected.items()}
        values['allowed_transport'].reverse()
        values['available_windows'] = [{'start': '2026-12-05T05:30:00Z', 'end': '2026-12-05T09:00:00Z'}]
        result = evaluate(self.catalogue, self.capture([{'case_id': 'D04-01', 'status': 'ok', 'fields': values}]),
                          'development')
        self.assertEqual(result['field_micro_average'], {'hits': 5, 'total': 5, 'rate': 1.0})
        self.assertEqual(result['not_run'], 29)
        self.assertIsNone(result['follow_up_coverage']['rate'])
        self.assertEqual(result['run_kind'], 'synthetic')

    def test_scoring_counts_timeout_wrong_units_and_unsupported_fill(self):
        expected = self.rows['D04-07']['expected']['fields']
        values = {key: deepcopy(row['value']) for key, row in expected.items() if row['state'] == 'exact'}
        values.update(taboo_tags=[], budget_cap=80)
        observation = {'case_id': 'D04-07', 'status': 'ok', 'duration_ms': 42,
                       'fields': values, 'follow_ups': ['taboo_tags', 'allowed_transport']}
        timeout = {'case_id': 'D04-02', 'status': 'timeout', 'duration_ms': 1000}
        result = evaluate(self.catalogue, self.capture([observation, timeout]), 'development')
        self.assertEqual(result['field_micro_average'], {'hits': 3, 'total': 8, 'rate': 3/8})
        self.assertEqual(result['follow_up_coverage'], {'hits': 1, 'total': 2, 'rate': 0.5})
        self.assertEqual(result['extra_follow_ups'], 1)
        self.assertEqual(result['unsupported_values'], {'hits': 1, 'total': 1, 'rate': 1.0})
        self.assertEqual(result['valid_response'], {'hits': 1, 'total': 2, 'rate': 0.5})
        self.assertEqual(result['latency_ms'], {'count': 2, 'min': 42, 'max': 1000})

    def test_reject_duplicate_and_cross_split(self):
        row = {'case_id': 'D04-01', 'status': 'timeout'}
        for observations in ([row, row], [dict(row, case_id='D04-31')]):
            with self.subTest(observations=observations), self.assertRaisesRegex(ValueError, 'outside selected split'):
                evaluate(self.catalogue, self.capture(observations), 'development')

    def test_no_model_rate_for_user_edited_stage_or_nonexecuted_capture(self):
        with self.assertRaisesRegex(ValueError, 'user-edited'):
            evaluate(self.catalogue, self.capture([], stage='after_user'), 'development')
        result = evaluate(self.catalogue, self.capture([]), 'development')
        self.assertEqual(result['attempted'], 0)
        self.assertEqual(result['valid_response']['total'], 0)
        self.assertIsNone(result['valid_response']['rate'])


class Week5RouteFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.package, cls.codes = load_package()
        cls.demo = read_json(ROOT / 'fixtures/week5-route-demo.json')
        output = validate(cls.package, cls.codes, demo=True)
        cls.simulation = output['simulation']
        cls.routes = {row['id']: row for row in cls.simulation['routes']}

    def test_r02_timeline_and_cost_against_source_data(self):
        demo = self.demo
        self.assertEqual(demo['mode'], 'offline_simulated')
        self.assertFalse(demo['map']['has_verified_coordinates'])
        self.assertEqual(demo['data_version'], self.package['poi']['data_version'])
        route = self.routes[demo['route_id']]
        projection = route['candidate_projection']
        self.assertEqual(projection['window']['start'], demo['valid_from'])
        self.assertEqual(self.package['demo_routes']['return_by'], demo['return_by'])
        self.assertEqual(route['returned_at'], demo['expected']['returned_at'])
        self.assertEqual(projection['cost_per_member'], demo['expected']['personal_cost_cents'])
        self.assertEqual(route['group_total_cents'], demo['expected']['group_cost_cents'])
        self.assertEqual(self.simulation['caps_cents'], demo['expected']['budget_cap_cents'])
        edges = {row['id']: row for row in self.package['travel_times']['segments']}
        places = {row['id']: row for row in self.package['poi']['pois']}
        source_ids = {row['id'] for row in self.package['sources']['sources']}
        self.assertEqual(len(demo['timeline']), len(projection['nodes']))
        self.assertEqual(len(demo['timeline']), len(route['charges']))
        prev = '13:30'
        positions = [demo['origin_id']]
        minutes = {'transport': 0, 'visit': 0}
        for line, node, charge in zip(demo['timeline'], projection['nodes'], route['charges']):
            with self.subTest(segment=line['id']):
                self.assertEqual(line['id'], node['node_id'])
                self.assertEqual(line['id'], charge['id'])
                self.assertEqual((line['start'], line['end']), (node['start'][11:16], node['end'][11:16]))
                self.assertEqual(line['start'], prev)
                prev = line['end']
                duration = datetime.fromisoformat(node['end']) - datetime.fromisoformat(node['start'])
                self.assertEqual(duration.total_seconds(), line['minutes'] * 60)
                minutes[line['kind']] += line['minutes']
                self.assertEqual(line['amount_cents'], charge['amount_cents'])
                self.assertEqual(line['basis'], charge['basis'])
                self.assertEqual(line['time_status'], 'simulated')
                self.assertLessEqual(set(line['source_ids']), source_ids)
                if line['kind'] == 'transport':
                    edge = edges[line['id']]
                    self.assertEqual((line['from_id'], line['to_id'], line['mode']),
                                     (node['from_id'], node['to_id'], node['transport']))
                    self.assertEqual(line['from_id'], positions[-1])
                    positions.append(line['to_id'])
                    self.assertEqual(line['actual_duration_minutes'], edge['duration_minutes'])
                    self.assertEqual(line['actual_cost_cents'], edge['fare']['amount_cents'])
                    self.assertEqual(line['actual_cost_status'], edge['fare']['status'])
                    self.assertEqual(line['cost_status'], 'not_applicable' if line['mode'] == 'walk' else 'simulated')
                    self.assertEqual(set(line['source_ids']), set(edge['source_ids']) | {edge['demonstration']['source_id']})
                else:
                    place = places[line['id']]
                    self.assertEqual(line['id'], positions[-1])
                    self.assertEqual(line['opening_status'], place['demonstration']['opening_status'])
                    self.assertEqual(line['cost_status'], charge['status'])
                    self.assertEqual(set(line['source_ids']), set(place['source_ids']) | {place['demonstration']['source_id']})
        self.assertEqual(positions, demo['map']['node_order'])
        self.assertEqual(positions[-1], demo['return_to_id'])
        self.assertEqual(minutes['transport'], demo['expected']['transport_minutes'])
        self.assertEqual(minutes['visit'], demo['expected']['activity_minutes'])
        self.assertEqual(sum(minutes.values()), demo['expected']['total_minutes'])

    def test_simulation_cannot_be_reused_for_another_room_date(self):
        package = deepcopy(self.package)
        package['demo_routes']['scenario_date'] = '2026-12-14'
        with self.assertRaisesRegex(DataError, 'invalid segment date/window'):
            validate(package, self.codes, demo=True)

    def test_r03_group_cost_conserves_integer_cents(self):
        reference = self.demo['shared_cost_regression']
        route = self.routes[reference['route_id']]
        bill = next(c for c in route['charges'] if c['id'] == reference['segment_id'])
        for key in ('basis', 'status', 'amount_cents', 'allocated_cents'):
            self.assertEqual(bill[key], reference[key])
        self.assertEqual(sum(bill['allocated_cents'].values()), bill['amount_cents'])
        self.assertEqual(route['candidate_projection']['cost_per_member'], reference['route_personal_cost_cents'])
        self.assertEqual(route['group_total_cents'], reference['route_group_cost_cents'])


if __name__ == '__main__':
    unittest.main()
