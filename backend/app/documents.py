import hashlib
import html as html_escape
import json
import re
import subprocess
from pathlib import Path

from bs4 import BeautifulSoup, Tag

from app.retrieval import IDENTIFIERS

PARSER_VERSION = "html-structure-v2"
SECTION = re.compile(r"^sect[1-6]$")


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def anchor_sources(root: Path) -> dict[str, str]:
    anchors = {}
    for directory in ["chapters", "appendices"]:
        for path in sorted((root / directory).rglob("*.adoc")):
            text = path.read_text()
            relative = str(path.relative_to(root))
            for anchor in re.findall(r"\[\[([^\],\s]+)(?:,[^\]]*)?\]\]", text):
                anchors.setdefault(anchor, relative)
            for name in re.findall(r"refpage=['\"]([^'\"]+)['\"]", text):
                anchors.setdefault(name, relative)
    return anchors


def split_block(text: str, maximum=5500):
    # A very long generated table/list can exceed an embedding model's input limit.
    # Keep each fragment tied to the same section and mark continuations explicitly.
    while len(text) > maximum:
        cut = text.rfind("\n", 0, maximum)
        if cut < maximum // 2:
            cut = text.rfind(" ", 0, maximum)
        if cut <= 0:
            cut = maximum
        yield text[:cut]
        text = text[cut:].lstrip()
    if text:
        yield text


def parse_html(
    path: Path,
    *,
    source: str,
    commit: str,
    profile: str,
    conditions: dict,
    anchors: dict,
    source_path="vkspec.adoc",
    include_rich_text=False,
) -> list[dict]:
    html = path.read_text()
    if re.search(r"Unresolved directive|include::[^\s]+\[|\{generated\}", html):
        raise ValueError(f"Unresolved generated content in {path.name}")
    soup = BeautifulSoup(html, "lxml")
    content = soup.select_one("#content") or soup.body
    if content is None:
        raise ValueError(f"Missing document body in {path.name}")
    for noise in content.select("script, style, .toc, .toc2, .nav, .footer"):
        noise.decompose()
    chunks = []
    blocks = content.select("p, pre, table, ul, ol, dl, .admonitionblock, .imageblock")
    selected = {id(block) for block in blocks}
    sections: dict[str, dict] = {}
    for block in blocks:
        if any(id(parent) in selected for parent in block.parents):
            continue
        parent = block.find_parent(class_=SECTION)
        heading = (
            parent.find(re.compile(r"^h[1-6]$"), recursive=False)
            if parent
            else content.find(re.compile(r"^h[1-6]$"))
        )
        title = heading.get_text(" ", strip=True) if heading else path.stem
        anchor = (
            (heading.get("id") if heading else None) or (parent.get("id") if parent else None) or ""
        )
        ancestors = [
            p
            for p in block.parents
            if isinstance(p, Tag) and any(SECTION.match(c) for c in p.get("class", []))
        ]
        hierarchy = []
        for ancestor in reversed(ancestors):
            h = ancestor.find(re.compile(r"^h[1-6]$"), recursive=False)
            if h:
                hierarchy.append(h.get_text(" ", strip=True))
        title = " / ".join(hierarchy) or title
        if block.name == "pre":
            raw = block.get_text("", strip=False).strip("\n")
        elif block.name == "table":
            raw = "\n".join(
                " | ".join(
                    cell.get_text(" ", strip=True)
                    for cell in row.find_all(["th", "td"], recursive=False)
                )
                for row in block.select("tr")
            )
        else:
            raw = block.get_text("\n" if block.name in ("ul", "ol", "dl") else " ", strip=True)
        image_notes = [
            f"[图片：{img.get('alt', '')}；图片内容未解析]" for img in block.select("img")
        ]
        raw += "\n" + "\n".join(image_notes) if image_notes else ""
        if not raw.strip():
            continue
        ids = [node["id"] for node in [block, *block.select("[id]")] if node.get("id")]
        absent_identifiers = [id for id in ids if IDENTIFIERS.fullmatch(id) and id not in raw]
        if absent_identifiers:
            raw = " ".join(absent_identifiers) + "\n" + raw
        section_key = anchor or title
        section = sections.setdefault(
            section_key,
            {
                "title": title,
                "anchor": anchor,
                "parts": [],
                "html": [],
                "ids": [],
                "references": [],
            },
        )
        section["parts"].append(raw)
        # Strip active markup at rendering time too. Only original document
        # structure is retained here; partial blocks fall back to escaped text.
        section["html"].append(str(block))
        section["ids"].extend(ids)
        section["references"].extend(
            link["href"][1:]
            for link in block.select('a[href^="#"]')
            if link.get("href", "")[1:] != anchor
        )
    for section in sections.values():
        body = "\n\n".join(section["parts"])
        source_file = next(
            (anchors[x] for x in [section["anchor"], *section["ids"]] if x in anchors), source_path
        )
        cursor = 0
        for index, part in enumerate(split_block(body)):
            start = body.index(part, cursor)
            end = start + len(part)
            cursor = end
            rich_parts = []
            offset = 0
            if include_rich_text:
                for raw, markup in zip(section["parts"], section["html"], strict=True):
                    block_end = offset + len(raw)
                    left, right = max(start, offset), min(end, block_end)
                    if left < right:
                        if left == offset and right == block_end:
                            rich_parts.append(markup)
                        else:
                            fragment = html_escape.escape(raw[left - offset : right - offset])
                            tag = "pre" if markup.startswith("<pre") else "p"
                            rich_parts.append(f"<{tag}>{fragment}</{tag}>")
                    offset = block_end + 2
            anchor = section["anchor"]
            url = (
                "https://docs.vulkan.org/spec/latest/chapters/"
                + Path(source_file).stem
                + ".html#"
                + anchor
                if source == "spec" and source_file.startswith("chapters/")
                else "https://docs.vulkan.org/refpages/latest/refpages/source/" + anchor + ".html"
                if source == "spec" and re.fullmatch(r"(?:vk|Vk)[A-Z]\w+", anchor)
                else "https://docs.vulkan.org/spec/latest/index.html#" + anchor
                if source == "spec"
                else "https://docs.vulkan.org/guide/latest/"
                + str(Path(source_file).with_suffix(".html")).removeprefix("chapters/")
                + "#"
                + anchor
            )
            chunks.append(
                {
                    "profile": profile,
                    "source": source,
                    "title": section["title"],
                    "text": part,
                    "metadata": {
                        **({"rich_html": "\n".join(rich_parts)} if include_rich_text else {}),
                        "commit": commit,
                        "path": source_file,
                        "anchor": anchor,
                        "official_url": url,
                        "conditions": conditions,
                        "identifiers": sorted(set(IDENTIFIERS.findall(part))),
                        "continuation": index > 0,
                        "references": list(dict.fromkeys(section["references"]))[:16],
                        "license": "CC-BY-4.0",
                        "copyright": "The Khronos Group Inc.",
                    },
                }
            )
    if not chunks:
        raise ValueError(f"No evidence extracted from {path.name}")
    return chunks


def load_prepared(prepared: Path, refs: Path, *, include_rich_text=False):
    manifest = json.loads((prepared / "manifest.json").read_text())
    if manifest.get("format") != 1 or not manifest.get("profiles"):
        raise ValueError("Unsupported or empty prepared manifest")
    for source, directory in [("spec", "Vulkan-Docs"), ("guide", "Vulkan-Guide")]:
        commit = subprocess.check_output(
            [
                "git",
                "-c",
                "safe.directory=" + str((refs / directory).resolve()),
                "-C",
                str(refs / directory),
                "rev-parse",
                "HEAD",
            ],
            text=True,
        ).strip()
        if commit != manifest["sources"][source]:
            raise ValueError(
                f"{directory} differs from the prepared snapshot; rebuild into a new output directory"
            )
    expected_files = manifest.get("files")
    if not expected_files:
        raise ValueError(
            "Prepared manifest has no integrity hashes; rebuild documents with the current script"
        )
    for relative, expected in expected_files.items():
        rendered = (prepared / relative).resolve()
        if not rendered.is_relative_to(prepared.resolve()):
            raise ValueError("Invalid rendered document path")
        if hashlib.sha256(rendered.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Rendered document integrity check failed: {relative}")
    anchors = anchor_sources(refs / "Vulkan-Docs")
    chunks = []
    for profile in manifest["profiles"]:
        path = (prepared / profile["html"]).resolve()
        if not path.is_relative_to(prepared.resolve()):
            raise ValueError("Invalid rendered document path")
        chunks.extend(
            parse_html(
                path,
                source="spec",
                commit=profile["spec_commit"],
                profile=profile["id"],
                conditions={
                    **{k: profile[k] for k in ["version", "extensions", "resolved_extensions"]},
                    "reference_only": profile.get("reference_only", False),
                },
                anchors=anchors,
                include_rich_text=include_rich_text,
            )
        )
    guide_root = prepared / manifest["guide_dir"] / "chapters"
    for path in sorted(guide_root.rglob("*.html")):
        original = "chapters/" + str(path.relative_to(guide_root).with_suffix(".adoc"))
        chunks.extend(
            parse_html(
                path,
                source="guide",
                commit=manifest["sources"]["guide"],
                profile="guide",
                conditions={"kind": "guide", "note": "指导性资料，适用条件以正文及规范为准"},
                anchors={},
                source_path=original,
                include_rich_text=include_rich_text,
            )
        )
    if not any(c["source"] == "guide" for c in chunks):
        raise ValueError("Guide rendering is missing")
    manifest["parser_version"] = PARSER_VERSION
    manifest["content_digest"] = digest(chunks)
    return manifest, chunks
