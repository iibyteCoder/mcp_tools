"""U4: PNG attachments on creation, sharing the comment upload state machine."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import httpx
import pytest

from zentao_cli.domain import CommandError, IdentitySummary
from zentao_cli.modules.bugs.adapters.content import (
    image_paragraphs,
    render_html_with_images,
    web_root,
)
from zentao_cli.modules.bugs.adapters.legacy import LegacyBugAdapter
from zentao_cli.modules.bugs.creation import BugCreateService
from zentao_cli.modules.bugs.creation_models import (
    BugCreateDraft,
    BugFormOptions,
    BugModuleOption,
    FormOption,
)
from zentao_cli.modules.bugs.models import (
    AttachmentReference,
    BugContext,
    BugDetail,
    BugLifecycle,
    BugSummary,
)
from zentao_cli.modules.catalog.models import EntityReference, PersonReference
from zentao_cli.platform.operations.models import OperationError
from zentao_cli.platform.operations.store import OperationStore

PRODUCT_ID = 62
PROJECT_ID = 369
TITLE = "[U4] 创建附件验证"
STEPS = "[步骤]\n1. 打开页面\n[期望]\n可提交"
ACCOUNT = "operator"
CREATED_ID = 9001
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 24


def png_file(directory: Path, name: str, content: bytes = PNG) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(content)
    return path


def form_options() -> BugFormOptions:
    return BugFormOptions(
        modules=(BugModuleOption(id=0, name="/"),),
        types=(FormOption(value="codeerror", label="代码错误"),),
        versions=(FormOption(value="trunk", label="主干"),),
        severities=tuple(FormOption(value=str(i), label=str(i)) for i in (1, 2, 3, 4)),
        priorities=tuple(FormOption(value=str(i), label=str(i)) for i in (1, 2, 3, 4)),
    )


def draft(**overrides: object) -> BugCreateDraft:
    values: dict[str, object] = {
        "product_id": PRODUCT_ID,
        "project_id": PROJECT_ID,
        "title": TITLE,
        "steps": STEPS,
    }
    values.update(overrides)
    return BugCreateDraft.model_validate(values)


def created_detail(*, image_ids: tuple[int, ...], with_attachments: bool) -> BugDetail:
    steps = "<p>[步骤]</p>" + image_paragraphs(image_ids, "/zentao")
    attachments = (
        tuple(
            AttachmentReference(id=file_id, extension="png", title=f"{file_id}.png")
            for file_id in image_ids
        )
        if with_attachments
        else ()
    )
    return BugDetail(
        id=CREATED_ID,
        title=TITLE,
        status="active",
        severity=3,
        priority=3,
        bug_type="codeerror",
        steps=steps,
        steps_text="[步骤]",
        context=BugContext(product=EntityReference(id=PRODUCT_ID)),
        lifecycle=BugLifecycle(
            opened_by=PersonReference(account=ACCOUNT),
            assigned_to=PersonReference(account="chenw"),
        ),
        attachments=attachments,
        actions=(),
        fields={},
        raw={},
    )


class Gateway:
    backend_name = "legacy"

    def __init__(
        self,
        *,
        upload_error: bool = False,
        with_attachments: bool = True,
        uploaded_ids: tuple[int, ...] = (11, 12),
    ) -> None:
        self.upload_error = upload_error
        self.with_attachments = with_attachments
        self.uploaded_ids = uploaded_ids
        self.uploads = 0
        self.writes = 0
        self.payloads: list[dict[str, object]] = []

    async def me(self) -> IdentitySummary:
        return IdentitySummary(account=ACCOUNT, display_name="Operator")

    async def form_options(self, product_id: int, project_id: int | None) -> BugFormOptions:
        return form_options()

    async def assignables(
        self, product_id: int, project_id: int | None
    ) -> tuple[PersonReference, ...]:
        return (PersonReference(account="chenw", name="陈薇"),)

    async def create_page_builds(
        self, product_id: int, branch: str, module_id: int, project_id: int
    ) -> tuple[str, ...]:
        return ("trunk", "296")

    async def bugs(self, query: object = None) -> tuple[BugSummary, ...]:
        return ()

    async def bug(self, bug_id: int) -> BugDetail:
        return created_detail(
            image_ids=self.uploaded_ids, with_attachments=self.with_attachments
        )

    async def upload_image(self, name: str, content: bytes, uid: str) -> dict[str, object]:
        assert re.fullmatch(r"[a-f0-9]{32}", uid)
        self.uploads += 1
        if self.upload_error:
            raise httpx.ReadTimeout("upload timed out")
        return {"id": self.uploaded_ids[self.uploads - 1], "extension": "png"}

    async def create_bug(self, payload: dict[str, object]) -> dict[str, object]:
        self.writes += 1
        self.payloads.append(payload)
        return {
            "status": "success",
            "result": "success",
            "locate": f"/zentao/bug-view-{CREATED_ID}.html",
        }


def service(tmp_path: Path, gateway: Gateway) -> BugCreateService:
    return BugCreateService(gateway, OperationStore(tmp_path, ACCOUNT))


class _Session:
    class http:  # noqa: N801 - minimal stand-in for the session client
        base_url = httpx.URL("http://192.168.1.244/zentao")

    def session_params(self) -> dict[str, str]:
        return {}


def test_comment_rendering_is_byte_identical() -> None:
    adapter = LegacyBugAdapter(_Session())  # type: ignore[arg-type]

    assert adapter._render_comment("a\n\nb", ()) == "<p>a</p><p></p><p>b</p>"
    assert adapter._render_comment("a\n\nb", (7, 8)) == (
        "<p>a</p><p></p><p>b</p>"
        '<p><img src="/zentao/file-read-7.png" /></p>'
        '<p><img src="/zentao/file-read-8.png" /></p>'
    )
    # The shared helper is the single definition of that wire format.
    assert render_html_with_images("a\n\nb", (7, 8), "/zentao") == adapter._render_comment(
        "a\n\nb", (7, 8)
    )
    assert web_root("/zentao/") == "/zentao"
    assert image_paragraphs((), "/zentao") == ""


@pytest.mark.asyncio
async def test_plan_freezes_evidence_hashes(tmp_path) -> None:
    first = png_file(tmp_path / "img", "one.png")
    second = png_file(tmp_path / "img", "two.png", PNG + b"x")
    gateway = Gateway()

    plan = await service(tmp_path / "store", gateway).plan(
        draft(), (first, second)
    )

    evidence = plan.precondition.evidence
    assert [item.name for item in evidence] == ["one.png", "two.png"]
    assert evidence[0].sha256 == hashlib.sha256(first.read_bytes()).hexdigest()
    assert evidence[1].sha256 == hashlib.sha256(second.read_bytes()).hexdigest()
    assert all(item.extension == "png" for item in evidence)
    assert gateway.uploads == 0 and gateway.writes == 0


@pytest.mark.asyncio
async def test_non_png_image_is_rejected(tmp_path) -> None:
    bad = tmp_path / "bug.jpg"
    bad.write_bytes(b"\xff\xd8\xff" + b"0" * 16)

    with pytest.raises(CommandError) as error:
        await service(tmp_path / "store", Gateway()).plan(draft(), (bad,))

    assert error.value.code == "INVALID_BUG_DRAFT"


@pytest.mark.asyncio
async def test_too_many_images_are_rejected(tmp_path) -> None:
    images = tuple(png_file(tmp_path / "img", f"{index}.png") for index in range(11))

    with pytest.raises(CommandError) as error:
        await service(tmp_path / "store", Gateway()).plan(draft(), images)

    assert error.value.code == "INVALID_BUG_DRAFT"


@pytest.mark.asyncio
async def test_upload_failure_before_submit_reports_not_submitted(tmp_path) -> None:
    image = png_file(tmp_path / "img", "one.png")
    gateway = Gateway(upload_error=True)
    flow = service(tmp_path / "store", gateway)
    plan = await flow.plan(draft(), (image,))

    with pytest.raises(CommandError) as error:
        await flow.apply(plan)

    assert error.value.code == OperationError.NOT_SUBMITTED
    assert gateway.writes == 0
    assert error.value.details.get("bug_created") is False


@pytest.mark.asyncio
async def test_apply_uploads_then_embeds_images_and_verifies(tmp_path) -> None:
    first = png_file(tmp_path / "img", "one.png")
    second = png_file(tmp_path / "img", "two.png", PNG + b"x")
    gateway = Gateway()
    flow = service(tmp_path / "store", gateway)
    plan = await flow.plan(draft(), (first, second))

    result = await flow.apply(plan)

    assert gateway.uploads == 2 and gateway.writes == 1
    document = gateway.payloads[0]
    assert document["images"] == [11, 12]
    assert re.fullmatch(r"[a-f0-9]{32}", str(document["uid"]))
    # The adapter owns the wire form; it appends the image paragraphs.
    assert document["steps"] == "<p>[步骤]</p><p>1. 打开页面</p><p>[期望]</p><p>可提交</p>"
    assert result["outcome"] == "created"
    assert result["bug_id"] == CREATED_ID


@pytest.mark.asyncio
async def test_adapter_posts_uid_and_file_ids_with_embedded_images(tmp_path) -> None:
    from urllib.parse import parse_qs

    from zentao_cli.modules.bugs.adapters.creation import LegacyBugCreationAdapter

    seen: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(
            200,
            json={
                "status": "success",
                "result": "success",
                "locate": f"/zentao/bug-view-{CREATED_ID}.html",
            },
        )

    class Session:
        def __init__(self) -> None:
            self.http = httpx.AsyncClient(
                base_url="http://zentao.test/zentao/",
                transport=httpx.MockTransport(handler),
            )

        def session_params(self) -> dict[str, str]:
            return {}

    session = Session()
    adapter = LegacyBugCreationAdapter(session)  # type: ignore[arg-type]
    payload = {
        "product": "62",
        "project": "369",
        "module": "0",
        "branch": "trunk",
        "title": TITLE,
        "steps": "<p>[步骤]</p>",
        "type": "codeerror",
        "severity": "3",
        "pri": "3",
        "status": "active",
        "uid": "a" * 32,
        "images": [11, 12],
    }

    await adapter.create_bug(payload)  # type: ignore[arg-type]
    await session.http.aclose()

    form = parse_qs(seen[0].decode("ascii"), keep_blank_values=True)
    assert form["uid"] == ["a" * 32]
    assert form["files[]"] == ["11", "12"]
    assert form["status"] == ["active"]
    assert form["steps"] == [
        "<p>[步骤]</p>"
        '<p><img src="/zentao/file-read-11.png" /></p>'
        '<p><img src="/zentao/file-read-12.png" /></p>'
    ]
    assert "os" not in form and "browser" not in form and "story" not in form


@pytest.mark.asyncio
async def test_missing_attachment_makes_readback_unknown_and_never_resends(
    tmp_path,
) -> None:
    image = png_file(tmp_path / "img", "one.png")
    gateway = Gateway(with_attachments=False, uploaded_ids=(11,))
    flow = service(tmp_path / "store", gateway)
    plan = await flow.plan(draft(), (image,))

    with pytest.raises(CommandError) as error:
        await flow.apply(plan)
    assert error.value.code == OperationError.OUTCOME_UNKNOWN
    assert gateway.writes == 1

    with pytest.raises(CommandError):
        await flow.apply(plan)
    assert gateway.writes == 1


@pytest.mark.asyncio
async def test_plan_without_images_keeps_previous_wire_form(tmp_path) -> None:
    gateway = Gateway()
    flow = service(tmp_path / "store", gateway)
    plan = await flow.plan(draft())

    await flow.apply(plan)

    assert gateway.uploads == 0
    document = gateway.payloads[0]
    assert "uid" not in document and "images" not in document
    assert document["steps"] == "<p>[步骤]</p><p>1. 打开页面</p><p>[期望]</p><p>可提交</p>"
