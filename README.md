# UAMCoord

UAMCoord is a lightweight, minute-resolution discrete-event simulator for
coordinated urban air mobility (UAM) operations. It models passenger demand,
route queues, vertiport operations, eVTOL dispatch, flight, battery use,
charging, and fixed-horizon service metrics.

UAMCoord 是一个轻量级、分钟粒度的城市空中交通离散事件仿真器，覆盖乘客需求、
OD 排队、垂直起降场运行、eVTOL 调度与飞行、电量与充电，以及仿真终局指标。

## Scope

This repository is the simulation-focused public release. It includes:

- the UAM simulation engine and entity models;
- deterministic CSV demand generation;
- a greedy reference dispatch policy;
- a command-line simulation runner;
- a small example dataset and automated tests.

Training code, model checkpoints, experiment logs, TensorBoard files, large
datasets, and paper-specific analysis artifacts are intentionally excluded.

## Simulation flow

```mermaid
flowchart LR
    D[Passenger demand] --> Q[OD queues at vertiports]
    Q --> P[Dispatch policy]
    P --> E[eVTOL flight and energy state]
    E --> C[Arrival and charging]
    C --> P
    E --> M[Service and waiting metrics]
```

One call to `Scenario.step(action)` advances the clock by one minute. An action
maps each origin vertiport to a destination list, one destination per currently
dispatchable eVTOL:

```python
action = {
    "0": ["1", "1"],
    "2": ["4"],
}
```

## Quick start

UAMCoord requires Python 3.10 or newer and has no runtime third-party
dependencies.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .

uamcoord-generate \
  --output data/passengers.csv \
  --num-vertiports 5 \
  --total-demand 100 \
  --horizon 300 \
  --seed 42

uamcoord-sim \
  --demand data/passengers.csv \
  --num-vertiports 5 \
  --evtols-per-vertiport 2 \
  --max-time 450 \
  --demand-end 300 \
  --seed 42
```

Run the bundled example directly:

```bash
uamcoord-sim \
  --demand examples/passengers_small.csv \
  --num-vertiports 5 \
  --max-time 180 \
  --demand-end 30 \
  --enable-log
```

The command prints a JSON summary. With `--enable-log`, the event log is saved
to `outputs/scenario.log` by default.

## Use as a Python library

```python
from uamcoord import Scenario
from uamcoord.policies import GreedyDispatchPolicy

env = Scenario(
    max_time=180,
    passenger_generation_end_time=30,
    person_spawn_file="examples/passengers_small.csv",
    num_vertiports=5,
    num_evtols_per_vertiport=2,
)
state = env.reset(seed=42)
policy = GreedyDispatchPolicy()

while True:
    state, reward, terminated, truncated, info = env.step(policy.act(env))
    if terminated or truncated:
        break

print(info["passenger_final_summary"])
```

## Demand CSV schema

| Column | Type | Meaning | Example |
|---|---:|---|---|
| `id` | string | Unique passenger ID | `P12` |
| `arrival_time` | integer | Spawn minute | `24` |
| `origin` | string | Origin vertiport | `V0` |
| `destination` | string | Destination vertiport | `V4` |

Origin and destination must be different and must exist in the configured map.
Five- and seven-vertiport layouts are predefined; other sizes use a generated
ring layout.

## Model boundaries

This `0.1` release is intended for coordination and queueing experiments. It
uses straight-line routes, constant cruise speed, a one-minute time step, and a
simple battery/charging model. Airspace separation, weather, maintenance,
vertiport pad conflicts, and detailed ground-network assignment are outside the
current model. The included greedy policy is a runnable baseline, not an
optimized operational policy.

## Tests

```bash
python -m unittest discover -s tests -v
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
