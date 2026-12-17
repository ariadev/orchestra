"""Local numerical tools. Untrusted Python runs only after kernel filtering."""

import json
import math
import subprocess
import sys
import tempfile

_MAX_OUTPUT = 32_768
_MAX_POINTS = 1000


def _number(value):
    if type(value) not in (int, float) or not -1e308 <= value <= 1e308:
        raise ValueError('Expected finite numbers')
    return value


def _series(values):
    if not isinstance(values, list) or not 1 <= len(values) <= _MAX_POINTS:
        raise ValueError(f'Provide 1 to {_MAX_POINTS} values')
    return [_number(v) for v in values]


def chart(title: str, labels: list, values: list) -> dict:
    """Produce a single numerical series, not executable chart markup."""
    values = _series(values)
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        raise ValueError('Provide a chart title of at most 200 characters')
    if not isinstance(labels, list) or len(labels) != len(values):
        raise ValueError('Provide one label per value')
    if not all(isinstance(label, str) and len(label) <= 100 for label in labels):
        raise ValueError('Labels must be strings of at most 100 characters')
    return {'content': f'{title}: {len(values)} points',
            'chart': {'title': title, 'labels': labels, 'values': values}}


def simulate(values: list, growth: float, periods: int) -> dict:
    """Extend observations by compounding fractional growth from the last value."""
    series = _series(values)
    factor = 1 + _number(growth)
    if type(periods) is not int or periods < 1 or len(series) + periods > _MAX_POINTS:
        raise ValueError('Use positive periods and at most 1000 total points')
    for _ in range(periods):
        series.append(_number(series[-1] * factor))
    labels = [str(i + 1) for i in range(len(values))]
    labels.extend(f'+{i + 1}' for i in range(periods))
    result = chart('Growth simulation', labels, series)
    result['content'] = f'Projected values at {growth:.6%} per period: ' + json.dumps(series[-periods:])
    return result


def _worker():
    # Fresh isolated interpreter. Load modules before denying all filesystem access.
    import csv
    import ctypes as c
    import errno
    import io
    import os
    import resource
    import socket  # preload so attempts reach the kernel filter
    import statistics

    for kind, limit in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_CPU, 2),
                        (resource.RLIMIT_AS, 192 << 20), (resource.RLIMIT_FSIZE, _MAX_OUTPUT)):
        resource.setrlimit(kind, (limit, limit))
    packet = sys.stdin.buffer.read()
    lib = c.CDLL('libseccomp.so.2')
    lib.seccomp_init.restype = c.c_void_p
    # SCMP_ACT_ERRNO(EPERM). libseccomp also checks the syscall architecture
    # and sets no_new_privs. There is no fallback to unrestricted execution.
    ctx = c.c_void_p(lib.seccomp_init(0x00050000 | errno.EPERM))
    if not ctx.value:
        raise RuntimeError('seccomp initialization failed')
    for name in (b'write', b'exit', b'exit_group', b'brk', b'mmap', b'munmap',
                 b'mremap', b'madvise', b'clock_gettime', b'rt_sigreturn'):
        nr = lib.seccomp_syscall_resolve_name(name)
        if nr < 0 or lib.seccomp_rule_add(ctx, 0x7fff0000, nr, 0) != 0:
            raise RuntimeError('seccomp rule failed')
    if lib.seccomp_load(ctx) != 0:
        raise RuntimeError('seccomp unavailable')

    try:
        code, documents = json.loads(packet)
        exec(code, dict(documents=documents, csv=csv, io=io, math=math,
                        statistics=statistics, json=json, __name__='__main__'))
    except BaseException as exc:
        print(f'{type(exc).__name__}: {exc}', flush=True)
        os._exit(2)


def python(code: str, documents: dict[str, str]) -> dict:
    """Run print-based analysis with documents keyed by filename."""
    if not isinstance(code, str) or not code.strip() or len(code) > 32_768:
        raise ValueError('Provide Python code of at most 32768 characters')
    if not isinstance(documents, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                  for k, v in documents.items()):
        raise ValueError('Expected a mapping of document names to text')
    packet = json.dumps([code, documents], ensure_ascii=False).encode()
    if len(packet) > 8 << 20:
        raise ValueError('Python input exceeds 8 MiB')
    if sys.platform != 'linux':
        raise RuntimeError('Sandbox requires Linux and libseccomp')
    # A regular temporary file, not a pipe, lets RLIMIT_FSIZE bound all
    # writes (including raw syscalls) without accumulating output in RAM.
    with tempfile.TemporaryFile() as output:
        try:
            proc = subprocess.run([sys.executable, '-I', '-S', '-B', '-u', __file__],
                                  input=packet, stdout=output, stderr=subprocess.DEVNULL,
                                  cwd='/', env={}, close_fds=True, timeout=4)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('Python sandbox timed out') from exc
        output.seek(0)
        raw = output.read(_MAX_OUTPUT)
    if len(raw) >= _MAX_OUTPUT:
        raise ValueError('Python output limit exceeded')
    text = raw.decode('utf-8', errors='replace').strip()
    if proc.returncode == 2 and text:
        raise ValueError(text)
    if proc.returncode:
        raise RuntimeError('Python sandbox unavailable or resource limit reached (requires libseccomp)')
    return {'content': text or 'No output. Use print() to display results.'}


if __name__ == '__main__':
    _worker()
