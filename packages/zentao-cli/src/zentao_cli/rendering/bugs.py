"""Jinja2 bug evidence rendering."""

from __future__ import annotations

from jinja2 import Environment, PackageLoader, StrictUndefined

from zentao_cli.modules.bugs.adapters.detail import RESOLUTION_LABELS
from zentao_cli.modules.bugs.enums import BugExportDocument
from zentao_cli.modules.bugs.models import BugAction, BugDetail
from zentao_cli.modules.catalog.models import EntityReference, PersonReference

FIELD_LABELS = {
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


def _person(person: PersonReference | None) -> str:
    if person is None:
        return "-"
    return f"{person.name}（{person.account}）" if person.name else person.account or "-"


def _entity(entity: EntityReference | None) -> str:
    if entity is None:
        return "-"
    if entity.name and entity.id not in (None, ""):
        return f"{entity.name}（ID: {entity.id}）"
    return entity.name or str(entity.id or "-")


def _cell(value: object) -> str:
    """转义 Markdown 表格控制字符，同时保留多行内容。"""
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\r\n", "<br>")
        .replace("\n", "<br>")
    )


def _field(field: str) -> str:
    """中文含义与禅道原字段名同时展示，避免歧义。"""
    label = FIELD_LABELS.get(field)
    return f"{label}（{field}）" if label else field


def _value(value: str) -> str:
    """空值使用明确符号，防止和渲染遗漏混淆。"""
    return value if value else "∅（空）"


def _description(content: str) -> str:
    """把禅道约定的方括号段落提升为真正的 Markdown 章节。"""
    replacements = {
        "[步骤]": "### 复现步骤",
        "[结果]": "### 实际结果",
        "[期望]": "### 期望结果",
    }
    lines = [replacements.get(line.strip(), line) for line in content.splitlines()]
    return "\n".join(lines).strip()


def _blockquote(content: str) -> str:
    """把多行评论呈现为一个连续的缩进内容块。"""
    return "\n".join(">" if not line else f"> {line}" for line in content.splitlines())


def _action(action: BugAction) -> str:
    """按禅道页面语序生成简洁且保留原值的动作描述。"""
    if action.action == "opened":
        return "创建"
    if action.action == "assigned":
        target = _person(action.target) if action.target else action.extra_text or action.extra
        return f"指派给 **{target or '未知人员'}**"
    if action.action == "resolved":
        code = action.extra_text or action.extra
        label = RESOLUTION_LABELS.get(code, code or "未注明")
        return f"解决，方案为 **{label}**（`{code or 'unknown'}`）"
    if action.action == "unlinkedfrombuild":
        return f"从版本 **{action.extra_text or action.extra or '未知版本'}** 移除"
    if action.action == "linked2build":
        return f"关联版本 **{action.extra_text or action.extra or '未知版本'}**"
    if action.action == "activated":
        return "激活"
    if action.action == "commented":
        return "添加评论"
    if action.action == "edited":
        return "编辑"
    if action.action == "closed":
        return "关闭"
    suffix = f"，附加信息为 **{action.extra_text}**" if action.extra_text else ""
    return f"执行 **{action.action_label or action.action or '未知操作'}**{suffix}"


_ENVIRONMENT = Environment(
    loader=PackageLoader("zentao_cli", "templates"),
    autoescape=False,  # 输出目标是 Markdown，动态表格值由 cell 过滤器处理。
    undefined=StrictUndefined,
    keep_trailing_newline=True,
    trim_blocks=True,
    lstrip_blocks=True,
)
_ENVIRONMENT.filters.update(
    person=_person,
    entity=_entity,
    cell=_cell,
    field=_field,
    value=_value,
    description=_description,
    blockquote=_blockquote,
    action=_action,
)
_TEMPLATES = {
    name: _ENVIRONMENT.get_template(f"{name}.j2")
    for name in (
        BugExportDocument.README,
        BugExportDocument.DESCRIPTION,
        BugExportDocument.TIMELINE,
    )
}


def render_bug_documents(detail: BugDetail) -> dict[BugExportDocument, str]:
    """分别渲染分诊入口、复现信息和操作时间线。"""
    metadata = detail.metadata()
    return {
        name: template.render(bug=detail, metadata=metadata)
        for name, template in _TEMPLATES.items()
    }


__all__ = ["render_bug_documents"]
