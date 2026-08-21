"""Command-line runner for the UAMCoord simulation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from uamcoord.policies import GreedyDispatchPolicy
from uamcoord.scenario import Scenario


def run_simulation(args: argparse.Namespace) -> dict[str, float]:
    log_path = Path(args.log)
    if args.enable_log:
        log_path.parent.mkdir(parents=True, exist_ok=True)

    env = Scenario(
        max_time=args.max_time,
        passenger_generation_end_time=args.demand_end,
        person_spawn_file=args.demand,
        num_evtols_per_vertiport=args.evtols_per_vertiport,
        num_vertiports=args.num_vertiports,
        enable_logger=args.enable_log,
        log_file=log_path,
        waiting_reward_mode=args.waiting_reward,
    )
    env.reset(seed=args.seed)
    policy = GreedyDispatchPolicy()

    info: dict = {}
    while True:
        action = policy.act(env)
        _, _, terminated, truncated, info = env.step(action)
        if terminated or truncated:
            break

    return info.get("passenger_final_summary", env.get_passenger_final_summary())


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a UAMCoord simulation")
    parser.add_argument("--demand", required=True, help="Passenger-demand CSV")
    parser.add_argument("--num-vertiports", type=int, default=5)
    parser.add_argument("--evtols-per-vertiport", type=int, default=2)
    parser.add_argument("--max-time", type=int, default=450)
    parser.add_argument("--demand-end", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--waiting-reward", choices=["mean_wait", "queue_length"], default="queue_length"
    )
    parser.add_argument("--enable-log", action="store_true")
    parser.add_argument("--log", default="outputs/scenario.log")
    args = parser.parse_args()

    summary = run_simulation(args)
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
