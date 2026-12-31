"""Comprueba que un intervalo sin registros corta las dos medias por transporte."""
from pathlib import Path
from decimal import Decimal
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[3] / 'server'), *sys.path]):
    from api.history_gaps import separated_buckets


class HistoryGapTests(unittest.TestCase):
    def test_gap_preserves_real_values_and_breaks_both_sources(self):
        rows=[(0,0,1,0,0,None),(30,20,0,1,None,20),(180,30,1,0,30,None)]
        result=separated_buckets(rows,30)
        self.assertEqual(result,rows[:2]+[(60,None,0,0,None,None)]+rows[2:])
        self.assertEqual([row for row in result if row[1] is not None],rows)
    def test_empty_and_adjacent_buckets_do_not_add_observations(self):
        self.assertEqual(separated_buckets([],30),[])
        rows=[(0,1,1,0,1,None),(30,2,1,0,2,None)]
        self.assertEqual(separated_buckets(rows,30),rows)

    def test_sampling_cadence_is_not_the_one_second_query_resolution(self):
        rows = [(t, 25, 1, 0, 25, None) for t in (0, 11, 21, 33, 44, 55)]
        self.assertEqual(separated_buckets(rows, 1), rows)

    def test_real_interruption_still_breaks_the_one_hour_curve(self):
        times = (0, 11, 21, 33, 75, 86, 97)
        rows = [(t, 25, 1, 0, 25, None) for t in times]
        self.assertEqual(separated_buckets(rows, 1), rows[:4] + [(34, None, 0, 0, None, None)] + rows[4:])

    def test_sparse_two_point_series_does_not_infer_continuity(self):
        rows = [(0, 25, 1, 0, 25, None), (42, 26, 1, 0, 26, None)]
        self.assertEqual(separated_buckets(rows, 1), rows[:1] + [(1, None, 0, 0, None, None)] + rows[1:])

    def test_postgresql_numeric_timestamps_keep_the_regular_curve(self):
        rows = [(Decimal(t), 25, 1, 0, 25, None) for t in (0, 11, 21, 33, 44)]
        self.assertEqual(separated_buckets(rows, 1), rows)

    def test_postgresql_numeric_timestamps_still_break_real_gaps(self):
        rows = [(Decimal(t), 25, 1, 0, 25, None) for t in (0, 11, 21, 33, 75, 86, 97)]
        self.assertEqual(separated_buckets(rows, 1), rows[:4] + [(Decimal(34), None, 0, 0, None, None)] + rows[4:])

if __name__=='__main__':unittest.main()
