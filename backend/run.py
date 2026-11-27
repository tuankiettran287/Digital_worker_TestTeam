"""Run a backend module while preserving the caller's working directory."""

import runpy
import sys


def main():
    if len(sys.argv) < 3 or sys.argv[1] != '-m':
        raise SystemExit('Usage: python backend/run.py -m MODULE [arguments]')
    module = sys.argv[2]
    sys.argv = [module, *sys.argv[3:]]
    runpy.run_module(module, run_name='__main__', alter_sys=True)


if __name__ == '__main__':
    main()
