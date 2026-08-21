"""
VertiportBuilder.py
Description: UAM Vertiport manager for passengers and eVTOLs
"""

import math
from typing import Dict, List, Any, Optional
from collections import defaultdict

from uamcoord.map.map import Map
from uamcoord.vertiport.vertiport import VertiportInfo
from uamcoord.evtol.evtol import eVTOL


class VertiportBuilder:
    """
    Manages all vertiports in the map.
    Responsibilities:
    - Initialize vertiports
    - Track passengers waiting at each vertiport
    - Manage eVTOLs at each vertiport
    - Update vertiport state per timestep
    """

    def __init__(
        self,
        num_evtols_per_vertiport: int = 2,
        map_obj: Optional[Map] = None,
        vertiport_evtol_capacity: Optional[Dict[str, int]] = None,
    ) -> None:
        self.map = map_obj if map_obj is not None else Map()
        self.vertiport_list: Dict[str, VertiportInfo] = {}
        self.vertiport_num = self.map.vertiport_station_num
        self.time = 0

        # 初始化 eVTOLs 存储
        self.num_evtols_per_vertiport = num_evtols_per_vertiport
        # 默认每个 vertiport 2 架

        self.vertiport_evtol_capacity = (
            {str(k): int(v) for k, v in vertiport_evtol_capacity.items()}
            if vertiport_evtol_capacity is not None
            else self._default_evtol_capacity()
        )

        # if vertiport_evtol_capacity is None:
        #     vertiport_evtol_capacity = {
        #         str(i): 2 for i in range(self.vertiport_num)
        #     }

        # 初始化的eVTOL 通过 scenario
        # self.evtol_builder = eVTOLBuilder(
        # vertiport_ids=list(self.vertiport_evtol_capacity.keys())
        #     )

        self.evtols_at_vertiport: Dict[str, List[eVTOL]] = {} #要在 vertiport 中维护

        # 初始化 vertiport 对象
        self._init_vertiports()

    def _default_evtol_capacity(self) -> Dict[str, int]:
        return {
            str(i): int(self.num_evtols_per_vertiport)
            for i in range(self.vertiport_num)
        }

    # ========================
    # 初始化方法
    # ========================
    # vertiport 不在这里进行增补
    def _init_vertiports(self):
        self.vertiport_list.clear()
        self.evtols_at_vertiport.clear()

        for vid in range(self.vertiport_num):
            vid_str = str(vid)
            vertiport_position = self.map.vertiport_station[vid]

            self.vertiport_list[vid_str] = VertiportInfo(
                id=vid,
                vertiport_position=vertiport_position,
            )

            self.evtols_at_vertiport[vid_str] = []


    def create_objects(self, vertiport_id: int):
        """创建单个 vertiport 对象"""
        vertiport_position = self.map.vertiport_station[vertiport_id]
        vertiport_info = VertiportInfo(
            id=vertiport_id,
            vertiport_position=vertiport_position,
        )
        self.vertiport_list[str(vertiport_id)] = vertiport_info

    # ========================
    # 乘客管理
    # ========================
    # vertiport.person_queue: Dict[str, List[str]]  # key=目的地 vertiport_id
    def add_new_passenger(self, person_id: str, vertiport_id: str, dest_vertiport_id: str):

        v = self.vertiport_list[vertiport_id]
        # 确保 person_queue 初始化
        if not hasattr(v, "person_queue") or v.person_queue is None:
            v.person_queue = defaultdict(list)

        # 确保 wait_person 初始化
        if not hasattr(v, "wait_person") or v.wait_person is None:
            v.wait_person = 0

        # 将乘客添加到队列
        v.person_queue[dest_vertiport_id].append(person_id)
        v.wait_person += 1

    def get_waiting_passengers(self, vertiport_id: int) -> List[str]:
        return self.vertiport_list[str(vertiport_id)].person_list

    def get_all_wait_person(self) -> List[int]:
        return [v.wait_person for v in self.vertiport_list.values()]

    # ========================
    # eVTOL 管理
    # ========================
    def get_available_evtols(self, vertiport_id: int) -> List[eVTOL]:
        """返回可以起飞的 eVTOL"""
        return [e for e in self.evtols_at_vertiport[str(vertiport_id)] if e.is_available()]

    def assign_evtol_flight(
        self,
        vertiport_id: int,
        evtol: eVTOL,
        dest_vertiport_id: int,
        distance_km: float,
        flight_time_min: float,
        passenger_count: int
    ):
        """指派 eVTOL 飞行"""
        evtol.assign_flight(dest_vertiport_id, distance_km, flight_time_min, passenger_count)

    def update_objects_state(self, time: int):
        """
        更新 vertiport 和 eVTOL 状态
        服务乘客仅通过 eVTOL 起飞完成（离散事件）
        """
        self.time = time

        self.charge_evtols_at_vertiport(time_step_min=1.0)


    #公有函数可以放在一个 函数库中
    def _calculate_distance(self, p1: List[int], p2: List[int]) -> float:
        """计算两点欧氏距离"""
        return math.sqrt((p2[0]-p1[0])**2 + (p2[1]-p1[1])**2)

    def charge_evtols_at_vertiport(self, time_step_min: float = 1.0):
        """
        给每个 vertiport 内的 EVTOL 充电
        Args:
            time_step_min: 当前 timestep 的分钟数
        """
        for vertiport_id, evtol_list in self.evtols_at_vertiport.items(): #根据 vertiport_id 不同，充电速度有差距
            for e in evtol_list:
                if e.state.name == "CHARGING":
                    # 增加电量
                    # e.battery_kwh += e.spec.charge_rate_kwh_per_min * time_step_min
                    # e.battery_kwh += 0.5 * time_step_min #充电放在了 eVTOL 中
                    # 不超过最大容量
                    e.battery_kwh = min(e.battery_kwh, e.spec.battery_capacity_kwh)

                    # 电量充满后改为 IDLE
                    if e.battery_kwh >= e.spec.battery_capacity_kwh:
                        e.state = e.state.IDLE

    # ========================
    # 状态接口
    # ========================
    def get_state(self):
        state = {}
        for vid, v in self.vertiport_list.items():
            state[vid] = {
                "position": v.vertiport_position,
                "wait_person": v.wait_person,
                "total_person": v.total_person,
                "now_volume": v.now_volume,
                "person_list": list(v.person_list), # 新增乘客列表
                "evtols": [
                    {
                        "id": e.id,
                        "state": e.state.name,
                        "battery_pct": e.battery_pct,
                        "passengers": e.passenger_ids,
                        "current_vertiport": e.current_vertiport_id
                    }
                    for e in self.evtols_at_vertiport[vid]
                ]
            }
        return state

    # ========================
    # 重置方法
    # ========================
    def reset(self):
        self.time = 0
        self._init_vertiports()
        # self._init_evtol_fleet()
        for vertiport in self.vertiport_list.values():
            vertiport.wait_person = 0
            vertiport.person_list = []
            vertiport.now_volume = 0
            vertiport.leave_person = 0
            vertiport.total_person = 0
