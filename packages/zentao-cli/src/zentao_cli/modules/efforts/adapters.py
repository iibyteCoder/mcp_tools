"""Task recordEstimate/editEstimate vendor routes, not the Pro effort plugin."""

from zentao_cli.domain import ApiError

from .models import Effort, EffortInput
from .ports import LegacyWorkTransport


class LegacyEffortAdapter:
    def __init__(self, transport: LegacyWorkTransport) -> None:
        self.transport = transport

    async def list(self, task_id: int) -> list[Effort]:
        data = await self.transport.get(f"task-recordEstimate-{task_id}.json")
        rows = data.get("estimates")
        if isinstance(rows, dict):
            rows = list(rows.values())
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ApiError("Effort response must include an estimates collection")
        records: list[Effort] = []
        for row in rows:
            if not isinstance(row, dict):
                raise ApiError("Effort response must include an estimates collection")
            records.append(
                Effort.model_validate(
                    {
                        "id": row["id"],
                        "task_id": row["task"],
                        "account": row["account"],
                        "work_date": row["date"],
                        "hours": row["consumed"],
                        "remaining": row["left"],
                        "work": row.get("work") or "",
                    }
                )
            )
        return records

    async def add(self, task_id: int, value: EffortInput) -> None:
        await self.transport.post(
            f"task-recordEstimate-{task_id}.json",
            {
                "id[1]": "1",
                "dates[1]": value.work_date.isoformat(),
                "consumed[1]": str(value.hours),
                "left[1]": str(value.remaining),
                "work[1]": value.work,
            },
        )

    async def edit(self, effort_id: int, value: EffortInput) -> None:
        await self.transport.post(
            f"task-editEstimate-{effort_id}.json",
            {
                "date": value.work_date.isoformat(),
                "consumed": str(value.hours),
                "left": str(value.remaining),
                "work": value.work,
            },
        )
