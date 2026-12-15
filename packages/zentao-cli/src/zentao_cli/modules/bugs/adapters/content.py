"""Anti-corruption helpers for vendor HTML and attachment references."""

from __future__ import annotations

import re
from collections.abc import Sequence
from html import escape, unescape
from html.parser import HTMLParser
from typing import NamedTuple

from markdownify import markdownify

FILE_REFERENCE_PATTERN = re.compile(
    r"(?:\{(?P<brace_id>\d+)\.(?P<brace_ext>[a-zA-Z0-9]+)\}"
    r"|(?:/[^\"'\s>]*)?file-read-(?P<path_id>\d+)\.(?P<path_ext>[a-zA-Z0-9]+))",
    re.IGNORECASE,
)
IMAGE_TAG_PATTERN = re.compile(r"<img\b[^>]*\bsrc=[\"'](?P<src>[^\"']+)[\"'][^>]*>", re.I)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag in {"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def text(self) -> str:
        lines = [line.strip() for line in unescape("".join(self.parts)).splitlines()]
        return "\n".join(line for line in lines if line)


class SelectOption(NamedTuple):
    value: str
    label: str


class _SelectParser(HTMLParser):
    """Collect `<option value="...">label</option>` pairs from one vendor select."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.collected: list[SelectOption] = []
        self._value: str | None = None
        self._title = ""
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "option":
            return
        attributes = {key: value or "" for key, value in attrs}
        self._value = attributes.get("value", "")
        self._title = attributes.get("title", "")
        self._text = []

    def handle_endtag(self, tag: str) -> None:
        if tag != "option" or self._value is None:
            return
        text = " ".join("".join(self._text).split())
        # The empty-value option is the form placeholder, not an assignable account.
        if self._value:
            self.collected.append(SelectOption(self._value, text or self._title))
        self._value = None

    def handle_data(self, data: str) -> None:
        if self._value is not None:
            self._text.append(data)


def select_options(content: str) -> tuple[SelectOption, ...]:
    """Parse one vendor `<select>`; malformed or foreign markup yields no options."""

    parser = _SelectParser()
    try:
        parser.feed(content)
        parser.close()
    except Exception:  # HTMLParser can reject hostile markup; discovery degrades.
        return ()
    return tuple(parser.collected)


def file_references(content: str) -> tuple[tuple[int, str], ...]:
    """按出现顺序提取富文本中的文件引用并去重。"""
    seen: set[tuple[int, str]] = set()
    result: list[tuple[int, str]] = []
    for match in FILE_REFERENCE_PATTERN.finditer(content):
        file_id = match.group("brace_id") or match.group("path_id")
        extension = match.group("brace_ext") or match.group("path_ext")
        if file_id is None or extension is None:
            continue
        item = (int(file_id), extension.lower())
        if item not in seen:
            seen.add(item)
            result.append(item)
    return tuple(result)


def html_to_text(content: str) -> str:
    """保守提取富文本中的可见文字。"""
    without_images = IMAGE_TAG_PATTERN.sub("", content)
    parser = _TextExtractor()
    parser.feed(without_images)
    return parser.text()


def image_file_ids(content: str) -> tuple[int, ...]:
    """Only actual image src references count; an alt label is not a working image."""
    return tuple(
        dict.fromkeys(
            file_id
            for image in IMAGE_TAG_PATTERN.finditer(content)
            for file_id, _ in file_references(image.group("src"))
        )
    )


def html_to_markdown(content: str, attachment_dir: str = "attachments") -> str:
    """用成熟转换器保留链接、列表、表格、代码和图片等富文本语义。"""

    def image_link(file_id: str, extension: str) -> str:
        return f"![禅道附件 {file_id}]({attachment_dir}/{file_id}.{extension.lower()})"

    def replace_image(match: re.Match[str]) -> str:
        reference = FILE_REFERENCE_PATTERN.search(match.group("src"))
        if reference is None:
            return match.group(0)
        file_id = reference.group("brace_id") or reference.group("path_id")
        extension = reference.group("brace_ext") or reference.group("path_ext")
        return image_link(str(file_id), str(extension))

    rewritten = IMAGE_TAG_PATTERN.sub(replace_image, content)

    def replace_placeholder(match: re.Match[str]) -> str:
        if match.group("brace_id") is None:
            return match.group(0)
        return image_link(match.group("brace_id"), str(match.group("brace_ext")))

    rewritten = FILE_REFERENCE_PATTERN.sub(replace_placeholder, rewritten)
    result = markdownify(
        rewritten,
        heading_style="ATX",
        bullets="-",
        strip=["script", "style"],
    ).strip()
    # 禅道会把说明文字与一张或多张截图放在同一段中；导出时让每张图片独占一段，
    # 避免文字、图片挤在同一行，也让 Markdown 阅读器稳定呈现截图层级。
    result = re.sub(r"(?<!\n)[ \t]*(!\[)", r"\n\n\1", result)
    result = re.sub(r"\)[ \t\r\n]*(!\[)", r")\n\n\1", result)
    result = re.sub(r"\n{3,}", "\n\n", result)
    return f"{result}\n" if result else ""


def web_root(base_path: str) -> str:
    """Site prefix used in stored image URLs (ZenTao serves `/zentao/file-read-N.png`)."""

    return base_path.rstrip("/")


def image_paragraphs(image_ids: Sequence[int], root: str) -> str:
    """One standalone paragraph per uploaded image, as the comment path already did."""

    return "".join(
        f'<p><img src="{root}/file-read-{file_id}.png" /></p>' for file_id in image_ids
    )


def render_html_with_images(text: str, image_ids: Sequence[int], root: str) -> str:
    """Plain text as `<p>` lines plus one image paragraph per uploaded file.

    Shared by the comment and Bug-creation paths so both post byte-identical
    rich text; keep this the single definition of that wire format.
    """

    rendered = "".join(f"<p>{escape(line)}</p>" for line in text.split("\n"))
    return rendered + image_paragraphs(image_ids, root)


__all__ = [
    "SelectOption",
    "file_references",
    "html_to_markdown",
    "html_to_text",
    "image_file_ids",
    "image_paragraphs",
    "render_html_with_images",
    "select_options",
    "web_root",
]
