"""Mide recursos del host Linux sin confundir memoria disponible con libre."""
import math
from pathlib import Path
import shutil
import time
import uuid


class HostResources:
    def __init__(self, proc='/proc'):
        self.proc = Path(proc)
        self.previous = None

    def sample(self, volume, now=None):
        now = time.time() if now is None else now
        result = dict(sample_id=str(uuid.uuid4()), measured_at=now, cpu_pct=None,
                      cpu_interval_s=None, cpu_cores=None, load_avg_1m=None,
                      memory_total=None, memory_used=None,
                      disk_total=None, disk_used=None)
        try:
            cpu_lines = (self.proc / 'stat').read_text().splitlines()
            fields = cpu_lines[0].split()
            cores = sum(line.split()[0][3:].isdigit() for line in cpu_lines if line.startswith('cpu'))
            result['cpu_cores'] = cores or None
            ticks = list(map(int, fields[1:9]))
            if fields[0] != 'cpu' or len(ticks) != 8 or min(ticks) < 0:
                raise ValueError('Contadores CPU inválidos')
            total, idle = sum(ticks), ticks[3] + ticks[4]
            if self.previous:
                at, old_total, old_idle = self.previous
                elapsed, delta, resting = now-at, total-old_total, idle-old_idle
                if elapsed > 0 and delta > 0 and 0 <= resting <= delta:
                    result.update(cpu_pct=100*(delta-resting)/delta, cpu_interval_s=elapsed)
            self.previous = (now, total, idle)
        except (OSError, ValueError, IndexError):
            self.previous = None
        try:
            load = float((self.proc / 'loadavg').read_text().split()[0])
            if math.isfinite(load) and load >= 0:
                result['load_avg_1m'] = load
        except (OSError, ValueError, IndexError):
            pass
        try:
            memory = {line.split(':', 1)[0]: int(line.split()[1])*1024
                      for line in (self.proc / 'meminfo').read_text().splitlines()}
            total, available = memory['MemTotal'], memory['MemAvailable']
            if total > 0 and 0 <= available <= total:
                result.update(memory_total=total, memory_used=total-available)
        except (OSError, ValueError, KeyError, IndexError):
            pass
        try:
            usage = shutil.disk_usage(volume)
            result.update(disk_total=usage.total, disk_used=usage.used)
        except OSError:
            pass
        return result
