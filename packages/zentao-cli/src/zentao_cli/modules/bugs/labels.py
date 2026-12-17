"""Chinese labels shared by Bug adapters and the Bug export documents.

Single definition point for every Bug label table: the vendor-facing detail
adapter and the document renderer both import from here, so a mapping can never
drift between the two readers. Keys stay the wire values (an enum member is a
``str`` subclass), so lookups by raw vendor payload text keep working.

This module is data only: no logic, no rendering, no I/O.
"""

from __future__ import annotations

from zentao_cli.modules.bugs.enums import BugActionType
from zentao_cli.modules.bugs.models import BugStatus
from zentao_cli.modules.bugs.resolution_models import Resolution

ACTION_LABELS: dict[str, str] = {
    BugActionType.OPENED: "创建",
    BugActionType.EDITED: "编辑",
    BugActionType.ASSIGNED: "指派",
    BugActionType.RESOLVED: "解决",
    BugActionType.CLOSED: "关闭",
    BugActionType.ACTIVATED: "激活",
    BugActionType.COMMENTED: "评论",
    BugActionType.UNLINKED_FROM_BUILD: "从版本移除",
    BugActionType.LINKED_TO_BUILD: "关联版本",
}

RESOLUTION_LABELS: dict[str, str] = {
    Resolution.FIXED: "已修复",
    Resolution.BY_DESIGN: "设计如此",
    Resolution.DUPLICATE: "重复 Bug",
    Resolution.EXTERNAL: "外部原因",
    Resolution.POSTPONED: "延期处理",
    Resolution.WILL_NOT_FIX: "不予解决",
    Resolution.NOT_REPRO: "无法重现",
}

STATUS_LABELS: dict[str, str] = {
    BugStatus.ACTIVE: "激活",
    BugStatus.RESOLVED: "已解决",
    BugStatus.CLOSED: "已关闭",
}

# Field name -> Chinese meaning for the rendered "字段（field）" column.
FIELD_LABELS: dict[str, str] = {
    "assignedTo": "指派给",
    "status": "状态",
    "resolution": "解决方案",
    "resolvedBy": "解决者",
    "resolvedDate": "解决时间",
    "resolvedBuild": "解决版本",
    "openedBuild": "发现版本",
    "activatedDate": "激活时间",
    "activatedCount": "激活次数",
    "closedBy": "关闭者",
    "closedDate": "关闭时间",
    "confirmed": "已确认",
    "testtask": "测试单",
    "title": "Bug 名称",
    "pri": "优先级",
    "severity": "严重程度",
}

__all__ = ["ACTION_LABELS", "FIELD_LABELS", "RESOLUTION_LABELS", "STATUS_LABELS"]
