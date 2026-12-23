#!/usr/bin/env python3
"""Run every test file in its own process, several at a time.

Takes the same environment as ``python -m unittest``. Each file's verbose
output is printed in one piece when it finishes.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parent.parent


def run(name):
    started = monotonic()
    done = subprocess.run(
        [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', name, '-v'],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
    return name, done.returncode, monotonic() - started, done.stdout


def count(pattern, output):
    found = re.findall(pattern, output, re.MULTILINE)
    return int(found[-1]) if found else 0


def main():
    names = sorted(path.name for path in (ROOT / 'tests').glob('test_*.py'))
    if not names:
        sys.exit('No test files found')
    started = monotonic()
    tests = skipped = 0
    failed = []
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 1) as pool:
        for future in as_completed([pool.submit(run, name) for name in names]):
            name, code, seconds, output = future.result()
            print(f'===== {name} ({seconds:.1f}s)\n{output}', flush=True)
            tests += count(r'^Ran (\d+) tests? in ', output)
            skipped += count(r'^(?:OK|FAILED) \(.*skipped=(\d+)', output)
            if code:
                failed.append(name)
    print(f'Ran {tests} tests from {len(names)} files in {monotonic() - started:.1f}s, {skipped} skipped')
    if failed:
        sys.exit('FAILED: ' + ', '.join(sorted(failed)))
    print('OK')


if __name__ == '__main__':
    main()
