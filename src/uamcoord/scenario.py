"""Minute-resolution discrete-event simulation for UAM operations."""

import random
import logging
import math
import copy
from pathlib import Path
from typing import Dict, List, Any, Optional
from collections import Counter


from uamcoord.person.person_builder import PersonBuilder
from uamcoord.vehicle.vehicle_builder import VehicleBuilder
from uamcoord.vertiport.vertiport_builder import VertiportBuilder
from uamcoord.evtol.evtol_builder import eVTOLBuilder
from uamcoord.evtol.evtol import eVTOL
from uamcoord.evtol.vehicle_state import VehicleState
from uamcoord.map.map import Map

logger = logging.getLogger("UAM_SCENARIO")
logger.addHandler(logging.NullHandler())




class Scenario:
    """
    Pure simulation environment for UAM + ground transport.
    - Each step = 1 min simulation
    - Dispatch actions select a destination for each available eVTOL.
    - Passenger demand is loaded from a documented CSV schema.
    """

    FULL_BATTERY_EPS = 1e-6

    def __init__(
        self,
        max_time: int = 450,
        passenger_generation_end_time: int = 300,
        person_spawn_file: Optional[str] = None,
        num_evtols_per_vertiport: int = 2,
        num_vertiports: int = 5,
        enable_logger: bool = False,
        log_file: Optional[str] = None,
        passenger_log_mode: str = "delta_active",
        use_economic_reward: bool = False,
        max_wait_uam_time: Optional[int] = None,
        served_passenger_reward: float = 0.0,
        abandoned_passenger_penalty: float = 0.0,
        waiting_time_penalty_per_minute: float = 0.0,
        flight_base_cost: float = 0.0,
        flight_cost_per_km: float = 0.0,
        waiting_reward_mode: str = "mean_wait",
        compact_step_state: bool = False,
        sync_aggregate_waiting_state: bool = True,
    ):
        if max_time <= 0:
            raise ValueError("max_time must be positive")
        if num_evtols_per_vertiport < 0:
            raise ValueError("num_evtols_per_vertiport must be non-negative")
        self.max_time = max_time
        self.passenger_generation_end_time = passenger_generation_end_time # 乘客生成截止时间
        self.time = 0
        self.map = Map(num_vertiports=num_vertiports)
        self.num_vertiports = int(self.map.vertiport_station_num)
        self._rng = random.Random()

        self.person_spawn_file = person_spawn_file

        # Builders
        self.persons = PersonBuilder(map=self.map, spawn_file=self.person_spawn_file)
        self.vehicles = VehicleBuilder(map=self.map, rng=self._rng)
        self.vertiports = VertiportBuilder(
            num_evtols_per_vertiport=num_evtols_per_vertiport,
            map_obj=self.map,
        )
        self.eVTOL_last_id = 0
        total_evtols = sum(
                        len(v) for v in self.vertiports.evtols_at_vertiport.values()
                            )
        self.eVTOL_last_id  += total_evtols
        self._all_evtols: Dict[str, eVTOL] = {}  # Scenario 全局 EVTOL 管理

        self.allowed_lines_by_RL: Dict[str, List[str]] = {}

        self.evtols = eVTOLBuilder(
            vertiport_ids=[str(i) for i in range(self.vertiports.vertiport_num)]
        )

                # 记录每个乘客的行程记录
        # 格式: { person_id: [ {"mode":"GROUND|UAM", "start_time":t0, "end_time":t1, "from":vid1, "to":vid2}, ... ] }
        self.person_travel_records: Dict[str, List[Dict[str, Any]]] = {}


        # List of passenger IDs waiting for RL decision
        #self.waiting_decisions: List[str] = []

        # Finished passengers
        self.finished_ids: List[str] = []
        self._finished_id_set = set()

        self.enable_logger = enable_logger
        self.log_file = str(log_file) if log_file else "scenario_passenger.log"
        self.use_economic_reward = bool(use_economic_reward)
        self.max_wait_uam_time = None if max_wait_uam_time in (None, "", 0) else int(max_wait_uam_time)
        if self.max_wait_uam_time is not None and self.max_wait_uam_time < 0:
            self.max_wait_uam_time = None
        self.served_passenger_reward = float(served_passenger_reward)
        self.abandoned_passenger_penalty = float(abandoned_passenger_penalty)
        self.waiting_time_penalty_per_minute = float(waiting_time_penalty_per_minute)
        self.flight_base_cost = float(flight_base_cost)
        self.flight_cost_per_km = float(flight_cost_per_km)
        self.waiting_reward_mode = str(waiting_reward_mode).strip().lower()
        if self.waiting_reward_mode not in {"mean_wait", "queue_length"}:
            raise ValueError(
                "waiting_reward_mode must be 'mean_wait' or 'queue_length', "
                f"got {waiting_reward_mode!r}."
            )
        self.compact_step_state = bool(compact_step_state)
        self.sync_aggregate_waiting_state = bool(sync_aggregate_waiting_state)
        self._step_reward_components: Dict[str, float] = {}
        self._episode_reward_components: Dict[str, float] = {}
        # passenger log mode: full | delta | delta_active
        self.passenger_log_mode = str(passenger_log_mode).strip().lower()
        if self.passenger_log_mode not in {"full", "delta", "delta_active"}:
            self.passenger_log_mode = "delta_active"
        self._last_logged_passenger_snapshot: Dict[str, tuple] = {}
        self._final_passenger_summary_logged = False
        if self.enable_logger:
            # Important: Scenario logger is module-global. We must restore INFO when enabled,
            # otherwise a previous silent run (CRITICAL) will suppress all later logs.
            logger.setLevel(logging.INFO)
            self._attach_file_handler(self.log_file)
        else:
            logger.setLevel(logging.CRITICAL)  # 只打印严重错误，屏蔽 info/debug

    def _empty_reward_components(self) -> Dict[str, float]:
        return {
            "departures": 0.0,
            "flight_distance_km": 0.0,
            "boarded_passengers": 0.0,
            "served_passengers": 0.0,
            "abandoned_passengers": 0.0,
            "passenger_revenue": 0.0,
            "flight_operating_cost": 0.0,
            "abandonment_penalty": 0.0,
            "waiting_penalty": 0.0,
            "waiting_objective_cost": 0.0,
            "net_reward": 0.0,
        }

    def _reset_reward_accounting(self) -> None:
        self._step_reward_components = self._empty_reward_components()
        self._episode_reward_components = self._empty_reward_components()

    def _finalize_step_reward_components(self) -> None:
        for key, value in self._step_reward_components.items():
            self._episode_reward_components[key] = self._episode_reward_components.get(key, 0.0) + float(value)

    def _mark_passenger_abandoned(self, person, waited_time: int) -> None:
        person.state = "abandoned"
        person.sub_state = "left_due_to_wait"
        person.abandon_time = self.time
        person.finish_time = self.time
        person.time_stats["wait_uam"] = max(float(person.time_stats.get("wait_uam", 0.0)), float(waited_time))
        person.time_stats["fly"] = 0.0
        person.completion_status = "abandoned"

    def _handle_wait_time_abandonment(self) -> list[str]:
        if self.max_wait_uam_time is None:
            return []

        abandoned_ids: list[str] = []
        for pid, person in self.persons.persons.items():
            if person.state != "waiting" or person.sub_state != "wait_uam" or person.assign_time is None:
                continue

            waited_time = max(0, self.time - person.assign_time)
            if waited_time <= self.max_wait_uam_time:
                continue

            origin = str(person.origin_vertiport_id)
            dest = str(person.destination_vertiport_id)
            vertiport = self.vertiports.vertiport_list.get(origin)
            if vertiport is not None:
                queue = list(vertiport.person_queue.get(dest, []))
                if pid in queue:
                    queue.remove(pid)
                    vertiport.person_queue[dest] = queue
                    vertiport.wait_person_by_line[dest] = max(0, vertiport.wait_person_by_line.get(dest, 0) - 1)
                    vertiport.wait_person = max(0, vertiport.wait_person - 1)
                if pid in vertiport.person_list:
                    vertiport.person_list.remove(pid)

            self._mark_passenger_abandoned(person, waited_time)
            abandoned_ids.append(pid)

            self._step_reward_components["abandoned_passengers"] += 1.0
            self._step_reward_components["abandonment_penalty"] += self.abandoned_passenger_penalty

            logger.info(
                "[PASSENGER_ABANDON] "
                f"pid={pid} origin={origin} dest={dest} time={self.time} waited={waited_time}"
            )

        return abandoned_ids

    def _compute_reward(self, waiting_times: List[int], waiting_count: Optional[int] = None) -> float:
        if not self.use_economic_reward:
            if self.waiting_reward_mode == "queue_length":
                # The integral of the number of passengers waiting at each
                # minute equals total UAM waiting time.  With no abandonment,
                # maximizing this reward is therefore directly aligned with
                # the reported final mean wait, unlike a mean-age reward that
                # gives each simulation minute equal weight regardless of
                # queue size.
                objective_cost = float(len(waiting_times) if waiting_count is None else waiting_count)
            else:
                objective_cost = float(sum(waiting_times) / len(waiting_times)) if waiting_times else 0.0
            reward = -objective_cost
            self._step_reward_components["waiting_objective_cost"] = objective_cost
            self._step_reward_components["net_reward"] = float(reward)
            return float(reward)

        waiting_penalty = self.waiting_time_penalty_per_minute * (
            float(sum(waiting_times) / len(waiting_times)) if waiting_times else 0.0
        )
        self._step_reward_components["waiting_penalty"] = float(waiting_penalty)
        reward = (
            float(self._step_reward_components.get("passenger_revenue", 0.0))
            - float(self._step_reward_components.get("flight_operating_cost", 0.0))
            - float(self._step_reward_components.get("abandonment_penalty", 0.0))
            - float(waiting_penalty)
        )
        self._step_reward_components["net_reward"] = float(reward)
        return float(reward)

    def _attach_file_handler(self, log_file: str) -> None:
        target = str(Path(log_file).resolve())
        # Avoid duplicate file handlers and support switching log targets between runs.
        for h in list(logger.handlers):
            if isinstance(h, logging.FileHandler):
                existing = str(Path(h.baseFilename).resolve())
                if existing == target:
                    return
                logger.removeHandler(h)
                h.close()

        file_handler = logging.FileHandler(target, mode="w")
        file_handler.setFormatter(logging.Formatter("[SCENARIO_PASSENGER] %(message)s"))
        logger.addHandler(file_handler)

    # =========================
    # Gym API
    # =========================
    def reset(self, seed: Optional[int] = None):
        """Reset the simulation and optionally seed its stochastic state."""
        if seed is not None:
            self._rng.seed(seed)

        self.time = 0
        self.persons.reset()
        self.person_travel_records.clear()
        for pid in self.persons.persons.keys():
            if pid not in self.person_travel_records:
                self.person_travel_records[pid] = []

        self.vehicles.reset()
        self.vertiports.reset()
        self.evtols.reset()

        self._all_evtols.clear()
        self.eVTOL_last_id = 0

        #self.waiting_decisions.clear()
        self.finished_ids.clear()
        self._finished_id_set = set()
        self._last_logged_passenger_snapshot.clear()
        self._final_passenger_summary_logged = False
        self._reset_reward_accounting()


        # 关键：t=0 时先补满机场容量
        self._maintain_evtol_capacity()

        logger.info("event = reset init_evtols_completed")

        return self._step_state()

    def _is_evtol_fully_charged(self, evtol) -> bool:
        capacity = float(getattr(evtol.spec, "battery_capacity_kwh", 0.0))
        battery = float(getattr(evtol, "battery_kwh", capacity * float(getattr(evtol, "battery_pct", 0.0))))
        if capacity <= 0.0:
            return float(getattr(evtol, "battery_pct", 0.0)) >= 1.0 - self.FULL_BATTERY_EPS
        return battery >= capacity - max(self.FULL_BATTERY_EPS, capacity * self.FULL_BATTERY_EPS)

    def _is_executable_evtol(self, evtol) -> bool:
        return evtol.state == VehicleState.IDLE and self._is_evtol_fully_charged(evtol)

    def get_dispatchable_evtols(self, vertiport_id: str):
        """Return fully charged, idle eVTOLs at a vertiport in action order."""
        origin = str(vertiport_id)
        return [
            evtol
            for evtol in self._all_evtols.values()
            if str(evtol.current_vertiport_id) == origin and self._is_executable_evtol(evtol)
        ]


    def step(self, action=None):
        """
        One step = 1 minute simulation
        Passenger states are ONLY updated here.
        """

        logger.info(f"===== STEP {self.time} START =====")

        # =========================================================
        # 1. Spawn passengers and register into vertiports
        # =========================================================

        new_persons = []
        self._step_reward_components = self._empty_reward_components()

        if self.time <= self.passenger_generation_end_time:
            new_persons = self.persons.spawn(self.time)

        for pid in new_persons:
            # 初始化 travel record
            if pid not in self.person_travel_records:
                self.person_travel_records[pid] = []

            self.person_travel_records[pid].append({
                    "mode": "UAM",
                    "start_time": self.time,
                    "end_time": None,
                    "from": self.persons.persons[pid].origin_vertiport_id,
                    "to": self.persons.persons[pid].destination_vertiport_id,
                })

            # 直接进入 vertiport 系统
            self.assign_passenger_to_vertiport(pid)

            logger.info(
                "[PASSENGER_SPAWN] "
                f"pid={pid} "
                f"time={self.time}"
            )

        self._handle_wait_time_abandonment()

        # 1️⃣ 处理 RL action: 按 vertiport 分配 EVTOL 起飞目标
        self.allowed_lines_by_RL.clear()

        if action is not None:
            # action: { vertiport_id: [dest0, dest1, dest2] }
            for vertiport_id, dest_list in action.items():
                # 获取该 vertiport 所有 EVTOL
                evtols_here = [
                    ev for ev in self._all_evtols.values()
                    if str(ev.current_vertiport_id) == str(vertiport_id) and self._is_executable_evtol(ev)
                ]
                # 遍历每个 EVTOL 的决策
                # 从确定的 vertiport 中进行 eVTOL 的遍历，而不是遍历全部的 eVTOL
                for i, evtol in enumerate(evtols_here):
                    if i >= len(dest_list):
                        break  # 多余 EVTOL 不处理
                    dest = str(dest_list[i])
                    # 如果目标等于自己，则不起飞
                    if dest == str(vertiport_id):
                        continue
                    line_key = f"{vertiport_id}-{dest}"
                    # 分配允许航线
                    self.allowed_lines_by_RL.setdefault(line_key, []).append(evtol.id)

        if self.allowed_lines_by_RL:

            for evtol_id in self._all_evtols.keys():

                self.handle_evtol_departure_decision(evtol_id)

            self._handle_evtol_departures()

        arrived_events = self._handle_evtol_arrivals()


        for evtol_id, passenger_ids, vertiport_id in arrived_events:
            for pid in passenger_ids:
                logger.info(
                    f"[ARRIVAL] pid={pid} "
                    f"by_evtol={evtol_id} "
                    f"at_vertiport={vertiport_id} "
                    f"time={self.time}"
                )


        self.vertiports.update_objects_state(self.time) #现在是 vertiport 中进行维护
        self.evtols.update_objects_state(self.time)

        # =========================
        # 5. 日志（此时状态已稳定）
        # =========================
        if self.enable_logger:
            self._log_passenger_step()


        # =========================
        # 6. Reward
        # =========================
        # Normal reward:
        # reward = - (average waiting time of passengers currently waiting for UAM)
        waiting_times = []
        waiting_count = None
        if not self.use_economic_reward and self.waiting_reward_mode == "queue_length":
            waiting_count = sum(
                len(queue)
                for vertiport in self.vertiports.vertiport_list.values()
                for queue in vertiport.person_queue.values()
            )
        else:
            for person in self.persons.persons.values():
                if person.assign_time is None:
                    continue
                if person.state == "waiting" and person.sub_state == "wait_uam":
                    waiting_times.append(max(0, self.time - person.assign_time))

        reward = self._compute_reward(waiting_times, waiting_count=waiting_count)


        terminated = False

        info: Dict[str, Any] = {}
        self._finalize_step_reward_components()
        info["reward_components"] = copy.deepcopy(self._step_reward_components)

        if self.enable_logger:
            self._log_all_evtols()


        logger.info(f"[STEP END] time={self.time} reward={reward}")

        self.time += 1
        truncated = self.time >= self.max_time

        if truncated:
            summary = self._compute_passenger_final_summary()
            info["passenger_final_summary"] = summary
            if self.enable_logger and not self._final_passenger_summary_logged:
                self._log_passenger_final_summary(summary)
                self._final_passenger_summary_logged = True

        return self._step_state(), reward, terminated, truncated, info

    def _log_passenger_step(self) -> None:
        if not self.enable_logger:
            return

        state_counter = Counter()
        changed_count = 0
        for pid, person in self.persons.persons.items():
            records = self.person_travel_records.get(pid, [])
            last = records[-1] if records else {}
            stats = person.time_stats
            state_counter[person.state] += 1

            snapshot = (
                person.state,
                person.sub_state,
                last.get("from"),
                last.get("to"),
                last.get("start_time"),
                last.get("end_time"),
                stats["to_vertiport"],
                stats["wait_uam"],
                stats["fly"],
            )
            prev = self._last_logged_passenger_snapshot.get(pid)
            if person.state in ("finished", "removed"):
                self._last_logged_passenger_snapshot.pop(pid, None)
                continue

            should_log = self.passenger_log_mode == "full" or prev != snapshot
            if should_log:
                logger.info(
                    f"[Passenger] id={pid} time={self.time} "
                    f"state={person.state} sub_state={person.sub_state} "
                    f"from={last.get('from')} to={last.get('to')} "
                    f"start={last.get('start_time')} end={last.get('end_time')}"
                )
                logger.info(
                    "[PASSENGER_STATS] "
                    f"pid={pid} to_vertiport_time={stats['to_vertiport']} "
                    f"wait_uam_time={stats['wait_uam']} fly_time={stats['fly']} "
                    f"total={sum(stats.values())}"
                )
                changed_count += 1
            self._last_logged_passenger_snapshot[pid] = snapshot

        logger.info(
            "[PASSENGER_STEP_SUMMARY] "
            f"time={self.time} total={len(self.persons.persons)} changed={changed_count} "
            f"new={state_counter.get('new', 0)} "
            f"waiting={state_counter.get('waiting', 0)} "
            f"in_flight={state_counter.get('in_flight', 0)} "
            f"finished={state_counter.get('finished', 0)} "
            f"abandoned={state_counter.get('abandoned', 0)} "
            f"removed={state_counter.get('removed', 0)}"
        )


    # =========================
    # RL Decision Interface
    # =========================

    def assign_passenger_to_vertiport(self, person_id: str):

        person = self.persons.persons[person_id]
        from_v = person.origin_vertiport_id
        to_v = person.destination_vertiport_id
        person.state = "waiting"
        person.sub_state = "wait_uam"
        person.assign_time = self.time
        if self.sync_aggregate_waiting_state:
            self.vertiports.vertiport_list[str(from_v)].add_new_passenger(
                person_id,
                dest_vertiport_id=str(to_v),
            )
        else:
            # Preserve the legacy aggregate-state behavior for old checkpoints.
            self.vertiports.add_new_passenger(
                person_id,
                vertiport_id=from_v,
                dest_vertiport_id=to_v,
            )

        logger.info(f"[PASSENGER_WAIT] pid={person_id}  at_vertiport={from_v} dest={to_v} time={self.time}")


    # =========================
    # Observation Interfaces
    # =========================
    def _step_state(self) -> Dict[str, Any]:
        if self.compact_step_state:
            return {"time": self.time}
        return self.get_state()

    def get_state(self) -> Dict[str, Any]:
        return {
            "time": self.time,
            "persons": self.persons.get_state(),
            "vehicles": self.vehicles.get_state(),
            "vertiports": self.vertiports.get_state(),
            "evtols": self.evtols.get_state(),
            # Backward-compatible key for old policies/wrappers.
            "waiting_decisions": self.persons.get_waiting_decisions(),
        }

    def get_person_obs(self, person_id: str) -> Dict[str, Any]:
        return {
            "time": self.time,
            "person": self.persons.persons[person_id].get_observation(),
            "vertiports": self.vertiports.get_state(),
            "evtols": self.evtols.get_state(),
        }


    # 不再进行 _maintain_evtol_capacity eVTOL 数量维持恒定

    def _maintain_evtol_capacity(self):

        for vertiport_id, vertiport in self.vertiports.vertiport_list.items():
            # 当前空闲或充电状态的 EVTOL
            current_evtols = [
                ev for ev in self._all_evtols.values()
                if ev.current_vertiport_id == vertiport_id
                and ev.state.name in ["IDLE", "CHARGING"]
            ]
            capacity = self.vertiports.vertiport_evtol_capacity.get(vertiport_id, 1)
            num_to_spawn = capacity - len(current_evtols)
                # 🔹 日志：容量检查
            logger.info(
                "[SCENARIO_EVTOL] event=capacity_check "
                f"time={self.time} vertiport={vertiport_id} "
                f"capacity={capacity} current={len(current_evtols)} need_spawn={num_to_spawn}"
            )

            for _ in range(num_to_spawn):
                evtol_id = f"eVTOL-{self.eVTOL_last_id}"
                self.eVTOL_last_id  = self.eVTOL_last_id + 1
                self._spawn_landing_evtol(evtol_id, vertiport_id)

        # 处理 eVTOL 是否可以起飞
    def handle_evtol_departure_decision(self, evtol_id: str):

        evtol = self._all_evtols[evtol_id]

        if evtol.state != VehicleState.IDLE:
            return False

        vertiport_id = evtol.current_vertiport_id
        vertiport = self.vertiports.vertiport_list[vertiport_id]

        for line, allowed_evtols in self.allowed_lines_by_RL.items():

            origin, dest = line.split("-")

            if origin != vertiport_id:
                continue

            # 关键限制：只有 RL 指定的 EVTOL 才能飞
            if evtol_id not in allowed_evtols:
                continue

            if not self._is_executable_evtol(evtol):
                logger.info(
                    "[EVTOL_DEPARTURE_BLOCKED] "
                    f"evtol={evtol_id} from_vertiport={vertiport_id} to_vertiport={dest} "
                    f"reason=not_executable battery={evtol.battery_pct:.3f} time={self.time}"
                )
                return False

            distance_km = self.get_distance(
                self.vertiports.vertiport_list[vertiport_id].vertiport_position,
                self.vertiports.vertiport_list[dest].vertiport_position
            )

            queue = vertiport.person_queue.get(dest, [])

            passenger_ids = queue[:evtol.spec.capacity]

            if passenger_ids:

                vertiport.wait_person_by_line[dest] = max(
                    0,
                    vertiport.wait_person_by_line.get(dest, 0) - len(passenger_ids)
                )

            vertiport.person_queue[dest] = queue[len(passenger_ids):]

            vertiport.wait_person -= len(passenger_ids)
            vertiport.leave_person += len(passenger_ids)
            # Keep the aggregate waiting list consistent with the per-route
            # queues.  ObservationEncoder uses ``person_list`` as the current
            # waiting count, so leaving boarded passengers here makes the
            # observation report a monotonically growing queue even after the
            # passengers have departed.
            if passenger_ids:
                boarded_ids = set(passenger_ids)
                vertiport.person_list = [
                    pid for pid in vertiport.person_list if pid not in boarded_ids
                ]

            evtol.start_flight(
                dest_vertiport_id = dest,
                dest_position = self.vertiports.vertiport_list[dest].vertiport_position,
                distance_km = distance_km,
                passenger_ids=passenger_ids
            )
            self._step_reward_components["departures"] += 1.0
            self._step_reward_components["flight_distance_km"] += float(distance_km)
            self._step_reward_components["boarded_passengers"] += float(len(passenger_ids))
            self._step_reward_components["flight_operating_cost"] += (
                self.flight_base_cost + self.flight_cost_per_km * float(distance_km)
            )

            if evtol in self.vertiports.evtols_at_vertiport[vertiport_id]:

                self.vertiports.evtols_at_vertiport[vertiport_id].remove(evtol)

            logger.info(
                f"[EVTOL_DEPARTURE_DECISION] evtol={evtol_id} "
                f"from_vertiport={vertiport_id} to_vertiport={dest} "
                f"evtol battery ={evtol.battery_pct}"
                f"passengers={passenger_ids} time={self.time}"
            )

            return True



        return False

    # 处理 EVTOL 起飞后乘客状态更新
    def _handle_evtol_departures(self):

        for evtol in self._all_evtols.values():

            if evtol.state == VehicleState.FLYING and not getattr(evtol, "boarding_done", False):


                evtol.boarding_done = True #乘客登机完成

                for pid in evtol.passenger_ids:
                    person = self.persons.persons[pid]
                    wait_time = max(0, self.time - person.assign_time)
                    person.time_stats["wait_uam"] += wait_time
                    person.fly_start_time = self.time
                    person.state = "in_flight"
                    person.sub_state = "fly" # 检查乘客的上一时刻的状态 # 乘客状态的更新需要在代码中进行完善

                    logger.info(
                        "[PASSENGER_BOARD_EVTOL] "
                        f"pid={pid} evtol={evtol.id} time={self.time}"
                    )


    def _handle_evtol_arrivals(self):
        """
        Handle eVTOL arrival events:
        - Passenger finish immediately
        - EVTOL enters battery replacement queue (arrival_wait_timer)
        - After waiting, EVTOL can re-enter vertiport capacity
        """
        arrived_events = []

        for evtol in self._all_evtols.values():
            if not getattr(evtol, "just_arrived", False):
                continue

            evtol_id = evtol.id
            dest_vertiport = evtol.current_vertiport_id
            passenger_ids = list(evtol.passenger_ids)


            # 1️⃣ Passenger 到达
            for pid in passenger_ids:
                person = self.persons.persons[pid]
                person.state = "finished"
                person.sub_state = "arrived"
                fly_time = self.time - person.fly_start_time
                person.time_stats["fly"] = fly_time
                person.arrival_time = self.time
                person.finish_time = self.time
                person.completion_status = "served"
                records = self.person_travel_records.get(pid, [])
                if records:
                    records[-1]["end_time"] = self.time

                if pid not in self._finished_id_set:
                    self.finished_ids.append(pid)
                    self._finished_id_set.add(pid)
                self._step_reward_components["served_passengers"] += 1.0
                self._step_reward_components["passenger_revenue"] += self.served_passenger_reward

            # EVTOL 到达后进入 Vertiport 队列，改为 CHARGING
            logger.info(
                "[EVTOL_ARRIVAL_EVENT] "
                f"time={self.time} "
                f"evtol = {evtol_id} "
                f"passengers = {passenger_ids} "
                f"from_vertiport = {evtol.origin_position} "
                f"to_vertiport = {evtol.target_vertiport_id} "
                f"flight_distance_km={evtol.flight_distance_km} "
                f"battery_pct={evtol.battery_pct}"
            )
            # =========================
            # EVTOL 状态重置
            # =========================
            # 重新写一个函数 来专门处理 EVTOL 到达后的状态重置， 包括位置更新，乘客清空，状态变更等
            evtol.state = VehicleState.CHARGING

            evtol.position = self.vertiports.vertiport_list[dest_vertiport].vertiport_position.copy()

            # 清空飞行目标
            evtol.target_vertiport_id = None
            evtol.dest_position = None

            evtol.origin_position = self.vertiports.vertiport_list[dest_vertiport].vertiport_position.copy()

            # 清空乘客
            evtol.passenger_ids.clear()

            # reset flags
            evtol.just_arrived = False
            evtol.just_departed = False
            evtol.boarding_done = False

            # 同步到 Vertiport
            # 当 eVTOL 进入之后 其状态应该相应更新，因为到了一个新的地方，包括 position dest_position = None origin_position=None # 重新待命 并变为充电状态
            self.vertiports.evtols_at_vertiport[dest_vertiport].append(evtol)


            # 记录到事件列表
            arrived_events.append((evtol_id, passenger_ids, dest_vertiport))


        return arrived_events



    def _spawn_landing_evtol(self, evtol_id: str , vertiport_id: str):
        """
        Spawn a new EVTOL with a specific ID and register it globally.
        """
        # 使用 eVTOLBuilder 的接口，传入指定 ID

        evtol = self.evtols.spawn_replacement_evtol(evtol_id=evtol_id, vertiport_id=vertiport_id)

        vertiport = self.vertiports.vertiport_list[vertiport_id]
        evtol.position = vertiport.vertiport_position.copy()

        evtol.origin_position = None
        evtol.dest_position = None
        evtol.target_vertiport_id = None

        # 初始化状态
        evtol.state = evtol.state.CHARGING
        initial_charge_fraction = self._rng.uniform(0.5, 0.7)
        evtol.battery_kwh = evtol.spec.battery_capacity_kwh * initial_charge_fraction  # 初始电量 50%-70%
        evtol.battery_pct = evtol.battery_kwh / evtol.spec.battery_capacity_kwh

        # 注册到全局 EVTOL 列表
        self._all_evtols[evtol.id] = evtol

        # reset flags
        evtol.just_arrived = False
        evtol.just_departed = False
        evtol.boarding_done = False

        # 同步到 Vertiport
        self.vertiports.evtols_at_vertiport[vertiport_id].append(evtol)

        logger.info(
            "[SCENARIO_EVTOL] event=spawn "
            f"time={self.time} "
            f"evtol_id={evtol.id} "
            f"vertiport={vertiport_id} "
            f"state={evtol.state.name} "
            f"battery={evtol.battery_kwh:.2f} "
            f"capacity={evtol.spec.capacity}"
        )


    def get_distance(self, begin: List[float], end: List[float], rate_ratio: float = 1.0) -> float:
        """
        Calculate travel distance of eVTOL in kilometers.
        Map coordinates are grid units; 1 unit = 0.5 km.
        """
        MAP_UNIT_KM = 0.5
        dx = begin[0] - end[0]
        dy = begin[1] - end[1]
        distance_units = math.hypot(dx, dy)
        return distance_units * MAP_UNIT_KM


    def _log_all_evtols(self):
        """
        Print state of all EVTOLs each step
        """
        for evtol in self._all_evtols.values():

            logger.info(
                "[SCENARIO_EVTOL] "
                f"time={self.time} "
                f"id={evtol.id} "
                f"state={evtol.state.name} "
                f"vertiport={evtol.current_vertiport_id} "
                f"position={evtol.position} "
                f"target={evtol.target_vertiport_id} "
                f"passengers={len(evtol.passenger_ids)} "
                f"battery_pct={evtol.battery_pct:.2f} "
                f"remaining_distance_km={evtol.remaining_distance_km:.3f}"
            )

    def _effective_wait_uam_minutes(self, person) -> float:
        wait_uam = float(person.time_stats.get("wait_uam", 0.0))
        if person.state == "waiting" and person.sub_state == "wait_uam" and person.assign_time is not None:
            wait_uam = max(wait_uam, float(max(0, self.time - person.assign_time)))
        return wait_uam

    def _effective_total_trip_minutes(self, person) -> float:
        return (
            float(person.time_stats.get("to_vertiport", 0.0))
            + self._effective_wait_uam_minutes(person)
            + float(person.time_stats.get("fly", 0.0))
        )

    def _compute_passenger_final_summary(self) -> Dict[str, float]:
        persons = list(self.persons.persons.values())
        total = len(persons)
        if total == 0:
            return {
                "time": float(self.time),
                "total": 0.0,
                "finished": 0.0,
                "abandoned": 0.0,
                "waiting": 0.0,
                "in_flight": 0.0,
                "new": 0.0,
                "service_rate": 0.0,
                "completion_rate_at_horizon": 0.0,
                "backlog": 0.0,
                "backlog_rate_at_horizon": 0.0,
                "abandonment_rate": 0.0,
                "mean_wait_uam_finished": 0.0,
                "mean_wait_uam_unfinished": 0.0,
                "mean_wait_uam_all": 0.0,
                "mean_total_time_all": 0.0,
                "mean_fly_finished": 0.0,
                "mean_wait_uam_abandoned": 0.0,
                "episode_departures": 0.0,
                "episode_boarded_passengers": 0.0,
                "avg_pax_per_departure": 0.0,
                "passenger_revenue": 0.0,
                "flight_operating_cost": 0.0,
                "abandonment_penalty": 0.0,
                "waiting_penalty": 0.0,
                "net_reward": 0.0,
            }

        finished = [p for p in persons if getattr(p, "completion_status", None) == "served"]
        abandoned = [p for p in persons if getattr(p, "completion_status", None) == "abandoned"]
        unfinished = [p for p in persons if getattr(p, "completion_status", None) not in {"served", "abandoned"}]
        waiting = [p for p in persons if p.state == "waiting"]
        inflight = [p for p in persons if p.state == "in_flight"]
        new_state = [p for p in persons if p.state == "new"]

        def _mean(vals):
            return float(sum(vals) / len(vals)) if vals else 0.0

        wait_vals = [float(p.time_stats.get("wait_uam", 0.0)) for p in finished]
        fly_vals = [float(p.time_stats.get("fly", 0.0)) for p in finished]
        abandon_wait_vals = [float(p.time_stats.get("wait_uam", 0.0)) for p in abandoned]
        unfinished_wait_vals = [self._effective_wait_uam_minutes(p) for p in unfinished]
        all_wait_vals = [self._effective_wait_uam_minutes(p) for p in persons]
        all_total_vals = [self._effective_total_trip_minutes(p) for p in persons]
        service_rate = float(len(finished) / total)
        abandonment_rate = float(len(abandoned) / total)
        backlog = len(unfinished)
        departures = float(self._episode_reward_components.get("departures", 0.0))
        boarded_passengers = float(self._episode_reward_components.get("boarded_passengers", 0.0))
        avg_pax_per_departure = boarded_passengers / departures if departures > 0.0 else 0.0

        return {
            "time": float(self.time),
            "total": float(total),
            "finished": float(len(finished)),
            "abandoned": float(len(abandoned)),
            "waiting": float(len(waiting)),
            "in_flight": float(len(inflight)),
            "new": float(len(new_state)),
            "service_rate": service_rate,
            # Explicit name prevents the fixed-horizon throughput metric from
            # being mistaken for eventual service probability. Passengers that
            # are still waiting here have not abandoned; they are backlog.
            "completion_rate_at_horizon": service_rate,
            "backlog": float(backlog),
            "backlog_rate_at_horizon": float(backlog / total),
            "abandonment_rate": abandonment_rate,
            "mean_wait_uam_finished": _mean(wait_vals),
            "mean_wait_uam_unfinished": _mean(unfinished_wait_vals),
            "mean_wait_uam_all": _mean(all_wait_vals),
            "mean_total_time_all": _mean(all_total_vals),
            "mean_fly_finished": _mean(fly_vals),
            "mean_wait_uam_abandoned": _mean(abandon_wait_vals),
            "episode_departures": departures,
            "episode_boarded_passengers": boarded_passengers,
            "avg_pax_per_departure": float(avg_pax_per_departure),
            "passenger_revenue": float(self._episode_reward_components.get("passenger_revenue", 0.0)),
            "flight_operating_cost": float(self._episode_reward_components.get("flight_operating_cost", 0.0)),
            "abandonment_penalty": float(self._episode_reward_components.get("abandonment_penalty", 0.0)),
            "waiting_penalty": float(self._episode_reward_components.get("waiting_penalty", 0.0)),
            "net_reward": float(self._episode_reward_components.get("net_reward", 0.0)),
        }

    def _log_passenger_final_summary(self, summary: Optional[Dict[str, float]] = None):
        if summary is None:
            summary = self._compute_passenger_final_summary()
        if int(summary.get("total", 0.0)) == 0:
            logger.info("[PASSENGER_FINAL_SUMMARY] total=0")
            return

        logger.info(
            "[PASSENGER_FINAL_SUMMARY] "
            f"time={int(summary['time'])} total={int(summary['total'])} "
            f"finished={int(summary['finished'])} waiting={int(summary['waiting'])} "
            f"in_flight={int(summary['in_flight'])} new={int(summary['new'])} "
            f"service_rate={summary['service_rate']:.3f} "
            f"mean_wait_uam_finished={summary['mean_wait_uam_finished']:.3f} "
            f"mean_wait_uam_unfinished={summary.get('mean_wait_uam_unfinished', 0.0):.3f} "
            f"mean_wait_uam_all={summary.get('mean_wait_uam_all', 0.0):.3f} "
            f"mean_total_time_all={summary.get('mean_total_time_all', 0.0):.3f} "
            f"mean_fly_finished={summary['mean_fly_finished']:.3f} "
            f"avg_pax_per_departure={summary.get('avg_pax_per_departure', 0.0):.3f} "
            f"abandoned={int(summary.get('abandoned', 0.0))} "
            f"abandonment_rate={summary.get('abandonment_rate', 0.0):.3f} "
            f"net_reward={summary.get('net_reward', 0.0):.3f} "
            f"passenger_revenue={summary.get('passenger_revenue', 0.0):.3f} "
            f"flight_operating_cost={summary.get('flight_operating_cost', 0.0):.3f}"
        )

    def get_passenger_final_summary(self) -> Dict[str, float]:
        return self._compute_passenger_final_summary()
