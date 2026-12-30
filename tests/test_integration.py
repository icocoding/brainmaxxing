import json
import uuid
import io
import runpy
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXTRACT = ROOT / ".agents/skills/ruminate/scripts/extract-conversations.py"


class Integration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.brain = self.root / "brain"
        self.brain.mkdir()

    def hook(self, event, command=""):
        result = subprocess.run(
            [sys.executable, self.root / ".codex/hooks/brain.py"],
            input=json.dumps({"hook_event_name": event, "tool_input": {"command": command}}),
            text=True, capture_output=True, check=True, cwd=self.brain,
        )
        return result.stdout

    def test_hooks(self):
        shutil.copytree(ROOT / ".codex", self.root / ".codex")
        index = self.brain / "index.md"
        index.write_text("# Brain\n\n## Other\n- [[old]]\n")
        session = self.brain / "session.md"
        session.write_text("项目约定", encoding="utf-8")
        (self.brain / "principles.md").write_text("Core rules")
        self.hook("PostToolUse", "git status")
        self.assertIn("[[old]]", index.read_text())
        self.hook("PostToolUse", "touch brain/session.md")
        self.assertNotIn("[[old]]", index.read_text())
        self.assertIn("[[session]]", index.read_text())
        first = index.stat().st_mtime_ns
        self.hook("PostToolUse", "cat brain/index.md")
        self.assertEqual(first, index.stat().st_mtime_ns)
        output = json.loads(self.hook("SessionStart"))["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "SessionStart")
        for value in ("项目约定", "Core rules", "[[session]]"):
            self.assertIn(value, output["additionalContext"])
        session.unlink()
        self.hook("PostToolUse", "rm brain/session.md")
        self.assertNotIn("[[session]]", index.read_text())

    def extract(self, *args):
        out = self.root / "out"
        subprocess.run([sys.executable, EXTRACT, self.root, out, "--min-size", "0", *args],
                       check=True, capture_output=True)
        files = list(out.glob("*.txt"))
        self.assertEqual(len(files), 1)
        self.assertEqual((out / "batches/batch_0.txt").read_text().splitlines(), [str(files[0])])
        return files[0].read_text(encoding="utf-8")

    def test_codex_project_isolation(self):
        def event(kind, **payload):
            return json.dumps({"type": kind, "payload": payload})

        def message(role, text):
            kind = "input_text" if role == "user" else "output_text"
            return event("response_item", type="message", role=role,
                         content=[{"type": kind, "text": text}])

        folder = self.root / "2026/01/02"
        folder.mkdir(parents=True)
        for key, cwd in [("mine", self.root), ("other", self.brain), ("unknown", None)]:
            records = [
                event("session_meta", cwd=str(cwd)) if cwd else "invalid",
                message("developer", "hidden instructions"),
                message("user", "<environment_context>hidden"),
                message("user", key),
                event("response_item", type="function_call_output", output="hidden"),
                message("assistant", "好的"),
            ]
            (folder / f"rollout-{key}.jsonl").write_text("\n".join(records))
        self.assertEqual(self.extract("--codex-project", self.root), "[USER]: mine\n\n[ASSISTANT]: 好的")

    def test_git_project_and_worktrees(self):
        def git(directory, *args):
            subprocess.run(["git", *args], cwd=directory, capture_output=True, check=True)

        project = self.root / "project"
        project.mkdir()
        git(project, "init")
        git(project, "-c", "user.name=Tester", "-c", "user.email=test@example.org",
            "commit", "--allow-empty", "-m", "initial")
        worktrees = project / ".worktrees"
        worktrees.mkdir()
        noodle = worktrees / "cook"
        external = self.root / "external"
        for path in (noodle, external):
            git(project, "worktree", "add", "--detach", str(path))
        child = noodle / "src"
        child.mkdir()
        nested = project / "nested"
        nested.mkdir()
        git(nested, "init")
        sibling = self.root / "project-other"
        sibling.mkdir()
        git(sibling, "init")
        sessions = self.root / "sessions"
        sessions.mkdir()
        subdir = project / "src"
        subdir.mkdir()
        accepted = (project, subdir, noodle, child, external)
        for i, cwd in enumerate((*accepted, nested, sibling, self.root / "missing")):
            meta = {"type": "session_meta", "payload": {"cwd": str(cwd)}}
            message = {"type": "response_item", "payload": {"type": "message", "role": "user",
                       "content": [{"type": "input_text", "text": str(i)}]}}
            (sessions / f"rollout-{i}.jsonl").write_text(json.dumps(meta) + "\n" + json.dumps(message))
        for selected in (project, noodle):
            out = self.root / ("out-" + selected.name)
            subprocess.run([sys.executable, EXTRACT, sessions, out, "--min-size", "0",
                            "--codex-project", selected], check=True, capture_output=True)
            self.assertEqual({file.read_text() for file in out.glob("*.txt")},
                             {f"[USER]: {i}" for i in range(len(accepted))})

    def test_removed_worktree(self):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

        git("init")
        git("-c", "user.name=Tester", "-c", "user.email=test@example.org",
            "commit", "--allow-empty", "-m", "initial")
        linked = self.root / "cook"
        git("worktree", "add", "--detach", str(linked))
        shutil.copytree(ROOT / ".codex", linked / ".codex")
        (linked / "brain").mkdir()
        session_id = str(uuid.uuid4())
        event = {"hook_event_name": "SessionStart", "session_id": session_id}
        subprocess.run([sys.executable, linked / ".codex/hooks/brain.py"],
                       input=json.dumps(event), text=True, check=True)
        git("worktree", "remove", "--force", str(linked))
        for key in (session_id, str(uuid.uuid4())):
            header = {"type": "session_meta", "payload": {"id": key, "cwd": str(linked)}}
            msg = {"type": "response_item", "payload": {"type": "message", "role": "user",
                   "content": [{"type": "input_text", "text": key}]}}
            (self.root / f"rollout-{key}.jsonl").write_text(json.dumps(header) + "\n" + json.dumps(msg))
        self.assertEqual(self.extract("--codex-project", self.root), "[USER]: " + session_id)

    def test_metadata_only(self):
        read = runpy.run_path(str(EXTRACT))["read_metadata"]
        stream = io.StringIO('{"type":"session_meta","payload":{"cwd":"/other"}}\nbody')
        self.assertEqual(read(stream), {"cwd": "/other"})
        self.assertEqual(stream.read(), "body")

    def test_incremental_review(self):
        def write(name, text):
            header = {"type": "session_meta", "payload": {"cwd": str(self.root)}}
            msg = {"type": "response_item", "payload": {"type": "message", "role": "user",
                   "content": [{"type": "input_text", "text": text}]}}
            (self.root / f"rollout-{name}.jsonl").write_text(json.dumps(header) + "\n" + json.dumps(msg))

        def scan(name, *args):
            output = self.root / name
            subprocess.run([sys.executable, EXTRACT, self.root, output, "--min-size", "0",
                            "--codex-project", self.root, *args], check=True, capture_output=True)
            return {p.read_text() for p in output.glob("*.txt")}

        checkpoint = self.root / "review.json"
        write("one", "private note")
        write("two", "unchanged")
        self.assertEqual(len(scan("first", "--next-checkpoint", checkpoint)), 2)
        self.assertNotIn("private note", checkpoint.read_text())
        self.assertEqual(scan("second", "--checkpoint", checkpoint), set())
        write("one", "changed")
        write("three", "new")
        self.assertEqual(scan("third", "--checkpoint", checkpoint), {"[USER]: changed", "[USER]: new"})
        self.assertEqual(len(scan("full")), 3)
        checkpoint.write_text("broken")
        self.assertEqual(len(scan("recover", "--checkpoint", checkpoint)), 3)

    def test_claude(self):
        records = [{"type": "user", "message": {"content": "Keep the existing tests"}},
                   {"type": "assistant", "message": {"content": [
                       {"type": "text", "text": "I kept the existing tests."},
                       {"type": "tool_use", "name": "Bash"}]}}]
        (self.root / "session.jsonl").write_text("\n".join(map(json.dumps, records)))
        self.assertEqual(self.extract(), "[USER]: Keep the existing tests\n\n[ASSISTANT]: I kept the existing tests.")
