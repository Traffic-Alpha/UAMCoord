"""Reference dispatch policies for running the simulator without an RL stack."""

from __future__ import annotations

import math
from typing import Dict, List

from uamcoord.scenario import Scenario


class GreedyDispatchPolicy:
    """Dispatch charged eVTOLs toward the largest passenger queues first."""

    def act(self, env: Scenario) -> Dict[str, List[str]]:
        actions: Dict[str, List[str]] = {}

        for origin, vertiport in env.vertiports.vertiport_list.items():
            available = env.get_dispatchable_evtols(origin)
            if not available:
                continue

            capacity = max(1, int(available[0].spec.capacity))
            requested_destinations: List[str] = []
            queues = sorted(
                (
                    (str(destination), len(passengers))
                    for destination, passengers in vertiport.person_queue.items()
                    if passengers and str(destination) != str(origin)
                ),
                key=lambda item: (-item[1], item[0]),
            )

            for destination, waiting in queues:
                requested_destinations.extend(
                    [destination] * int(math.ceil(waiting / capacity))
                )

            if requested_destinations:
                actions[str(origin)] = requested_destinations[: len(available)]

        return actions
