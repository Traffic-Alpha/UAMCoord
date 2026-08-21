"""Deterministic CSV demand generation for UAMCoord examples and experiments."""

from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path
from typing import Iterable


def _allocate(total: int, weights: Iterable[float]) -> list[int]:
    values = list(weights)
    raw = [total * weight / sum(values) for weight in values]
    counts = [int(value) for value in raw]
    for index in sorted(
        range(len(raw)), key=lambda i: raw[i] - counts[i], reverse=True
    )[: total - sum(counts)]:
        counts[index] += 1
    return counts


def generate_passengers(
    *,
    num_vertiports: int = 5,
    total_demand: int = 100,
    horizon: int = 300,
    seed: int = 42,
) -> list[dict[str, object]]:
    """Generate commuting-style origin/destination demand.

    The last vertiport acts as a central business district: morning demand
    tends to flow inward and evening demand tends to flow outward.
    """
    if num_vertiports < 2:
        raise ValueError("num_vertiports must be at least 2")
    if total_demand < 0:
        raise ValueError("total_demand must be non-negative")
    if horizon < 3:
        raise ValueError("horizon must be at least 3 minutes")

    rng = random.Random(seed)
    vertiports = [f"V{i}" for i in range(num_vertiports)]
    center = vertiports[-1]
    outer = vertiports[:-1]
    boundaries = [0, horizon // 3, (2 * horizon) // 3, horizon]
    segment_counts = _allocate(total_demand, [0.4, 0.2, 0.4])
    passengers: list[dict[str, object]] = []

    for segment, count in enumerate(segment_counts):
        start, stop = boundaries[segment], boundaries[segment + 1]
        for _ in range(count):
            if segment == 0:
                origin = rng.choice(outer)
                destination = center if rng.random() < 0.7 else rng.choice(
                    [v for v in vertiports if v != origin]
                )
            elif segment == 2:
                origin = center if rng.random() < 0.7 else rng.choice(vertiports)
                destination = rng.choice([v for v in outer if v != origin])
            else:
                origin = rng.choice(vertiports)
                destination = rng.choice([v for v in vertiports if v != origin])

            passengers.append(
                {
                    "id": "",  # Assigned after chronological sorting.
                    "arrival_time": rng.randrange(start, stop),
                    "origin": origin,
                    "destination": destination,
                }
            )

    passengers.sort(
        key=lambda row: (int(row["arrival_time"]), str(row["origin"]), str(row["destination"]))
    )
    for index, passenger in enumerate(passengers):
        passenger["id"] = f"P{index}"
    return passengers


def write_csv(passengers: Iterable[dict[str, object]], output: str | Path) -> Path:
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["id", "arrival_time", "origin", "destination"]
        )
        writer.writeheader()
        writer.writerows(passengers)
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate UAMCoord passenger demand")
    parser.add_argument("--output", default="data/passengers.csv")
    parser.add_argument("--num-vertiports", type=int, default=5)
    parser.add_argument("--total-demand", type=int, default=100)
    parser.add_argument("--horizon", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    rows = generate_passengers(
        num_vertiports=args.num_vertiports,
        total_demand=args.total_demand,
        horizon=args.horizon,
        seed=args.seed,
    )
    output = write_csv(rows, args.output)
    print(f"Generated {len(rows)} passengers at {output}")


if __name__ == "__main__":
    main()
