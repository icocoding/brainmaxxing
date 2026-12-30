import json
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

    def test_claude(self):
        records = [{"type": "user", "message": {"content": "Keep the existing tests"}},
                   {"type": "assistant", "message": {"content": [
                       {"type": "text", "text": "I kept the existing tests."},
                       {"type": "tool_use", "name": "Bash"}]}}]
        (self.root / "session.jsonl").write_text("\n".join(map(json.dumps, records)))
        self.assertEqual(self.extract(), "[USER]: Keep the existing tests\n\n[ASSISTANT]: I kept the existing tests.")
