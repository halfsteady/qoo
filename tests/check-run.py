"""Check the runner overrides used by the widget and Mac suites in qoo-dev."""
from pathlib import Path
import tempfile

import run


def check():
    original, directory = run.TESTS, run.OUT
    try:
        with tempfile.TemporaryDirectory() as output:
            run.OUT = output
            run.TESTS = [run.test_a_log_with_little_room]
            assert run.selected([]) == run.TESTS
            assert run.selected(["test_starts"]) == []
            # Session writes the log and the test in cases/sharing.py reads it.
            if run.main(["run.py"]):
                raise AssertionError("the test could not read its log")
            assert (Path(output) / "a_log_with_little_room.log").stat().st_size > 0
    finally:
        run.TESTS, run.OUT = original, directory


if __name__ == "__main__":
    check()
