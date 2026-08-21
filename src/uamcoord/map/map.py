'''
'''
from __future__ import annotations

import math
from typing import Dict, List


PRESET_VERTIPORT_STATIONS: Dict[int, Dict[int, List[int]]] = {
    5: {
        0: [6, 8],
        1: [52, 6],
        2: [8, 52],
        3: [54, 54],
        4: [30, 30],
    },
    7: {
        0: [30, 6],
        1: [49, 14],
        2: [49, 46],
        3: [30, 54],
        4: [11, 46],
        5: [11, 14],
        6: [30, 30],
    },
}


def _generate_ring_layout(num_vertiports: int, map_len: int) -> Dict[int, List[int]]:
    if num_vertiports < 2:
        raise ValueError(f"num_vertiports must be >= 2, got {num_vertiports}")

    center = map_len / 2.0
    radius = map_len * 0.38
    station = {}
    for idx in range(num_vertiports):
        angle = (2.0 * math.pi * idx) / float(num_vertiports)
        x = int(round(center + radius * math.cos(angle)))
        y = int(round(center + radius * math.sin(angle)))
        x = max(4, min(map_len - 4, x))
        y = max(4, min(map_len - 4, y))
        station[idx] = [x, y]
    return station


class Map(object):

    def __init__(
        self,
        map_size: List[int] | None = None,
        map_imformaton=None,
        num_vertiports: int = 5,
    ) -> None:
        map_size = map_size or [60, 60]
        if map_imformaton is None:
            map_imformaton = [[], []]

        self.map_len = map_size[0]
        self.map_information = map_imformaton
        self.num_vertiports = int(num_vertiports)

        preset = PRESET_VERTIPORT_STATIONS.get(self.num_vertiports)
        if preset is not None:
            self.vertiport_station = {int(k): list(v) for k, v in preset.items()}
        else:
            self.vertiport_station = _generate_ring_layout(self.num_vertiports, self.map_len)

        self.vertiport_station_num = len(self.vertiport_station)
        # 比例尺 1h 0.5公里 行程在 1h内， 60 * 60
        # 每条边 增加拥堵系数，改为路网图# 宏观仿真
