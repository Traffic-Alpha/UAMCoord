import random
from typing import Dict, List, Any, Optional
from uamcoord.evtol.evtol import eVTOL
from uamcoord.evtol.evtol_spec import eVTOLSpec
from uamcoord.evtol.evtol_registry import EVTOL_SPECS
from uamcoord.vertiport.vertiport_spec import VERTIPORT_CHARGE_RATE

class eVTOLBuilder:
    """
    EVTOL manager.
    Responsibilities:
    - spawning EVTOLs
    - updating dynamic states (flight, charging, idle)
    - providing status information for scheduling
    """

    def __init__(self, vertiport_ids: Optional[List[str]] = None):
        self.evtols: Dict[str, eVTOL] = {}
        self.time = 0
        self.vertiport_ids = vertiport_ids if vertiport_ids else ["0", "1"]

    def reset(self):
        """重置 EVTOL"""
        self.time = 0
        self.evtols.clear()

    def _create_evtol(self, evtol_id: str, vertiport_id: Optional[str] = None) -> eVTOL:
        """生成单架 EVTOL"""
        evtol_type = "JOBY_S4"
        basespec = EVTOL_SPECS[evtol_type]
        charge_rate_for_this_vertiport = VERTIPORT_CHARGE_RATE.get(vertiport_id, 2)
        spec = eVTOLSpec(
            id=evtol_id,
            model=basespec.model,
            manufacturer=basespec.manufacturer,
            capacity=basespec.capacity,
            max_speed=basespec.max_speed,
            range_km=basespec.range_km,
            battery_capacity_kwh=basespec.battery_capacity_kwh,
            min_reserve_ratio=basespec.min_reserve_ratio,
            energy_consumption_kwh_per_km = basespec.energy_consumption_kwh_per_km,
            charge_rate_kwh_per_min = charge_rate_for_this_vertiport
        )

        current_vertiport_id = vertiport_id if vertiport_id is not None else random.choice(self.vertiport_ids)
        return eVTOL(
            id=evtol_id,
            spec=spec,
            current_vertiport_id = current_vertiport_id
        )

    def spawn_evtol(self, evtol_id: str, vertiport_id: Optional[str] = None) -> eVTOL:
        """
        生成 EVTOL 并注册到 Builder
        """
        if evtol_id in self.evtols:
            raise ValueError(f"EVTOL id {evtol_id} 已存在！")
        evtol = self._create_evtol(evtol_id, vertiport_id)
        self.evtols[evtol_id] = evtol
        return evtol

    def spawn_replacement_evtol(self, evtol_id: str, vertiport_id: str) -> eVTOL:
        """
        生成补位 EVTOL，id 由外部提供
        """
        return self.spawn_evtol(evtol_id, vertiport_id)

    def update_objects_state(self, time: int, delta_time_min: float = 1.0):
        """推进仿真时间"""
        self.time = time
        for evtol in self.evtols.values():
            evtol.step(delta_time_min)

    def get_available_evtols(self) -> List[str]:
        """返回可用 EVTOL id 列表"""
        return [ev.id for ev in self.evtols.values() if ev.is_available()]

    def get_state(self) -> Dict[str, Dict[str, Any]]:
        """
        返回所有 EVTOL 的状态，包含位置、状态、电量、乘客等信息，方便仿真可视化。
        输出结构：
        {
            "evtol_id": {
                "state": "IDLE" | "FLYING" | "CHARGING",
                "position": [x, y],
                "current_vertiport": vertiport_id,
                "target_vertiport": vertiport_id or None,
                "battery_pct": 0~1,
                "passengers": [...],
                "remaining_distance_km": float,
                "just_departed": bool,
                "just_arrived": bool
            }
        }
        """
        state_dict = {}

        for ev in self.evtols.values():
            state_dict[ev.id] = {
                "state": ev.state.name,
                "position": list(ev.position),  # 当前坐标
                "current_vertiport": ev.current_vertiport_id,
                "target_vertiport": ev.target_vertiport_id,
                "battery_pct": ev.battery_pct,
                "passengers": list(ev.passenger_ids),
                "remaining_distance_km": ev.remaining_distance_km,
                "just_departed": ev.just_departed,
                "just_arrived": ev.just_arrived,
            }

        return state_dict

    def get_next_available_evtol(self, vertiport_id: str) -> Optional[eVTOL]:
        """返回指定 vertiport 的下一架可用 EVTOL"""
        candidates = [
            ev for ev in self.evtols.values()
            if ev.current_vertiport_id == vertiport_id and ev.is_available()
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda x: x.battery_kwh, reverse=True)
        return candidates[0]
