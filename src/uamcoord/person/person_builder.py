'''
'''
import random
import csv
import math
from typing import Dict, List, Any, Optional
from collections import defaultdict

from uamcoord.person.person import PersonInfo
from uamcoord.map.map import Map


class PersonBuilder:
    """
    Passenger manager for UAM scenario.
    Responsibilities:
    - spawn passengers dynamically based on time or from a file
    - update passenger states
    - provide list of passengers needing decision
    """

    def __init__(
        self,
        map: Any | None = None,
        max_spawn_per_step: int = 4,
        spawn_prob: float = 0.5,
        spawn_file: Optional[str] = None  # CSV file path
    ) -> None:
        self.map = map if map is not None else Map()
        self.max_spawn_per_step = max_spawn_per_step
        self.spawn_prob = spawn_prob
        self.spawn_file = spawn_file

        self.time = 0
        self.persons: Dict[str, PersonInfo] = {}
        self.file_data: Dict[int, List[Dict]] = {}

        if spawn_file is not None:
            self._load_spawn_file(spawn_file)

    # =========================
    # Load passenger spawn info from CSV
    # Supported CSV formats:
    # 1) id,arrival_time,origin,destination
    # 2) id,time,origin_x,origin_y,dest_x,dest_y
    # =========================
    def _nearest_vertiport_id(self, pos: List[int]) -> str:
        best_vid = None
        best_dist = float("inf")
        for vid, vpos in self.map.vertiport_station.items():
            dx = float(pos[0]) - float(vpos[0])
            dy = float(pos[1]) - float(vpos[1])
            d = math.sqrt(dx * dx + dy * dy)
            if d < best_dist:
                best_dist = d
                best_vid = str(vid)
        return best_vid if best_vid is not None else "0"

    def _load_spawn_file(self, file_path: str):
        self.file_data = defaultdict(list)

        with open(file_path, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames or []
            has_vertiport_schema = {"arrival_time", "origin", "destination"}.issubset(set(headers))
            has_xy_schema = {"time", "origin_x", "origin_y", "dest_x", "dest_y"}.issubset(set(headers))

            if not has_vertiport_schema and not has_xy_schema:
                raise ValueError(
                    f"Unsupported spawn file columns in {file_path}. "
                    "Need either [id,arrival_time,origin,destination] "
                    "or [id,time,origin_x,origin_y,dest_x,dest_y]. "
                    f"Got: {headers}"
                )

            for row in reader:
                pid = row.get("id")
                if pid is None:
                    raise ValueError(f"Missing 'id' column value in {file_path}: {row}")

                if has_vertiport_schema:
                    arrival_time = int(row["arrival_time"])
                    origin_vid = row["origin"].replace("V", "")
                    destination_vid = row["destination"].replace("V", "")
                    known_vertiports = {str(v) for v in self.map.vertiport_station}
                    if origin_vid not in known_vertiports or destination_vid not in known_vertiports:
                        raise ValueError(
                            f"Unknown vertiport in {file_path}: origin={row['origin']!r}, "
                            f"destination={row['destination']!r}; expected V0..V{len(known_vertiports) - 1}"
                        )
                    if origin_vid == destination_vid:
                        raise ValueError(
                            f"Passenger {pid!r} has identical origin and destination: V{origin_vid}"
                        )
                    origin_pos = list(self.map.vertiport_station[int(origin_vid)])
                    destination_pos = list(self.map.vertiport_station[int(destination_vid)])
                else:
                    arrival_time = int(row["time"])
                    origin_pos = [int(float(row["origin_x"])), int(float(row["origin_y"]))]
                    destination_pos = [int(float(row["dest_x"])), int(float(row["dest_y"]))]
                    origin_vid = self._nearest_vertiport_id(origin_pos)
                    destination_vid = self._nearest_vertiport_id(destination_pos)

                passenger_info = {
                    "id": pid,
                    "origin_position": origin_pos,
                    "destination_position": destination_pos,
                    "origin_vertiport_id": origin_vid,
                    "destination_vertiport_id": destination_vid,
                }

                self.file_data[arrival_time].append(passenger_info)

    # =========================
    # Reset environment
    # =========================
    def reset(self):
        self.time = 0
        self.persons.clear()

    # =========================
    # Spawn passengers
    # =========================

    def spawn(self, time: int) -> List[str]:
        """
        Release passengers scheduled at this timestep.
        """
        self.time = time
        new_ids = []

        if time not in self.file_data:
            return new_ids

        for info in self.file_data[time]:

            pid = info["id"]

            person = self._create_person(
                pid,
                origin=info["origin_position"],
                destination=info["destination_position"],
                origin_vertiport_id=info["origin_vertiport_id"],
                destination_vertiport_id=info["destination_vertiport_id"],
            )

            self.persons[pid] = person
            new_ids.append(pid)

        return new_ids

    # =========================
    # Create individual passenger
    # =========================
    def _create_person(
        self,
        person_id: str,
        origin: Optional[List[int]] = None,
        destination: Optional[List[int]] = None,
        origin_vertiport_id: Optional[str] = None,
        destination_vertiport_id: Optional[str] = None,
    ) -> PersonInfo:
        # 这里要做一个映射，我给的是 vertiport 的编号，但是这里还是按照 坐标来计算的
        if origin is None:
            origin = [
                random.randint(int(0.1 * self.map.map_len), int(0.2 * self.map.map_len)),
                random.randint(int(0.1 * self.map.map_len), int(0.2 * self.map.map_len))
            ]
        if destination is None:
            destination = [
                random.randint(int(0.8 * self.map.map_len), int(0.9 * self.map.map_len)),
                random.randint(int(0.8 * self.map.map_len), int(0.9 * self.map.map_len))
            ]

        person = PersonInfo(
            person_id,
            spawn_time=self.time,
            origin_position = origin, # 要进行修改
            origin_vertiport_id = origin_vertiport_id if origin_vertiport_id is not None else self._nearest_vertiport_id(origin),
            destination_position = destination,
            destination_vertiport_id = destination_vertiport_id if destination_vertiport_id is not None else self._nearest_vertiport_id(destination), # 要进行修改
        )

        person.state = "new"
        return person

    # =========================
    # Update all passengers
    # =========================
    def update_objects_state(self, time: int) -> List[str]:
        self.time = time
        finished = []

        for pid, person in self.persons.items():
            if person.state not in ("removed",):
                person.update(time)

            if person.state == "d":
                finished.append(pid)

        return finished

    # =========================
    # Query passengers needing decision
    # =========================
    def get_waiting_decisions(self) -> List[str]:
        return [pid for pid, p in self.persons.items() if p.state == "new"]

    # =========================
    # Get current states for all passengers
    # =========================
    def get_state(self) -> Dict[str, Any]:
        return {pid: p.get_observation() for pid, p in self.persons.items()}
