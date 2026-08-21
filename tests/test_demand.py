import csv
import tempfile
import unittest
from pathlib import Path

from uamcoord.demand import generate_passengers, write_csv


class DemandTests(unittest.TestCase):
    def test_generation_is_deterministic_and_valid(self):
        first = generate_passengers(
            num_vertiports=5, total_demand=37, horizon=90, seed=11
        )
        second = generate_passengers(
            num_vertiports=5, total_demand=37, horizon=90, seed=11
        )

        self.assertEqual(first, second)
        self.assertEqual(len(first), 37)
        self.assertEqual(len({row["id"] for row in first}), 37)
        self.assertTrue(all(row["origin"] != row["destination"] for row in first))
        self.assertEqual(
            [row["arrival_time"] for row in first],
            sorted(row["arrival_time"] for row in first),
        )

    def test_csv_round_trip_schema(self):
        rows = generate_passengers(
            num_vertiports=3, total_demand=8, horizon=30, seed=2
        )
        with tempfile.TemporaryDirectory() as directory:
            output = write_csv(rows, Path(directory) / "demand.csv")
            with output.open(newline="", encoding="utf-8") as handle:
                loaded = list(csv.DictReader(handle))

        self.assertEqual(len(loaded), 8)
        self.assertEqual(
            list(loaded[0]), ["id", "arrival_time", "origin", "destination"]
        )


if __name__ == "__main__":
    unittest.main()
