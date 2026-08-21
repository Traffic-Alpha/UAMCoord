import tempfile
import unittest
from pathlib import Path

from uamcoord.demand import generate_passengers, write_csv
from uamcoord.policies import GreedyDispatchPolicy
from uamcoord.scenario import Scenario


def run_episode(demand_path: Path, seed: int = 17):
    env = Scenario(
        max_time=180,
        passenger_generation_end_time=30,
        person_spawn_file=str(demand_path),
        num_evtols_per_vertiport=2,
        num_vertiports=5,
        waiting_reward_mode="queue_length",
    )
    state = env.reset(seed=seed)
    policy = GreedyDispatchPolicy()
    info = {}

    while True:
        state, reward, terminated, truncated, info = env.step(policy.act(env))
        if terminated or truncated:
            break

    return env, state, reward, info["passenger_final_summary"]


class ScenarioTests(unittest.TestCase):
    def test_configured_fleet_size_and_episode_invariants(self):
        rows = generate_passengers(
            num_vertiports=5, total_demand=30, horizon=30, seed=5
        )
        with tempfile.TemporaryDirectory() as directory:
            path = write_csv(rows, Path(directory) / "demand.csv")
            env, state, reward, summary = run_episode(path)

        self.assertEqual(len(env._all_evtols), 10)
        self.assertEqual(int(summary["total"]), 30)
        self.assertEqual(
            int(summary["finished"] + summary["backlog"] + summary["abandoned"]),
            30,
        )
        self.assertGreater(summary["finished"], 0)
        self.assertGreaterEqual(summary["mean_wait_uam_all"], 0)
        self.assertEqual(state["time"], 180)
        self.assertIsInstance(reward, float)

    def test_seed_reproduces_summary(self):
        rows = generate_passengers(
            num_vertiports=5, total_demand=20, horizon=30, seed=9
        )
        with tempfile.TemporaryDirectory() as directory:
            path = write_csv(rows, Path(directory) / "demand.csv")
            first = run_episode(path, seed=23)[3]
            second = run_episode(path, seed=23)[3]

        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
