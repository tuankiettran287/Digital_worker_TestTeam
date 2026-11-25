"""Run the employee office without an HTTP server or browser."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import signal
import sys

from app.roles import WORKERS
from app.runtime import InstanceLock, Runtime
from app.store import Store, now


ROOT = Path(__file__).resolve().parents[1]


def load_environment(path=ROOT / '.env'):
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            key, separator, value = line.partition('=')
            key = key.strip()
            if separator and re.fullmatch(r'DW_[A-Z_0-9]+', key):
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                os.environ.setdefault(key, value)


def data_directory(override=None):
    if override is not None:
        return Path(override).resolve()
    return (ROOT / (os.getenv('DW_DATA_DIR') or 'data')).resolve()


def use_utf8_stdio():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')


def run_once(runtime):
    runtime.tick()
    processed = runtime.process_one()
    runtime.tick()
    runtime.notifications.tick()
    return {'mode': 'headless', 'processed': processed, 'mail': runtime.notifications.status()}


async def serve(runtime, stop_file=None):
    async def watch_stop():
        while not runtime.stopping.is_set():
            if stop_file and stop_file.exists():
                runtime.stop()
                return
            await asyncio.sleep(1)

    tasks = [asyncio.create_task(loop()) for loop in
             (runtime.process, runtime.poll, runtime.notify, watch_stop)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
        if not runtime.stopping.is_set():
            raise RuntimeError('A worker loop exited unexpectedly.')
    finally:
        runtime.stop()
        await asyncio.gather(*tasks, return_exceptions=True)


def process_identity():
    if os.name != 'nt':
        return {}

    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    ticks = [wintypes.FILETIME() for _ in range(4)]
    if not kernel.GetProcessTimes(wintypes.HANDLE(-1), *(ctypes.byref(stamp) for stamp in ticks)):
        raise ctypes.WinError(ctypes.get_last_error())
    creation = (ticks[0].dwHighDateTime << 32) | ticks[0].dwLowDateTime
    image = ctypes.create_unicode_buffer(32768)
    if not kernel.GetModuleFileNameW(None, image, len(image)):
        raise ctypes.WinError(ctypes.get_last_error())
    return {'process_start_filetime': str(creation), 'process_image': image.value}


def write_record(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(record), encoding='utf-8')
    temporary.replace(path)


def main(argv=None):
    use_utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--once', action='store_true', help='Run one bounded iteration, then exit.')
    mode.add_argument('--check', action='store_true', help='Read local configuration and mail status.')
    parser.add_argument('--run-id', help=argparse.SUPPRESS)
    parser.add_argument('--pid-file', help=argparse.SUPPRESS)
    parser.add_argument('--stop-file', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    lock = None
    runtime = None
    record = None
    handlers = {}
    try:
        load_environment()
        directory = data_directory(args.data_dir)
        path = directory / 'digital-worker.sqlite3'
        if args.check:
            runtime = Runtime(Store(path))
            print(json.dumps({'mode': 'headless', 'workers': len(WORKERS),
                              'mail': runtime.notifications.status(), 'data_dir': str(directory)},
                             ensure_ascii=False))
            return 0

        if any((args.run_id, args.pid_file, args.stop_file)):
            background = directory / 'background'
            if (not args.run_id or not re.fullmatch(r'[a-f0-9]{32}', args.run_id)
                    or not args.pid_file or Path(args.pid_file).resolve() != background / 'worker.json'
                    or not args.stop_file or Path(args.stop_file).resolve() != background / ('worker-stop-' + args.run_id)):
                raise ValueError('Invalid worker control files.')
            pid_file = background / 'worker.json'
            stop_file = background / ('worker-stop-' + args.run_id)
        else:
            pid_file = stop_file = None

        directory.mkdir(parents=True, exist_ok=True)
        lock = InstanceLock(directory)
        lock.acquire()
        store = Store(path)
        store.bootstrap(directory)
        runtime = Runtime(store)
        for sig in (signal.SIGINT, signal.SIGTERM):
            handlers[sig] = signal.signal(sig, lambda *_: runtime.stop())
        store.recover_interrupted()
        if pid_file:
            record = {'pid': os.getpid(), 'run_id': args.run_id, 'project_root': str(ROOT),
                      'data_dir': str(directory), 'stop_file': str(stop_file), 'status': 'running',
                      'started_at': now(), **process_identity()}
            write_record(pid_file, record)
        if args.once:
            print(json.dumps(run_once(runtime), ensure_ascii=False))
        else:
            asyncio.run(serve(runtime, stop_file))
        return 0
    except KeyboardInterrupt:
        return 0
    except Exception:
        print('Không chạy được service. Kiểm tra cấu hình, thư mục dữ liệu và runtime lock.', file=sys.stderr)
        return 1
    finally:
        if runtime:
            runtime.stop()
        for sig, previous in handlers.items():
            signal.signal(sig, previous)
        try:
            if record:
                record.update(status='stopped', stopped_at=now())
                write_record(pid_file, record)
                stop_file.unlink(missing_ok=True)
        except OSError:
            print('Không cập nhật được trạng thái service trong thư mục background.', file=sys.stderr)
        finally:
            if lock:
                lock.close()


if __name__ == '__main__':
    raise SystemExit(main())
