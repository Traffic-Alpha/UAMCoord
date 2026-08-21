from dataclasses import dataclass, field
from typing import Optional, List
from uamcoord.evtol.vehicle_state import VehicleState
from uamcoord.evtol.evtol_spec import eVTOLSpec
import math


@dataclass
class eVTOL:
    id: str
    spec: eVTOLSpec

    # =====================
    # 状态
    # =====================
    state: VehicleState = VehicleState.IDLE
    current_vertiport_id: Optional[str] = None
    target_vertiport_id: Optional[str] = None

    # =====================
    # 资源
    # =====================
    battery_kwh: float = field(init=False)
    battery_pct: float = 1.0
    passenger_ids: List[str] = field(default_factory=list)

    # =====================
    # 仿真动态状态
    # =====================
    position: List[float] = field(default_factory=lambda: [0.0, 0.0])
    origin_position: Optional[List[float]] = None
    dest_position: Optional[List[float]] = None
    direction: List[float] = field(default_factory=lambda: [0.0, 0.0])
    remaining_distance_km: float = 0.0

    flight_distance_km: float = 0.0
    planned_energy_kwh: float = 0.0

    just_arrived: bool = False
    just_departed: bool = False

    def __post_init__(self):
        self.battery_kwh = self.spec.battery_capacity_kwh
        self.battery_pct = 1.0

    # =====================
    # 状态检查
    # =====================
    def is_available(self) -> bool:
        return self.state == VehicleState.IDLE

    def can_accept_passengers(self, num: int) -> bool:
        return len(self.passenger_ids) + num <= self.spec.capacity

    def has_sufficient_energy(self, distance_km: float) -> bool:
        required = distance_km * self.spec.energy_consumption_kwh_per_km
        reserve = self.spec.battery_capacity_kwh * self.spec.min_reserve_ratio
        return self.battery_kwh - required >= reserve

    # =====================
    # 起飞
    # =====================
    def start_flight(
        self,
        dest_vertiport_id: str,
        dest_position: List[float],
        distance_km: float,
        passenger_ids: List[str],
    ):
        """
        启动飞行：
        - 设置飞行状态、方向、剩余距离和乘客
        """
        self.target_vertiport_id = dest_vertiport_id
        self.passenger_ids = list(passenger_ids)
        self.origin_position = list(self.position) #这里有问题 self.position 并没有更新
        self.dest_position = list(dest_position)
        self.flight_distance_km = distance_km
        self.remaining_distance_km = distance_km
        self.planned_energy_kwh = distance_km * self.spec.energy_consumption_kwh_per_km

        # 计算方向向量
        dx = self.dest_position[0] - self.origin_position[0]
        dy = self.dest_position[1] - self.origin_position[1]
        norm = math.sqrt(dx**2 + dy**2)
        self.direction = [dx / norm, dy / norm] if norm > 0 else [0.0, 0.0]

        self.state = VehicleState.FLYING
        self.just_departed = True
        self.boarding_done = False

    # =====================
    # 飞行完成
    # =====================
    def _finish_flight(self) -> None:
        """
        飞行结束，切换到充电
        返回到达的乘客列表
        """
        self.position = list(self.dest_position) #确保位置更新到目的地 #但是为何会有问题
        self.current_vertiport_id = self.target_vertiport_id
        #self.target_vertiport_id = None
        self.remaining_distance_km = 0.0
        #self.flight_distance_km = 0.0
        self.state = VehicleState.LANDING

        self.just_arrived = True


    # =====================
    # Step推进
    # =====================
    def step(self, delta_time_min: float = 1.0):
        """
        推进仿真时间：
        - 飞行时推进位置、剩余距离和能量
        - 充电时累加电量
        """
        self.just_arrived = False
        self.just_departed = False

        # 每个地图单位对应距离（km）
        MAP_UNIT_KM = 0.5

        if self.state == VehicleState.FLYING:
            speed_km_per_min = self.spec.max_speed / 60.0
            move_dist_km = speed_km_per_min * delta_time_min
            move_dist_units = move_dist_km / MAP_UNIT_KM

            # 推进位置（地图单位）
            self.position[0] += self.direction[0] * move_dist_units
            self.position[1] += self.direction[1] * move_dist_units
            self.remaining_distance_km -= move_dist_km

            # 扣电
            energy_used = move_dist_km * self.spec.energy_consumption_kwh_per_km
            self.battery_kwh = max(self.battery_kwh - energy_used, 0.0)
            self.battery_pct = self.battery_kwh / self.spec.battery_capacity_kwh

            # 位置到达判断（转回 km）
            if self.dest_position is not None:
                dx = (self.dest_position[0] - self.position[0]) * MAP_UNIT_KM
                dy = (self.dest_position[1] - self.position[1]) * MAP_UNIT_KM
                dist_to_dest = math.hypot(dx, dy)
            else:
                dist_to_dest = self.remaining_distance_km

            # 防止 overshoot, 到达阈值内也认为到达
            arrival_threshold_km = 0.01  # 10米内视为到达
            if self.remaining_distance_km <= 0 or dist_to_dest <= arrival_threshold_km:
                self._finish_flight()
        elif self.state == VehicleState.CHARGING:
            self.battery_kwh = min(
                self.battery_kwh + self.spec.charge_rate_kwh_per_min * delta_time_min, #这里在充电
                self.spec.battery_capacity_kwh
            )
            self.battery_pct = self.battery_kwh / self.spec.battery_capacity_kwh
            if self.battery_kwh >= self.spec.battery_capacity_kwh:
                self.state = VehicleState.IDLE

        elif self.state == VehicleState.IDLE:
            pass  # 空闲状态无需操作

    # =====================
    # 状态接口
    # =====================
    def get_state(self) -> dict:
        """
        返回 eVTOL 状态，方便可视化和 RL 使用
        """
        return {
            "id": self.id,
            "state": self.state.name,
            "position": list(self.position),
            "current_vertiport": self.current_vertiport_id,
            "target_vertiport": self.target_vertiport_id,
            "battery_pct": self.battery_pct,
            "passengers": list(self.passenger_ids),
            "remaining_distance_km": self.remaining_distance_km,
            "just_departed": self.just_departed,
            "just_arrived": self.just_arrived,
        }
