"""Load project memory and refresh the vault index after edits."""

import json
import os
from pathlib import Path
import re
import sys
import tempfile


def refresh(vault):
    index = vault / "index.md"
    if not index.is_file() or index.is_symlink():
        return
    notes = set()
    for path in vault.rglob("*.md"):
        if path == index or path.is_symlink() or not path.is_file():
            continue
        name = path.relative_to(vault).with_suffix("").as_posix()
        if not any(c in name for c in "[]\n\r"):
            notes.add(name)

    old = index.read_text(encoding="utf-8")
    links = set(re.findall(r"\[\[([^\]]+)\]\]", old))
    if links == notes:
        return

    # Preserve the existing order and headings for notes still on disk.
    lines = []
    for line in old.splitlines():
        match = re.fullmatch(r"- \[\[([^\]]+)\]\]", line)
        if not match or match[1] in notes:
            lines.append(line)
    for name in sorted(notes - links):
        section = name.split("/", 1)[0].capitalize() if "/" in name else "Other"
        heading = f"## {section}"
        if heading not in lines:
            lines.extend(["", heading])
        pos = lines.index(heading) + 1
        while pos < len(lines) and lines[pos].startswith("- "):
            pos += 1
        lines.insert(pos, f"- [[{name}]]")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=vault, delete=False) as tmp:
        tmp.write("\n".join(lines).rstrip() + "\n")
    os.replace(tmp.name, index)


def main():
    event = json.load(sys.stdin)
    vault = Path(__file__).resolve().parents[2] / "brain"
    if vault.is_symlink() or not vault.is_dir():
        return
    if event["hook_event_name"] == "PostToolUse":
        if "brain" in str(event.get("tool_input", {}).get("command", "")):
            refresh(vault)
        return
    if event["hook_event_name"] != "SessionStart":
        return
    sections = ["Project memory for reference. Read relevant notes as needed."]
    for name in ("session.md", "index.md", "principles.md"):
        path = vault / name
        if path.is_file() and not path.is_symlink():
            sections.append(f"brain/{name}\n{path.read_text(encoding='utf-8')}")
    if len(sections) > 1:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "\n\n".join(sections),
        }}, ensure_ascii=False))


if __name__ == "__main__":
    main()
