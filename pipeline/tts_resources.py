#!/usr/bin/env python3
"""Host-first admission and an independent, model-free narration watchdog."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

GIB = 1024 ** 3
START_MEMORY = int(4.5 * GIB)
RUN_MEMORY = int(2.5 * GIB)
WARN_START_MEMORY = 5 * GIB
WARN_RUN_MEMORY = 3 * GIB
START_DISK = 8 * GIB
RUN_DISK = 4 * GIB
MAX_RSS = 5 * GIB
INTERVAL = 2.0
PROBE_TIMEOUT = 1.0
GRACE_SECONDS = 2.0
KILL_SECONDS = 3.0
DEFERRED_EXIT = 78


class ResourceDeferred(BaseException):
    """Not an ordinary synthesis failure and never eligible for chunk retry."""
    def __init__(self, reason: str, snapshot: dict | None = None):
        self.reason = reason
        self.snapshot = snapshot or {}
        super().__init__(reason)


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, sort_keys=True) + '\n')
    temporary.chmod(0o600)
    temporary.replace(path)


def _output(args: list[str]) -> str:
    return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=PROBE_TIMEOUT)


def snapshot(paths: list[Path]) -> dict:
    """Read OS gauges, not raw free pages (which exclude reclaimable memory)."""
    try:
        if sys.platform == 'darwin':
            values = _output(['/usr/sbin/sysctl', '-n', 'kern.memorystatus_vm_pressure_level', 'hw.memsize']).split()
            pressure, total = map(int, values)
            result = re.search(r'free percentage:\s*(\d+)%', _output(['/usr/bin/memory_pressure', '-Q']))
            if not result or not 0 <= int(result[1]) <= 100:
                raise ValueError('invalid memory gauge')
            available = total * int(result[1]) // 100
            method = 'macOS memory_pressure free percentage estimate'
        elif sys.platform.startswith('linux'):
            values = dict(re.findall(r'^(MemTotal|MemAvailable):\s+(\d+) kB$', Path('/proc/meminfo').read_text(), re.M))
            total, available = int(values['MemTotal']) * 1024, int(values['MemAvailable']) * 1024
            pressure, method = 1, 'Linux MemAvailable'
        else:
            raise ValueError('unsupported resource probe')
        if pressure not in (1, 2, 4) or not 0 <= available <= total:
            raise ValueError('invalid memory gauge')
        disks = {}
        for raw in paths:
            path = raw.expanduser().resolve()
            while not path.exists() and path != path.parent:
                path = path.parent
            disks[str(path.stat().st_dev)] = shutil.disk_usage(path).free
        if not disks:
            raise ValueError('missing disk target')
        return {'sampled_at': time.time(), 'pressure': pressure, 'available_bytes': available, 'total_bytes': total,
                'disk_free_bytes': min(disks.values()), 'disk_devices': disks, 'memory_method': method}
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return {'probe_error': True}


def reason_for(value: dict, startup: bool = False) -> str | None:
    if value.get('probe_error'):
        return 'resource_probe_unavailable'
    try:
        for key in ('available_bytes', 'disk_free_bytes', 'tts_rss_bytes'):
            number = value.get(key, 0) if key == 'tts_rss_bytes' else value[key]
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number) or number < 0:
                return 'resource_probe_unavailable'
        if type(value['pressure']) is not int or value['pressure'] not in (1, 2, 4):
            return 'resource_probe_unavailable'
        if 'total_bytes' in value and (not isinstance(value['total_bytes'], int) or value['total_bytes'] <= 0 or value['available_bytes'] > value['total_bytes']):
            return 'resource_probe_unavailable'
        if 'sampled_at' in value and not 0 <= time.time() - value['sampled_at'] <= 5:
            return 'resource_probe_unavailable'
        if value['pressure'] == 4:
            return 'memory_pressure'
        if value['pressure'] == 2:
            warn_floor = WARN_START_MEMORY if startup else WARN_RUN_MEMORY
            if value['available_bytes'] < warn_floor:
                return 'memory_pressure'
        if value['available_bytes'] < (START_MEMORY if startup else RUN_MEMORY):
            return 'memory_headroom'
        if value['disk_free_bytes'] < (START_DISK if startup else RUN_DISK):
            return 'disk_headroom'
        if value.get('tts_rss_bytes', 0) >= MAX_RSS:
            return 'tts_rss_budget'
    except (KeyError, TypeError):
        return 'resource_probe_unavailable'
    return None


def processes() -> dict[int, dict]:
    result = {}
    for line in _output(['/bin/ps', '-axo', 'pid=,ppid=,rss=,lstart=']).splitlines():
        fields = line.split(None, 3)
        if len(fields) == 4:
            pid, ppid, rss = map(int, fields[:3])
            result[pid] = {'ppid': ppid, 'rss': rss * 1024, 'birth': fields[3].strip()}
    return result


def descendants(table: dict, parent: int) -> set[int]:
    found, pending = set(), [parent]
    while pending:
        current = pending.pop()
        children = {pid for pid, info in table.items() if info['ppid'] == current and pid not in found}
        found.update(children)
        pending.extend(children)
    return found


def same_process(pid: int, birth: str) -> bool:
    try:
        return _output(['/bin/ps', '-p', str(pid), '-o', 'lstart=']).strip() == birth
    except (OSError, subprocess.SubprocessError):
        return False


def _signal(pid: int, birth: str, sig: int) -> None:
    if same_process(pid, birth):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass


def watch(parent: int, birth: str, paths: list[Path], receipt: Path,
          sampler=snapshot, interval: float = INTERVAL) -> int:
    """Only the fixed parent and observed descendants; never the runner/host apps."""
    tracked = {}
    def refresh():
        nonlocal tracked
        table = processes()
        tracked = {pid: token for pid, token in tracked.items() if table.get(pid, {}).get('birth') == token}
        if table.get(parent, {}).get('birth') == birth:
            owned = descendants(table, parent) - descendants(table, os.getpid()) - {os.getpid()}
            tracked.update({pid: table[pid]['birth'] for pid in owned})
        return table
    while same_process(parent, birth):
        try:
            table = refresh()
            value = sampler(paths)
            value['tts_rss_bytes'] = sum(table[pid]['rss'] for pid in set(tracked) | {parent} if pid in table)
        except (OSError, ValueError, subprocess.SubprocessError):
            value = {'probe_error': True}
        reason = reason_for(value)
        if reason:
            try:
                refresh()  # Include children launched while OS probes were running.
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            try:
                atomic_json(receipt, {'status': 'deferred', 'reason': reason, 'snapshot': value, 'at': time.time()})
            except OSError:
                pass  # Stopping still takes priority if even a tiny receipt cannot be written.
            _signal(parent, birth, signal.SIGUSR1)
            until = time.monotonic() + GRACE_SECONDS
            while time.monotonic() < until and same_process(parent, birth):
                time.sleep(.1)
            # Graceful parent cleanup is preferred; a wedged parent cannot leave GPU children behind.
            try:
                refresh()
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            for pid, token in tracked.items():
                _signal(pid, token, signal.SIGTERM)
            _signal(parent, birth, signal.SIGTERM)
            time.sleep(KILL_SECONDS)
            try:
                refresh()
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            for pid, token in tracked.items():
                _signal(pid, token, signal.SIGKILL)
            _signal(parent, birth, signal.SIGKILL)
            return DEFERRED_EXIT
        time.sleep(interval)
    # Unexpected parent death must not orphan a previously observed model child.
    for pid, token in tracked.items():
        _signal(pid, token, signal.SIGTERM)
    if tracked:
        time.sleep(KILL_SECONDS)
        for pid, token in tracked.items():
            _signal(pid, token, signal.SIGKILL)
    return 0


class ResourceGuard:
    def __init__(self, paths: list[Path], status_path: Path):
        self.paths, self.status_path = paths, status_path
        self.process = None
        self.previous = {}
        self.receipt = status_path.with_suffix('.pressure.json')
        self.closing = False

    def check(self, startup: bool = False) -> None:
        value = snapshot(self.paths)
        reason = reason_for(value, startup)
        if reason:
            raise ResourceDeferred(reason, value)

    def _interrupted(self, signum, _frame):
        value = {}
        try:
            value = json.loads(self.receipt.read_text())
        except (OSError, ValueError):
            pass
        raise ResourceDeferred(value.get('reason', 'external_stop' if signum == signal.SIGTERM else 'resource_monitor_stop'), value.get('snapshot', {}))

    def __enter__(self):
        self.check(startup=True)
        self.status_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        for sig in (signal.SIGUSR1, signal.SIGTERM):
            self.previous[sig] = signal.signal(sig, self._interrupted)
        try:
            birth = _output(['/bin/ps', '-p', str(os.getpid()), '-o', 'lstart=']).strip()
            self.process = subprocess.Popen([sys.executable, '-I', '-S', str(Path(__file__).resolve()),
                'watch', '--parent', str(os.getpid()), '--birth', birth, '--receipt', str(self.receipt),
                *[str(p) for p in self.paths]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            def monitor_exited():
                self.process.wait()
                if not self.closing:
                    os.kill(os.getpid(), signal.SIGUSR1)
            threading.Thread(target=monitor_exited, daemon=True).start()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_):
        self.closing = True
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        for sig, handler in self.previous.items():
            signal.signal(sig, handler)

    def result(self, status: str, **values) -> dict:
        result = {'status': status, 'at': time.time(), **values}
        try:
            atomic_json(self.status_path, result)
        except OSError:
            result['receipt_unavailable'] = True
        print('[tts-resource] ' + json.dumps(result, sort_keys=True), flush=True)
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['preflight', 'watch'])
    parser.add_argument('--parent', type=int)
    parser.add_argument('--birth')
    parser.add_argument('--receipt', type=Path)
    parser.add_argument('paths', type=Path, nargs='+')
    args = parser.parse_args()
    if args.command == 'watch':
        return watch(args.parent, args.birth, args.paths, args.receipt)
    value = snapshot(args.paths)
    reason = reason_for(value, startup=True)
    print(json.dumps({'status': 'deferred' if reason else 'admitted', 'reason': reason, 'snapshot': value}, sort_keys=True))
    return DEFERRED_EXIT if reason else 0


if __name__ == '__main__':
    raise SystemExit(main())
