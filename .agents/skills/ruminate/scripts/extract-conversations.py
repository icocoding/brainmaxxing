#!/usr/bin/env python3
"""Extract user and assistant messages from Claude Code or Codex conversation JSONL files.

Usage: extract-conversations.py <project-dir> <output-dir> [options]

Options:
  --codex-project DIR Use Codex rollouts from this Git project and its linked worktrees
  --checkpoint FILE Skip unchanged files from a prior review
  --next-checkpoint FILE Write a candidate checkpoint after extraction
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
import hashlib
import json
import os
import sys
import subprocess
import uuid
from functools import lru_cache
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


@lru_cache(maxsize=4096)
def git_common_dir(directory: Path):
    """Compare local Git identities, including worktrees outside the checkout."""
    if not directory.is_dir():
        return None
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=directory, capture_output=True, text=True, env=env,
        )
    except OSError:
        return None
    if result.returncode == 0:
        return Path(result.stdout.rstrip("\n")).resolve()
    return None


def belongs_to_project(meta, project):
    cwd = meta.get("cwd") if isinstance(meta, dict) else None
    if not isinstance(cwd, str) or "\x00" in cwd or not Path(cwd).is_absolute():
        return False
    try:
        directory = Path(cwd).resolve()
    except (OSError, RuntimeError):
        return False
    if directory == project:
        return True
    common = git_common_dir(project)
    if common is None:
        return False
    if directory.is_dir():
        return git_common_dir(directory) == common
    # A removed checkout cannot be identified by its path or a shared remote.
    try:
        key = str(uuid.UUID(meta.get("id") or meta.get("session_id")))
    except (ValueError, TypeError, AttributeError):
        return False
    receipt = common / "brainmaxxing" / "worktree-sessions" / key
    return receipt.is_file() and not receipt.is_symlink()


def read_metadata(stream):
    """Stop at the first session header, before parsing any conversation body."""
    for line in stream:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("type") == "session_meta":
            return record.get("payload")
        if isinstance(record, dict) and record.get("type") == "response_item":
            break
    return None


def extract_messages(fpath: Path, project: Path = None) -> list[str]:
    """Extract user and assistant text messages from a JSONL conversation file."""
    messages = []
    with open(fpath, encoding="utf-8", errors="replace") as f:
        if project is not None and not belongs_to_project(read_metadata(f), project):
            return []
        for line in f:
            try:
                d = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue

            if not isinstance(d, dict):
                continue
            if project is not None:
                if d.get("type") == "session_meta" and not belongs_to_project(d.get("payload"), project):
                    return []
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
                        help="Read Codex rollouts recursively, limited to this Git repository and its worktrees")
    parser.add_argument("--checkpoint", type=Path, help="Skip previously reviewed, unchanged Codex rollouts")
    parser.add_argument("--next-checkpoint", type=Path, help="Write a proposed checkpoint for promotion after review")
    args = parser.parse_args()
    if (args.checkpoint or args.next_checkpoint) and not args.codex_project:
        parser.error("checkpoints require --codex-project")
    if args.batches < 1:
        parser.error("--batches must be positive")
    project = args.codex_project.resolve() if args.codex_project else None
    if project and not project.is_dir():
        parser.error("--codex-project must be an existing directory")

    os.makedirs(args.output_dir, mode=0o700, exist_ok=True)
    if any(Path(args.output_dir).iterdir()):
        parser.error("use a fresh empty output directory")

    # Only matching, reviewed files are tracked. No transcript text is cached.
    scope = str(git_common_dir(project) or project) if project else ""
    state = {"version": 1, "scope": scope, "files": {}}
    if args.checkpoint and args.checkpoint.is_file():
        try:
            previous = json.loads(args.checkpoint.read_text(encoding="utf-8"))
            if (previous.get("version") == 1 and previous.get("scope") == scope
                    and isinstance(previous.get("files"), dict)):
                state["files"] = previous["files"]
        except (ValueError, AttributeError):
            print("Invalid checkpoint, performing a full scan", file=sys.stderr)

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
    skipped = 0
    for fpath in files:
        if args.checkpoint or args.next_checkpoint:
            stat = fpath.stat()
            key = hashlib.sha256(str(fpath.resolve()).encode()).hexdigest()
            fingerprint = [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]
            if state["files"].get(key) == fingerprint:
                skipped += 1
                continue
        messages = extract_messages(fpath, project)
        if messages:
            out_path = f"{args.output_dir}/{len(extracted):03d}_{fpath.stem}.txt"
            with open(out_path, "x", encoding="utf-8") as out:
                out.write("\n\n".join(messages))
            extracted.append(out_path)
            if args.next_checkpoint:
                state["files"][key] = fingerprint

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

    if args.next_checkpoint:
        with args.next_checkpoint.open("x", encoding="utf-8") as stream:
            json.dump(state, stream, sort_keys=True)
    if args.checkpoint:
        print(f"Skipped {skipped} unchanged reviewed conversations", file=sys.stderr)

    # Print output dir for the caller
    print(args.output_dir)


if __name__ == "__main__":
    main()
