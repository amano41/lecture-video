"""Match Markdown sections or PowerPoint notes to the visual slide order."""
import re
import unicodedata
from dataclasses import dataclass


@dataclass
class Script:
    label: str
    number: int
    lines: list[str]


def normalize(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def markdown_sections(path):
    sections = []
    heading, body, start = None, [], 1
    after_rule = False
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        h2 = re.fullmatch(r"##(?:[ \t]+(.+))?", line)
        if h2 or line == "---":
            if not (h2 and after_rule) and (body or heading is not None or after_rule):
                sections.append((heading, body, start))
            heading = h2.group(1) if h2 else None
            if h2 and not heading:
                raise ValueError(f"{path.name} (行{n}): 見出しが空です")
            body, start = [], n
            after_rule = h2 is None
        elif line.startswith("# ") and not sections and not body and heading is None:
            continue  # document title
        else:
            body.append(re.sub(r"^[-*+](?:\s+|$)", "", line))
            after_rule = False
    if body or heading is not None or after_rule:
        sections.append((heading, body, start))
    return sections


def match_script(path, pages, notes_doc=None):
    if notes_doc is None:
        sections = markdown_sections(path)
    else:
        sections = [(None, notes_doc.notes(i).splitlines(), i + 1)
                    for i in range(len(notes_doc.pages))]
    if len(sections) != len(pages):
        raise ValueError(f"{path}: 原稿は{len(sections)}枚、映像は{len(pages)}枚です")
    scripts, by_title = [], {}
    kinds = set()
    for page, (heading, body, start) in enumerate(sections, 1):
        location = f"{path.name} ({'スライド' if notes_doc else '行'}{start})"
        lines = [s.strip() for s in body if s.strip()]
        if not lines:
            raise ValueError(f"{location}: 原稿が空です")
        label = heading if heading is not None else f"スライド{page}"
        script = Script(label, page, lines)
        if heading is None:
            kind = "order"
        elif match := re.fullmatch(r"(?:スライド|slide)?(\d+)", normalize(heading), re.I):
            kind = "number"
            script.number = int(match[1])
            if scripts and script.number != scripts[-1].number + 1:
                raise ValueError(f"{location}: {heading} は連番ではありません")
        else:
            kind = "title"
            key = normalize(heading)
            if not key or key in by_title:
                raise ValueError(f"{location}: 空または重複したタイトル {heading!r}")
            by_title[key] = script
        scripts.append(script)
        kinds.add(kind)
        if len(kinds) > 1:
            raise ValueError(f"{location}: 原稿の区切り方を統一してください")
    if kinds == {"title"}:
        scripts = []
        seen = set()
        for i, page in enumerate(pages, 1):
            key = normalize(page.title)
            if not key or key in seen or key not in by_title:
                raise ValueError(f"映像{i}ページ: 空・重複・原稿未対応のタイトル {page.title!r}")
            seen.add(key)
            script = by_title[key]
            script.number = i
            scripts.append(script)
    return scripts
