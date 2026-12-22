# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_pytest_style.py
#  z239 - the Tests workflow runs `python -m unittest discover -s tests`, which collects TestCase classes only. The ledger
#  checks-and-balances tests (z234 / z238: tests/test_ledger.py, tests/test_ledger_runner.py) are pytest-style functions,
#  so CI never ran them - found while adding z239's test. This bridge runs every top-level test_* function of those
#  files, giving the two fixtures they use: tmp_path (a fresh directory) and monkeypatch (setattr, undone after).
# ============================================================
import importlib
import inspect
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "pipeline"))
MODULES = ("test_ledger", "test_ledger_runner")


class MonkeyPatch:
    def __init__(self):
        self._undo = []

    def setattr(self, target, name, value, raising=True):
        if raising and not hasattr(target, name):
            raise AttributeError(name)
        self._undo.append((target, name, getattr(target, name, None), hasattr(target, name)))
        setattr(target, name, value)

    def undo(self):
        for target, name, old, had in reversed(self._undo):
            if had:
                setattr(target, name, old)
            else:
                delattr(target, name)
        self._undo.clear()


class PytestStyle(unittest.TestCase):
    def test_every_pytest_style_function_passes(self):
        ran = 0
        for mod_name in MODULES:
            mod = importlib.import_module(mod_name)
            for name, fn in sorted(vars(mod).items()):
                if not (name.startswith("test_") and inspect.isfunction(fn) and fn.__module__ == mod.__name__):
                    continue
                params = inspect.signature(fn).parameters
                mp, tmp = MonkeyPatch(), None
                kwargs = {}
                if "monkeypatch" in params:
                    kwargs["monkeypatch"] = mp
                if "tmp_path" in params:
                    tmp = Path(tempfile.mkdtemp())
                    kwargs["tmp_path"] = tmp
                with self.subTest(test=f"{mod_name}.{name}"):
                    try:
                        fn(**kwargs)
                    finally:
                        mp.undo()
                        if tmp is not None:
                            shutil.rmtree(tmp, ignore_errors=True)
                ran += 1
        self.assertGreaterEqual(ran, 12)                      # test_ledger 8 + test_ledger_runner 4 (z238 included)


if __name__ == "__main__":
    unittest.main()
