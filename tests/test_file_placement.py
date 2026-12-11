# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_file_placement.py
#  z215: every file sits where it says it belongs. On 12-11 at 0712 ET the workflow bot_loop.yml was pasted into
#  pipeline/bot_loop.sh - the loop's own script - and every loop run failed on line 12 (a syntax error) until it was
#  put back. tests.yml runs on every push to pipeline/** and tests/**, so a paste like that now turns the commit red
#  within a minute:
#    • a ">>> FILE PATH:" header names the file's own path
#    • pipeline/*.sh starts with a shebang and passes `bash -n`
#    • .github/workflows/*.yml has `on:` and `jobs:` and no shebang
#  Run: python -m unittest discover -s tests
# ============================================================
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADER = re.compile(r">>>\s*FILE PATH:\s*(\S+)")


def files():
    for d, pats in (("pipeline", ("*.py", "*.sh")), ("tests", ("*.py",)), (".github/workflows", ("*.yml", "*.yaml"))):
        for pat in pats:
            yield from sorted((ROOT / d).glob(pat))


def declared(path):
    """The path a file's header names (its first 25 lines), or None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for _, line in zip(range(25), f):
                m = HEADER.search(line)
                if m:
                    return m.group(1).strip("`'\"")
    except OSError:
        return None
    return None


class Placement(unittest.TestCase):
    def test_headers_name_their_own_path(self):
        bad = []
        for f in files():
            d, rel = declared(f), f.relative_to(ROOT).as_posix()
            if d and d != rel:
                bad.append(f"{rel} holds {d}")
        self.assertEqual(bad, [], "a file pasted into the wrong place - put each back where its header says")

    def test_shell_scripts_are_shell(self):
        bash = shutil.which("bash")
        for f in sorted((ROOT / "pipeline").glob("*.sh")):
            text = f.read_text(encoding="utf-8", errors="replace")
            self.assertTrue(text.startswith("#!"), f"{f.name}: no shebang - not a shell script")
            if bash:
                r = subprocess.run([bash, "-n", str(f)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, f"{f.name}: {r.stderr.strip()[:300]}")

    def test_workflows_are_workflows(self):
        for f in sorted((ROOT / ".github/workflows").glob("*.y*ml")):
            text = f.read_text(encoding="utf-8", errors="replace")
            self.assertFalse(text.startswith("#!"), f"{f.name}: a script, not a workflow")
            self.assertRegex(text, r"(?m)^jobs:", f"{f.name}: no jobs:")
            self.assertRegex(text, r"(?m)^(on|'on'|\"on\"|true):", f"{f.name}: no on:")


if __name__ == "__main__":
    unittest.main()
