"""
Description: Vertiport information with EVTOL management
"""
import math
from typing import List, Dict, Optional
from collections import defaultdict

from uamcoord.evtol.evtol import eVTOL

class VertiportInfo:
    """
    Describe a UAM vertiport with EVTOL fleet.
    Includes position, passenger queue, EVTOL management, and flight times.
    """
    def __init__(
        self,
        id: int = 0,
        speed: int = 4,  # 120 km/h
        volume: int = 3,
        vertiport_position: Optional[List[int]] = None,
        capacity: int = 3,  # EVTOL capacity at vertiport
        charging_speed: float = 1.0  # charging speed per minute
    ):
        self.id = id
        self.vertiport_position = list(vertiport_position or [0, 0])
        #self.vertiport_destination = [54, 54]
        self.speed = speed  # flight speed
        self.volume = volume  # passengers per minute
        self.now_volume = 0

        # Passenger management
        self.person_queue: Dict[str, List[str]] = defaultdict(list)
        # 乘客等待时间统计 航线
        self.wait_person_by_line: Dict[str, int] = {}
        self.wait_person = 0
        self.person_list: List[str] = []
        self.total_person = 0
        self.leave_person = 0
        self.time = 0



        # EVTOL management
        self.evtol_list: List[eVTOL] = []
        self.evtol_capacity = capacity
        self.charging_speed = charging_speed  # % per minute

    # ========================
    # Passenger management
    # ========================
    # add_waiting_person  --> add_new_passenger
    def add_new_passenger(self, person_id: str, dest_vertiport_id: str):
        """Add a new passenger and update per-line waiting count"""
        self.person_list.append(person_id)
        self.wait_person += 1
        self.total_person += 1

        # 乘客排入对应航线队列
        self.person_queue[dest_vertiport_id].append(person_id)

        # 更新每条航线等待人数
        if dest_vertiport_id not in self.wait_person_by_line:

            self.wait_person_by_line[dest_vertiport_id] = 0

        self.wait_person_by_line[dest_vertiport_id] += 1


    def get_wait_time(self) -> int:
        """Estimate waiting time for current passengers (in minutes)."""
        if self.volume == 0:
            return 0
        return int(self.wait_person / self.volume)

    # ========================
    # EVTOL management
    # ========================
    def add_evtol(self, evtol: eVTOL):
        """Add an EVTOL to the vertiport."""
        if len(self.evtol_list) < self.evtol_capacity:
            self.evtol_list.append(evtol)

    def get_available_evtol(self) -> Optional[eVTOL]:
        """Return the next available EVTOL or None if none available."""
        for e in self.evtol_list:
            if e.is_available():
                return e
        return None

    def get_next_evtol_info(self) -> Optional[Dict]:
        """Return info of the next EVTOL that can take off."""
        evtol = self.get_available_evtol()
        if evtol is None:
            return None
        return {
            "id": evtol.id,
            "battery_pct": evtol.battery_pct,
            "state": evtol.state.name,
            "speed_kmph": evtol.spec.max_speed,
        }

    def update_evtol_state(self, time: int):
        """Update all EVTOLs at this vertiport."""
        for evtol in self.evtol_list:
            evtol.step()

    # ========================
    # Distance & Flight Time
    # ========================
    def cal_distance(self, p1: List[int], p2: List[int]) -> float:
        return math.sqrt((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2)

    def get_fly_time(self,evtol_position, evtol_destination) -> int:
        """Estimate flight time from this vertiport to its destination."""
        distance = self.cal_distance(evtol_position, evtol_destination)
        return max(1, int(distance / self.speed)) # 重新细化，这个 speed 将会是 eVTOL 的变量

    # ========================
    # State
    # ========================
    def get_state(self):
        wait_time = self.get_wait_time()
        next_evtol = self.get_next_evtol_info()
        return {
            "vertiport_position": self.vertiport_position,
            "wait_person": self.wait_person,
            "person_list": list(self.person_list),
            "wait_time": wait_time,
            "now_volume": self.now_volume,
            "next_evtol": next_evtol,
        }
