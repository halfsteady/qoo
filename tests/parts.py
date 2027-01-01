#!/usr/bin/env python3
"""Run qoo tests in parallel, with one worker in each isolated test container.

Mount the same writable directory at /results in all containers. Keep their
network namespaces and tests/out separate. Run these commands in order:

    python3 tests/parts.py plan /results/current [test name fragments ...]
    python3 tests/parts.py work /results/current   # in each worker
    python3 tests/parts.py check /results/current  # after all workers exit

Use --shard I N on plan to give job I of N (counting from 1) its own list.
Pass --mac on plan and work to run the viewer tests instead.
Use a new directory for each run. Pass --previous /results/last to plan
to start the longest tests from the last run first. Check the exit codes
of all workers as well as the final check.
"""
import argparse
import json
from pathlib import Path
import sys
import time

import run


# On a first run, give the few longest cases a head start. Later runs
# can use the times measured by check on this machine and build.
FIRST = [
    "test_serving_a_session",
    "test_only_what_is_new_is_sent",
    "test_a_sharp_screen_too_gets_only_what_is_new",
    "test_two_viewers_miss_nothing",
    "test_reopen_after_timeout",
    "test_settings_page",
    "test_a_guests_film_does_not_keep_it_open",
    "test_what_came_of_what_an_agent_started",
    "test_an_agents_container_is_ended_once",
    "test_a_picture_is_of_one_screen",
]


def plan(directory, names, previous, shard=None):
    tests = [test.__name__ for test in run.selected(names)]
    if not tests or len(tests) != len(set(tests)):
        sys.exit("Empty or duplicate test list")
    times = {name: len(FIRST) - i for i, name in enumerate(FIRST)}
    if previous:
        times = json.loads((previous / "seconds.json").read_text())
    tests.sort(key=lambda name: times.get(name, 0), reverse=True)
    if shard:
        index, count = shard
        if not 1 <= index <= count <= len(tests):
            sys.exit("Expected a job number and count between 1 and the number of tests")
        tests = tests[index - 1::count]
    try:
        directory.mkdir()
    except FileExistsError:
        sys.exit(f"Choose a new directory, {directory} already exists")
    (directory / "tests").write_text("\n".join(tests) + "\n")
    print(f"Planned {len(tests)} tests")


def work(directory, names):
    tests = {test.__name__: test for test in run.TESTS}
    failed = 0
    for name in names:
        # Exclusive creation claims a test across containers. If a worker
        # dies the empty file makes the final check fail.
        try:
            result = (directory / name).open("x")
        except FileExistsError:
            continue
        with result:
            start = time.monotonic()
            passed = run.run_one(tests[name])
            elapsed = time.monotonic() - start
            failed += not passed
            print("PASS" if passed else "FAIL", f"{elapsed:.4f}", file=result)
    return bool(failed)


def check(directory, names):
    times = {}
    for name in names:
        result = directory / name
        fields = result.read_text().split() if result.exists() else []
        if len(fields) == 2 and fields[0] == "PASS":
            times[name] = float(fields[1])
        else:
            print(name, "failed" if fields else "unfinished")
    print(f"{len(times)} of {len(names)} passed")
    if not names or len(times) != len(names):
        return 1
    (directory / "seconds.json").write_text(json.dumps(times, indent=2) + "\n")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["plan", "work", "check"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("names", nargs="*")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--shard", type=int, nargs=2, metavar=("I", "N"))
    parser.add_argument("--mac", action="store_true")
    args = parser.parse_args()
    if args.mac:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mac" / "tests"))
        import mac
        run.TESTS = mac.TESTS
    if args.action == "plan":
        return plan(args.directory, args.names, args.previous, args.shard)
    if args.names or args.previous or args.shard:
        parser.error("only plan takes test names, --shard or --previous")
    names = (args.directory / "tests").read_text().splitlines()
    if args.action == "work":
        return work(args.directory, names)
    return check(args.directory, names)


if __name__ == "__main__":
    sys.exit(main())
