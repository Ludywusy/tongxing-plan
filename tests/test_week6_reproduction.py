"""Rebuild fixed week-six evidence without changing tracked fixtures."""

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from reproduction.week6 import build_node_route_map as mapping
from reproduction.week6 import (
    check_change_impact,
    check_transport_counterexamples,
    check_week6_recompute,
    export_week4_candidates,
)


class WeekSixReproductionTests(unittest.TestCase):
    def test_five_generated_files_match_committed_evidence(self):
        producers = (
            (export_week4_candidates, "OUTPUT"),
            (mapping, "OUTPUT_FILE"),
            (check_change_impact, "OUT"),
            (check_transport_counterexamples, "OUTPUT_FILE"),
            (check_week6_recompute, "OUT"),
        )
        with TemporaryDirectory() as folder:
            for module, output in producers:
                source = module.ROOT / getattr(module, output)
                target = Path(folder).resolve() / source.name
                with self.subTest(file=source.name), patch.object(module, output, str(target)):
                    stream = io.StringIO()
                    with redirect_stdout(stream):
                        self.assertEqual(module.main(), 0, stream.getvalue())
                    self.assertEqual(target.read_bytes(), source.read_bytes())

    def test_transit_requires_both_ids_even_when_label_matches(self):
        for field in ("from_id", "to_id"):
            with self.subTest(field=field):
                self.assert_bad_id(0, field)

    def test_activity_requires_place_id_even_when_label_matches(self):
        self.assert_bad_id(1, "place_id")

    def assert_bad_id(self, index, field):
        names, _ = mapping.poi_index()
        segments = mapping.segment_index()
        for missing in (True, False):
            snapshot = mapping.load_json(mapping.SNAPSHOT_FILE)
            node = snapshot["candidates"][0]["nodes"][index]
            if missing:
                del node[field]
            else:
                node[field] = next(value for value in names.values() if value != node[field])
            with self.subTest(missing=missing), patch.object(mapping, "load_json", return_value=snapshot):
                _, failures = mapping.build_candidate_maps(names, segments)
                self.assertTrue(any(node["node_id"] in error and "ID" in error for error in failures))
