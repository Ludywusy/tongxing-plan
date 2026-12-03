"""D's offline POI/travel acceptance checks; no real-time or device assertions."""

import unittest
from copy import deepcopy

from scripts.validate_poi_data import DataError, load_package, split_cost, validate


class PoiDataQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.package, cls.codes = load_package()

    def setUp(self):
        self.data = deepcopy(self.package)
        self.scenario = self.data['demo_routes']
        self.segments = self.data['travel_times']['segments']
        self.pois = self.data['poi']['pois']

    def run_qa(self, demo=True):
        return validate(self.data, self.codes, demo=demo)

    def test_structural_only_does_not_calculate_simulated_routes(self):
        result = self.run_qa(demo=False)
        self.assertNotIn('simulation', result)
        self.assertEqual((result['actual_durations_known'], result['actual_purchased_fares_known']), (0, 0))
        self.assertEqual((result['poi_count'], result['indoor'], result['outdoor'], result['directed_segments']),
                         (12, 6, 6, 34))
        self.assertEqual(result['catalogued_not_selectable'], ['poi-dunhuang-art'])

    def test_golden_route_totals_and_rain(self):
        result = self.run_qa()['simulation']
        expected = {
            'r01': ('16:12', [2000] * 4, 8000, ['poi-waterwheel']),
            'r02': ('16:21', [400] * 4, 1600, []),
            'r03': ('16:57', [1501, 1500, 1500, 1500], 6001, []),
            'r04': ('16:05', [1000] * 4, 4000, []),
        }
        self.assertEqual(set(expected), {r['id'] for r in result['routes']})
        for row in result['routes']:
            with self.subTest(route=row['id']):
                proj = row['candidate_projection']
                self.assertEqual(row['status'], 'simulated')
                self.assertEqual(row['detector_status'], 'feasible')
                self.assertEqual((row['returned_at'][11:16], list(proj['cost_per_member'].values()),
                                  row['group_total_cents'], row['rain_conflicts']), expected[row['id']])
                from_ids = [c['id'] for c in row['charges'] if c['kind'] == 'transport']
                source = next(r for r in self.scenario['routes'] if r['id'] == row['id'])
                self.assertEqual(from_ids, source['segment_ids'])
                self.assertEqual(proj['nodes'][-1]['to_id'], self.scenario['campus_id'])
        charges = result['routes'][2]['charges']
        taxi = next(c for c in charges if c['id'] == 't08a')
        self.assertEqual(taxi['allocated_cents'], {'m01': 601, 'm02': 600, 'm03': 600, 'm04': 600})
        self.assertEqual(sum(taxi['allocated_cents'].values()), taxi['amount_cents'])

    def test_shared_remainder_does_not_depend_on_input_order(self):
        self.assertEqual(split_cost(2403, 'group_total', ['m04', 'm03', 'm02', 'm01']),
                         {'m01': 601, 'm02': 601, 'm03': 601, 'm04': 600})

    def test_budget_exactly_at_cap_passes_and_one_cent_under_fails(self):
        self.scenario['members'][0]['budget_cap_cents'] = 2000
        self.assertEqual(self.run_qa()['simulation']['routes'][0]['detector_status'], 'feasible')
        self.scenario['members'][0]['budget_cap_cents'] = 1999
        with self.assertRaisesRegex(DataError, 'R-BUD-01'):
            self.run_qa()

    def test_duplicate_poi_id(self):
        self.pois[1]['id'] = self.pois[0]['id']
        with self.assertRaisesRegex(DataError, 'duplicate ID'):
            self.run_qa()

    def test_nonexistent_endpoint(self):
        self.segments[0]['to_id'] = 'poi-does-not-exist'
        with self.assertRaisesRegex(DataError, 'invalid endpoint'):
            self.run_qa()

    def test_closed_poi_not_selectable(self):
        self.segments[0]['to_id'] = 'poi-dunhuang-art'
        with self.assertRaisesRegex(DataError, 'closed POI'):
            self.run_qa()

    def test_reverse_must_be_explicit(self):
        self.segments.pop(1)
        with self.assertRaisesRegex(DataError, 'missing reverse segment'):
            self.run_qa()

    def test_duplicate_edge_even_when_id_differs(self):
        self.segments.append(dict(self.segments[0], id='new-edge'))
        with self.assertRaisesRegex(DataError, 'duplicate directed segment'):
            self.run_qa()

    def test_return_is_required(self):
        self.scenario['routes'][0]['segment_ids'].pop()
        with self.assertRaisesRegex(DataError, 'return to the same campus'):
            self.run_qa()

    def test_return_late_even_when_transport_available(self):
        self.scenario['return_by'] = '2026-12-05T16:56:00+08:00'
        with self.assertRaisesRegex(DataError, 'late return'):
            self.run_qa()

    def test_repeated_segment_cannot_double_charge(self):
        self.scenario['routes'][0]['segment_ids'].append('t03a')
        with self.assertRaisesRegex(DataError, 'duplicate segment charge'):
            self.run_qa()

    def test_transit_departure_and_arrival_in_valid_window(self):
        self.segments[0]['demonstration']['valid_until'] = '2026-12-05T13:54:00+08:00'
        with self.assertRaisesRegex(DataError, 'outside simulated transport window'):
            self.run_qa()

    def test_regular_window_checked_against_weekday(self):
        library = next(p for p in self.pois if p['id'] == 'poi-library-east')
        library['opening']['weekdays'].remove(6)
        with self.assertRaisesRegex(DataError, 'closed on scenario weekday'):
            self.run_qa()

    def test_cutoff_is_exclusive(self):
        city_museum = next(p for p in self.pois if p['id'] == 'poi-lanzhou-museum')
        city_museum['demonstration']['opening']['admission_cutoff'] = '13:48'
        with self.assertRaisesRegex(DataError, 'at/after admission cutoff'):
            self.run_qa()

    def test_visit_must_end_before_or_at_closing(self):
        self.pois[0]['demonstration']['opening']['closes'] = '14:39'
        with self.assertRaisesRegex(DataError, 'outside opening window'):
            self.run_qa()

    def test_unknown_fare_and_fee_are_not_free(self):
        for key in ('transport', 'admission'):
            with self.subTest(key=key), self.assertRaisesRegex(DataError, 'unknown cost must be null'):
                self.data = deepcopy(self.package)
                if key == 'transport':
                    self.data['travel_times']['segments'][0]['fare']['amount_cents'] = 0
                else:
                    self.data['poi']['pois'][0]['admission']['amount_cents'] = 0
                self.run_qa()

    def test_missing_reserve_and_missing_fare_are_not_imputed(self):
        self.pois[0]['demonstration']['reserve_cents'] = None
        with self.assertRaisesRegex(DataError, 'poi-waterwheel: expected integer'):
            self.run_qa()
        self.pois[0]['demonstration']['reserve_cents'] = 1000
        self.segments[0]['demonstration']['fare_cents'] = None
        with self.assertRaisesRegex(DataError, 't01a: expected integer'):
            self.run_qa()

    def test_confirmation_scope_not_conflated_with_group_fare(self):
        self.segments[14]['demonstration']['fare_basis'] = 'per_person'
        with self.assertRaisesRegex(DataError, 'fare basis mismatch'):
            self.run_qa()

    def test_cross_version_and_dangling_source(self):
        self.data['travel_times']['data_version'] = 'old'
        with self.assertRaisesRegex(DataError, 'version mismatch'):
            self.run_qa()
        self.data['travel_times']['data_version'] = self.scenario['data_version']
        self.pois[0]['source_ids'] = ['unknown-ref']
        with self.assertRaisesRegex(DataError, 'invalid public source reference'):
            self.run_qa()


if __name__ == '__main__':
    unittest.main()
