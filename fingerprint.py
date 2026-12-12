import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

import psutil

from netease import NETEASE
from sources import BILIBILI, CREATE_NO_WINDOW, PACKAGED, RUNTIME, USER_AGENT


FRAME_SECONDS = 4096 / 11025 / 3
MIN_FRAMES = 66
MATCH_THRESHOLD = 0.87


@dataclass(frozen=True)
class Match:
    score: float
    candidate_start: float


def compare(reference, candidate):
    reference = reference[:110]
    if len(reference) < MIN_FRAMES or len(candidate) < MIN_FRAMES:
        return None
    # A homogeneous signal is not a reliable anchor (e.g. silence in a captured buffer).
    if len(set(reference)) < len(reference) * 0.4:
        return None
    best = None
    # Permit a shorter lead-in on either source, with at least eight seconds in common.
    for delta in range(-min(20, len(reference) - MIN_FRAMES), len(candidate) - MIN_FRAMES + 1):
        left, right = max(0, -delta), max(0, delta)
        length = min(len(reference) - left, len(candidate) - right)
        if length < MIN_FRAMES or length < 0.72 * len(reference):
            continue
        distances = [(a ^ b).bit_count() for a, b in zip(reference[left:left + length], candidate[right:right + length])]
        split = length // 2
        first = 1 - sum(distances[:split]) / (32 * split)
        second = 1 - sum(distances[split:]) / (32 * (length - split))
        if min(first, second) < 0.82:
            continue
        score = 1 - sum(distances) / (32 * length)
        if best is None or score > best.score:
            best = Match(score, delta * FRAME_SECONDS)
    return best if best and best.score >= MATCH_THRESHOLD else None


async def run_process(args, timeout):
    proc = await asyncio.create_subprocess_exec(*map(str, args), stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout)
        return proc.returncode, stdout, stderr
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.communicate()


def netease_pid():
    pids = {}
    for proc in psutil.process_iter(['name', 'ppid']):
        if (proc.info['name'] or '').casefold() == 'cloudmusic.exe':
            pids[proc.pid] = proc.info['ppid']
    roots = [pid for pid, parent in pids.items() if parent not in pids]
    return roots[0] if len(roots) == 1 else None


class Fingerprinter:
    def __init__(self, client):
        self.client = client
        self.fpcalc = next((RUNTIME / 'fpcalc').rglob('fpcalc.exe'), None)

    async def file(self, path, seconds):
        if not self.fpcalc:
            raise RuntimeError('音频匹配组件缺失，请重新解压或安装软件' if PACKAGED else '缺少 Chromaprint，请运行 setup.ps1')
        _, output, _ = await run_process([self.fpcalc, '-raw', '-json', '-length', str(seconds), path], 12)
        if not output:
            return []
        try:
            return [int(value) & 0xffffffff for value in json.loads(output)['fingerprint']]
        except (ValueError, KeyError, TypeError):
            return []

    async def rendered(self, cloud, track):
        capture = RUNTIME / 'capture.exe'
        pid = netease_pid()
        if not capture.exists() or not pid:
            return []
        current = await cloud.current()
        if not current or current.key != track.key or current.state != 'playing':
            return []
        with tempfile.TemporaryDirectory(prefix='cloudmusic-fingerprint-') as directory:
            target = Path(directory) / 'sample.wav'
            record = asyncio.create_task(run_process([capture, pid, '14', target], 21))
            try:
                while not record.done():
                    await asyncio.sleep(0.35)
                    current = await cloud.current()
                    if not current or current.key != track.key or current.state != 'playing':
                        return []
                status, _, _ = await record
                if status != 0 or not target.exists():
                    return []
                return await self.file(target, 14)
            finally:
                if not record.done():
                    record.cancel()
                    await asyncio.gather(record, return_exceptions=True)

    async def remote(self, url, source):
        parsed = urlsplit(url)
        host = (parsed.hostname or '').lower()
        suffixes = ('.music.126.net', '.music.163.com', '.126.net') if source == 'netease' else (
            '.bilivideo.com', '.bilivideo.cn', '.bilibili.com', '.hdslb.com')
        if parsed.scheme not in {'https', 'http'} or parsed.username or not host.endswith(suffixes):
            return []
        limit = 1_500_000 if source == 'bili' else 520_000
        headers = {'Referer': BILIBILI if source == 'bili' else NETEASE,
                   'User-Agent': USER_AGENT, 'Range': f'bytes=0-{limit - 1}', 'Accept-Encoding': 'identity'}
        with tempfile.TemporaryDirectory(prefix='cloudmusic-fingerprint-') as directory:
            target = Path(directory) / 'sample.audio'
            async with self.client.stream('GET', url, headers=headers, follow_redirects=False) as response:
                if response.status_code not in (200, 206):
                    return []
                with target.open('wb') as sample:
                    async for chunk in response.aiter_bytes(32768):
                        remaining = limit - sample.tell()
                        sample.write(chunk[:remaining])
                        if len(chunk) >= remaining:
                            break
            return await self.file(target, 75 if source == 'bili' else 14)
