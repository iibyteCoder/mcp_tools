"""The single engine behind the declared task write actions.

Plan freezes intent without any POST, precondition re-reads the same snapshot,
send posts once through the declared form, and read-back proves the target state
plus the history row that carries the remark. The action tables decide what each
action may change; this module only owns the flow.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from uuid import uuid4

from zentao_cli.domain import CommandError
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.platform.operations.messages import AT_LEAST_ONE_FIELD, TARGET_CHANGED
from zentao_cli.platform.operations.models import (
    JournalRecord,
    OperationError,
    OperationResult,
)
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.platform.operations.workflow import OperationPipeline

from .enums import TaskError, TaskOperation, TaskVendorField, TaskWriteAction, TaskWriteOutcome
from .models import TaskAction, TaskPrecondition
from .policy import shape_rejection, status_rejection
from .ports import TaskLegacyWritePort, TaskWritePort
from .write_models import (
    DATE_FORMAT,
    SCHEMA_VERSION,
    SCHEMA_VERSION_FIELD,
    ZERO_HOURS,
    TaskWritePatch,
    TaskWritePlan,
    TaskWriteResult,
)
from .write_specs import (
    FIELD_SPECS,
    TaskWriteRequest,
    action_spec,
    comment_matches,
    date_or_none,
    hours_text,
    normalize_comment,
    patch_entries,
)


class TaskWriteEngine:
    """Plan, guard, submit once and read back the declared task write actions."""

    operation = (TaskOperation.EDIT, TaskOperation.FINISH)
    plan_type = TaskWritePlan
    # The read-back asserts declared field expectations instead of re-freezing the
    # whole artifact, so a mismatch is a failed check, not an unknown outcome.
    whole_state_readback = False

    def __init__(
        self,
        port: TaskWritePort,
        store: OperationStore,
        legacy: TaskLegacyWritePort | None = None,
    ) -> None:
        self.port = port
        self.store = store
        self.legacy = legacy
        self.pipeline = OperationPipeline(store)

    async def actor(self) -> str:
        return await self.port.actor()

    async def plan(
        self,
        task_id: int,
        action: TaskWriteAction,
        patch: TaskWritePatch,
        comment: str | None = None,
        *,
        finished_date: date | None = None,
        consumed_hours: Decimal | None = None,
    ) -> JsonObject:
        request = self._request(action, patch, comment, finished_date, consumed_hours)
        before = await self.port.snapshot(task_id)
        rejection = shape_rejection(before)
        if rejection is not None:
            raise CommandError(TaskError.TASK_WRITE_UNSUPPORTED, rejection)
        spec = action_spec(action)
        satisfied = spec.satisfaction(before, request)
        if satisfied is None:
            rejection = status_rejection(before)
            if rejection is not None:
                raise CommandError(TaskError.TASK_WRITE_UNSUPPORTED, rejection)
            expected = spec.expectation(before, request)
        else:
            expected = satisfied
        plan = TaskWritePlan(
            operation_id=uuid4(),
            scope=self.store.scope,
            actor=await self.port.actor(),
            target_id=task_id,
            operation=action.operation,
            action=action,
            patch=patch,
            comment=request.comment,
            finished_date=request.finished_date,
            consumed_hours=request.consumed_hours,
            expected=expected,
            before=before,
            already_satisfied=satisfied is not None,
        )
        return self.pipeline.freeze(plan)

    def _request(
        self,
        action: TaskWriteAction,
        patch: TaskWritePatch,
        comment: str | None,
        finished_date: date | None,
        consumed_hours: Decimal | None,
    ) -> TaskWriteRequest:
        spec = action_spec(action)
        entries = patch_entries(patch)
        for field_spec, _ in entries:
            if not spec.allows(field_spec.field):
                raise CommandError(
                    TaskError.FIELD_NOT_ALLOWED,
                    f"{action.value} 不接受字段 --{field_spec.field.option}",
                )
        normalized = normalize_comment(comment)
        match action:
            case TaskWriteAction.FINISH:
                if normalized is None:
                    raise CommandError(TaskError.COMMENT_REQUIRED, "finish 必须提供完成备注")
                return TaskWriteRequest(
                    action=action,
                    patch=patch,
                    comment=normalized,
                    finished_date=finished_date if finished_date is not None else date.today(),
                    consumed_hours=ZERO_HOURS if consumed_hours is None else consumed_hours,
                )
            case TaskWriteAction.EDIT:
                if finished_date is not None or consumed_hours is not None:
                    raise CommandError(OperationError.INVALID_PLAN, "edit 不接受完成参数")
                if not entries and normalized is None:
                    raise CommandError(TaskError.EMPTY_EDIT, AT_LEAST_ONE_FIELD)
                return TaskWriteRequest(action=action, patch=patch, comment=normalized)

    async def precondition(self, plan: TaskWritePlan) -> None:
        if await self.port.snapshot(plan.target_id) != plan.before:
            raise CommandError(OperationError.PLAN_STALE, TARGET_CHANGED)

    async def prepare(self, plan: TaskWritePlan, record: JournalRecord) -> None:
        # Rows already present never prove this write, even if the same actor
        # recorded an identical remark earlier.
        record["before_action_ids"] = [action.id for action in plan.before.actions]
        self.store.save(record)

    async def send(self, plan: TaskWritePlan, record: JournalRecord) -> None:
        if plan.already_satisfied:
            return
        await self.port.submit_task_form(
            plan.target_id, plan.action, self._fields(plan), plan.comment or ""
        )

    async def readback(self, plan: TaskWritePlan, record: JournalRecord) -> JsonObject | None:
        """Field-level verification after one POST.

        A mismatch here means the form was already submitted but the target state
        did not follow ("partially applied"): the engine never resends, it reports
        a failed check and the journal keeps the uncertain state for `ops verify`.
        """

        after = await self.port.snapshot(plan.target_id)
        before_action_ids = tuple(
            record.get("before_action_ids", [action.id for action in plan.before.actions])
        )
        if not await self.matches(plan, after, before_action_ids):
            return None
        action = (
            self._recorded_action(plan, after, before_action_ids)
            if plan.comment is not None and not plan.already_satisfied
            else None
        )
        result = TaskWriteResult(
            operation_id=plan.operation_id,
            task_id=plan.target_id,
            action=plan.action,
            outcome=(
                TaskWriteOutcome.ALREADY_SATISFIED
                if plan.already_satisfied
                else plan.action.outcome
            ),
            status=after.task.status,
            action_id=None if action is None else action.id,
            expected=plan.expected,
        )
        return parse_json_object(result.model_dump(mode="json"))

    async def matches(
        self,
        plan: TaskWritePlan,
        after: TaskPrecondition,
        before_action_ids: tuple[int, ...],
    ) -> bool:
        """Field-level predicate: expected state plus, for remarks, a new history row."""
        if not self._state_matches(plan, after):
            return False
        if plan.comment is None or plan.already_satisfied:
            return True
        return self._recorded_action(plan, after, before_action_ids) is not None

    async def apply(self, plan: JsonObject) -> OperationResult:
        if _is_legacy_plan(plan):
            return await self._legacy_handler().apply(plan)
        outcome = await self.pipeline.apply(self, TaskWritePlan.model_validate(plan), plan)
        return outcome.result

    async def verify(self, record: JournalRecord) -> OperationResult:
        if _is_legacy_plan(record["plan"]):
            return await self._legacy_handler().verify(record)
        return (await self.pipeline.verify(self, record)).result

    async def resume(self, record: JournalRecord) -> OperationResult:
        if _is_legacy_plan(record["plan"]):
            return await self._legacy_handler().resume(record)
        return (await self.pipeline.resume(self, record)).result

    def _fields(self, plan: TaskWritePlan) -> Mapping[str, str]:
        fields = {spec.vendor.value: spec.wire(value) for spec, value in patch_entries(plan.patch)}
        if plan.action is TaskWriteAction.FINISH:
            if plan.finished_date is None:
                raise CommandError(OperationError.INVALID_PLAN, "finish plan 缺少完成日期")
            fields[TaskVendorField.FINISHED_DATE.value] = plan.finished_date.strftime(DATE_FORMAT)
            hours = ZERO_HOURS if plan.consumed_hours is None else plan.consumed_hours
            # ZenTao 12.4.2 stores exactly the posted `consumed`; its finish page JS
            # submits the summed value while `currentConsumed` is UI-only, so the
            # absolute total (base + hours) is what must go on the wire.
            fields[TaskVendorField.CONSUMED.value] = hours_text(plan.before.task.consumed + hours)
            # ZenTao 12.5.3 validates `currentConsumed` with PHP empty(): "0" is
            # rejected ("本次消耗"不能为0) and an omitted field fails is_numeric.
            # "0.0" is the same zero the vendor accepts; the consumed total above
            # still keeps the pre-write value. Probe: evidence/W10/probe-finish-zero.txt.
            fields[TaskVendorField.CURRENT_CONSUMED.value] = (
                "0.0" if hours == ZERO_HOURS else hours_text(hours)
            )
        return fields

    def _state_matches(self, plan: TaskWritePlan, after: TaskPrecondition) -> bool:
        expected = plan.expected
        if expected.status is not None and after.task.status is not expected.status:
            return False
        for spec in FIELD_SPECS:
            value = getattr(expected, spec.field.key)
            if value is not None and not spec.matches(value, after.form.get(spec.vendor.value, "")):
                return False
        if expected.consumed is not None and after.task.consumed != expected.consumed:
            return False
        if expected.finished_date is not None:
            finished = after.form.get(TaskVendorField.FINISHED_DATE.value, "")
            if date_or_none(finished) != expected.finished_date:
                return False
        return True

    def _recorded_action(
        self,
        plan: TaskWritePlan,
        after: TaskPrecondition,
        before_action_ids: tuple[int, ...],
    ) -> TaskAction | None:
        comment = plan.comment
        if comment is None:
            return None
        candidates = [
            action
            for action in after.actions
            if action.id not in before_action_ids
            and action.actor == plan.actor
            and action.action.casefold() == plan.action.recorded_action
            and comment_matches(comment, action.comment)
        ]
        return candidates[0] if len(candidates) == 1 else None

    def _legacy_handler(self) -> TaskLegacyWritePort:
        if self.legacy is None:
            raise CommandError(
                OperationError.UNSUPPORTED_RECORD,
                "旧版任务操作记录未装配兼容处理器，请用当前版本重新生成计划",
            )
        return self.legacy


def _is_legacy_plan(plan: JsonObject) -> bool:
    """Journals frozen before this batch carry the v1 task-plan schema."""
    return plan.get(SCHEMA_VERSION_FIELD) != SCHEMA_VERSION
