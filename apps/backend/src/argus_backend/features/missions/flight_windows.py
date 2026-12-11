"""When each execution flew, in simulation time, from its executor events (UI-SGT01, #165).

A window opens at the execution's first executor event (``received``: the executor journaled
the dispatched command) and closes at its terminal event (``completed``, ``failed`` or
``aborted``), which the executor reports only once the vehicle is landed and disarmed. So a
window is dispatch to landing on the sensing clock, the same clock as a sighting's
``capture_time_ns``.

An execution without a terminal event is still flying, or was closed by the backend (expiry,
reconciliation) without a landing report: its window stays open until just before the same
UAV's next execution opens, or indefinitely. An execution no executor ever acknowledged has no window.
Nothing here is stored: windows are derived from the execution ledger when read.
"""

from dataclasses import dataclass
from uuid import UUID

from argus_backend.features.missions.lifecycle import existing_mission
from argus_backend.features.missions.models import Execution, ExecutionEventRecord
from argus_contracts import TERMINAL_STATES
from sqlalchemy import select
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class FlightWindow:
    execution_id: UUID
    mission_id: UUID
    uav_id: str
    start_ns: int
    end_ns: int | None
    """None while no landing is reported (still flying) and no later flight of the UAV."""

    def contains(self, uav_id: str, time_ns: int) -> bool:
        return (
            uav_id == self.uav_id
            and self.start_ns <= time_ns
            and (self.end_ns is None or time_ns <= self.end_ns)
        )


def run_flight_windows(session: Session, run_id: UUID) -> list[FlightWindow]:
    """Every acknowledged execution of the run, by UAV and start."""

    spans: dict[UUID, list[int | None]] = {}
    executions = {
        e.execution_id: e
        for e in session.scalars(select(Execution).where(Execution.run_id == run_id))
    }
    for event in session.scalars(
        select(ExecutionEventRecord).where(ExecutionEventRecord.execution_id.in_(list(executions)))
    ):
        span = spans.setdefault(event.execution_id, [event.sim_time_ns, None])
        span[0] = min(span[0], event.sim_time_ns)
        if event.state in TERMINAL_STATES:
            span[1] = event.sim_time_ns if span[1] is None else min(span[1], event.sim_time_ns)
    ordered = sorted(
        spans.items(), key=lambda item: (executions[item[0]].uav_id, item[1][0], str(item[0]))
    )
    windows = []
    for index, (execution_id, (start, end)) in enumerate(ordered):
        execution = executions[execution_id]
        if end is None:
            later = [
                s
                for other, (s, _) in ordered[index + 1 :]
                if executions[other].uav_id == execution.uav_id
            ]
            end = later[0] - 1 if later else None
        windows.append(
            FlightWindow(execution_id, execution.mission_id, execution.uav_id, start, end)
        )
    return windows


def mission_flight_windows(session: Session, mission_id: UUID) -> tuple[UUID, list[FlightWindow]]:
    """The mission's run and its executions' windows (404 for an unknown mission)."""

    mission = existing_mission(session, mission_id)
    windows = run_flight_windows(session, mission.run_id)
    return mission.run_id, [w for w in windows if w.mission_id == mission_id]
