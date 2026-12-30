#!/usr/bin/env python3
"""Extract user and assistant messages from Claude Code or Codex conversation JSONL files.

Usage: extract-conversations.py <project-dir> <output-dir> [options]

Options:
  --codex-project DIR Use Codex rollouts from exactly this project
  --batches N        Number of batch manifests to create (default: 5)
  --from YYYY-MM-DD  Include conversations modified on or after this date
  --to YYYY-MM-DD    Include conversations modified on or before this date
  --min-size BYTES   Minimum file size in bytes (default: 500)

Date filters are composable:
  --from 2026-02-13 --to 2026-02-13   Exactly Feb 13
  --from 2026-02-13                    Feb 13 onwards
  --to 2026-02-13                      Up to and including Feb 13

Output:
  <output-dir>/000_<uuid>.txt  — extracted messages per conversation
  <output-dir>/batches/batch_0.txt ... batch_N.txt — file lists for each batch
"""

import argparse
import json
import os
import sys
from pathlib import Path
from datetime import date, datetime


def codex_message(record):
    """Keep only visible conversation messages, excluding tool and reasoning events."""
    if record.get("type") != "response_item":
        return {}
    item = record.get("payload", {})
    if not isinstance(item, dict) or item.get("type") != "message" or item.get("role") not in ("user", "assistant"):
        return {}
    if not isinstance(item.get("content"), list):
        return {}
    blocks = [
        {"type": "text", "text": block["text"]}
        for block in item.get("content", [])
        if isinstance(block, dict) and block.get("type") in ("input_text", "output_text")
        and isinstance(block.get("text"), str)
    ]
    return {"type": item["role"], "message": {"content": blocks}}


def extract_messages(fpath: Path, project: Path = None) -> list[str]:
    """Extract user and assistant text messages from a JSONL conversation file."""
    messages = []
    matched = project is None
    with open(fpath, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue

            if not isinstance(d, dict):
                continue
            if project is not None:
                if d.get("type") == "session_meta":
                    meta = d.get("payload")
                    cwd = meta.get("cwd") if isinstance(meta, dict) else None
                    if not isinstance(cwd, str) or not cwd or Path(cwd).resolve() != project:
                        return []
                    matched = True
                    continue
                if not matched:
                    continue
                d = codex_message(d)
            msg_type = d.get("type", "")
            msg = d.get("message", {})
            if not isinstance(msg, dict):
                continue

            content = msg.get("content", "")
            texts = []
            if isinstance(content, str):
                texts.append(content)
            elif isinstance(content, list):
                for c in content:
                    if isinstance(c, dict) and c.get("type") == "text":
                        texts.append(c["text"])

            for t in texts:
                if not isinstance(t, str):
                    continue
                clean = t.strip()
                if not clean or (project is None and len(clean) <= 10):
                    continue
                # Skip system-reminder-only messages
                if clean.startswith("<system-reminder>") and clean.endswith("</system-reminder>"):
                    continue
                if project is not None and clean.startswith((
                    "<environment_context>", "<skills_instructions>",
                    "<permissions instructions>", "# AGENTS.md instructions",
                )):
                    continue

                if msg_type == "user" and not d.get("isMeta"):
                    messages.append(f"[USER]: {t[:3000]}")
                elif msg_type == "assistant":
                    messages.append(f"[ASSISTANT]: {t[:800]}")

    return messages


def file_mod_date(fpath: str) -> date:
    """Return the modification date of a file."""
    return datetime.fromtimestamp(os.path.getmtime(fpath)).date()


def main():
    parser = argparse.ArgumentParser(
        description="Extract messages from Claude Code or Codex conversation JSONL files."
    )
    parser.add_argument("project_dir", help="Directory containing .jsonl conversation files")
    parser.add_argument("output_dir", help="Directory to write extracted conversations")
    parser.add_argument("--batches", type=int, default=5, help="Number of batch manifests (default: 5)")
    parser.add_argument("--from", dest="from_date", type=date.fromisoformat,
                        help="Include conversations modified on or after this date (YYYY-MM-DD)")
    parser.add_argument("--to", dest="to_date", type=date.fromisoformat,
                        help="Include conversations modified on or before this date (YYYY-MM-DD)")
    parser.add_argument("--min-size", type=int, default=500,
                        help="Minimum file size in bytes (default: 500)")

    parser.add_argument("--codex-project", type=Path,
                        help="Read Codex rollouts recursively, limited to this exact project root")
    args = parser.parse_args()
    if args.batches < 1:
        parser.error("--batches must be positive")
    project = args.codex_project.resolve() if args.codex_project else None
    if project and not project.is_dir():
        parser.error("--codex-project must be an existing directory")

    os.makedirs(args.output_dir, mode=0o700, exist_ok=True)
    if any(Path(args.output_dir).iterdir()):
        parser.error("use a fresh empty output directory")

    # Find conversation files, applying size and date filters
    files = []
    root = Path(args.project_dir)
    candidates = root.rglob("rollout-*.jsonl") if project else root.glob("*.jsonl")
    for f in candidates:
        if f.is_symlink() or not f.is_file():
            continue
        if os.path.getsize(f) < args.min_size:
            continue
        if args.from_date or args.to_date:
            mod = file_mod_date(f)
            if args.from_date and mod < args.from_date:
                continue
            if args.to_date and mod > args.to_date:
                continue
        files.append(f)

    files.sort(key=os.path.getmtime, reverse=True)

    date_desc = ""
    if args.from_date and args.to_date:
        date_desc = f" (from {args.from_date} to {args.to_date})"
    elif args.from_date:
        date_desc = f" (from {args.from_date})"
    elif args.to_date:
        date_desc = f" (to {args.to_date})"
    print(f"Scanning {len(files)} candidate files{date_desc}", file=sys.stderr)

    # Extract messages
    extracted = []
    for fpath in files:
        messages = extract_messages(fpath, project)
        if messages:
            out_path = f"{args.output_dir}/{len(extracted):03d}_{fpath.stem}.txt"
            with open(out_path, "x", encoding="utf-8") as out:
                out.write("\n\n".join(messages))
            extracted.append(out_path)

    print(f"Extracted {len(extracted)} conversations with content", file=sys.stderr)

    # Create batch manifests
    batch_dir = f"{args.output_dir}/batches"
    os.makedirs(batch_dir, exist_ok=True)
    batch_size = max(1, (len(extracted) + args.batches - 1) // args.batches)

    for b in range(args.batches):
        batch_files = extracted[b * batch_size : (b + 1) * batch_size]
        if not batch_files:
            continue
        manifest = f"{batch_dir}/batch_{b}.txt"
        with open(manifest, "x") as mf:
            mf.write("\n".join(batch_files) + "\n")
        print(f"Batch {b}: {len(batch_files)} conversations", file=sys.stderr)

    # Print output dir for the caller
    print(args.output_dir)


if __name__ == "__main__":
    main()
