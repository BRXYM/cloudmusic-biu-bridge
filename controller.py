import asyncio
from dataclasses import dataclass
import logging
import re
import time

import httpx

from fingerprint import Fingerprinter, MIN_FRAMES, compare
from sources import Biu, CloudMusic, NeteaseCatalog, normalized


LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Candidate:
    bvid: str
    title: str
    author: str
    duration: int

    @classmethod
    def from_search(cls, result):
        seconds = 0
        try:
            for part in str(result.get('duration', '')).split(':'):
                seconds = seconds * 60 + int(part)
        except ValueError:
            seconds = 0
        return cls(result['bvid'], result['title'], result['author'], seconds)


def rank_candidates(results, song, track):
    candidates = list({item['bvid']: Candidate.from_search(item) for item in results}.values())
    title_key = normalized(re.split(r'[（(]', song.title)[0])
    artist_keys = [normalized(name) for name in re.split(r'[/、,]', track.artist)]
    def rank(candidate):
        title = normalized(candidate.title)
        metadata = (4 if title_key and title_key in title else 0) + (
            2 if any(key and key in title for key in artist_keys) else 0)
        delta = abs(candidate.duration - song.duration) if candidate.duration and song.duration else 999
        if re.search(r'翻唱|伴奏|教程|reaction|钢琴|纯享讲解|串烧', candidate.title, re.IGNORECASE):
            metadata -= 3
        return metadata + (3 if delta <= 10 else 1 if delta <= 25 else 0)
    return sorted(candidates, key=rank, reverse=True)[:12]


class Controller:
    def __init__(self, post, source_id=None):
        self.post = post
        self.cloud = CloudMusic(source_id)
        self.biu = Biu()
        self.track = None
        self.owned = None
        self.last_attempt = None
        self.job = None
        self.candidates = []
        self.enabled = True
        self.quit = False
        self.current_status = ''
        self.handoff = asyncio.Lock()

    def status(self, message):
        if self.current_status != message:
            self.current_status = message
            self.post('status', message)

    async def run(self):
        async with httpx.AsyncClient(timeout=8) as client:
            self.http = client
            self.catalog = NeteaseCatalog(client)
            self.fingerprints = Fingerprinter(client)
            try:
                while not self.quit:
                    try:
                        await self.tick()
                    except (OSError, RuntimeError, TimeoutError) as error:
                        LOG.warning('Monitor: %s', error)
                        self.status('正在重新连接网易云或 Biu…')
                    await asyncio.sleep(0.45)
            finally:
                await self.cancel_lookup()
                await self.release(resume=True)
                await self.biu.close()

    async def cancel_lookup(self):
        if self.job:
            self.job.cancel()
            await asyncio.gather(self.job, return_exceptions=True)
            self.job = None

    async def tick(self):
        track = await self.cloud.current()
        if self.owned:
            await self.update_handoff(track)
        if (track.key if track else None) != (self.track.key if self.track else None):
            await self.cancel_lookup()
            self.last_attempt = None
            self.candidates = []
            self.post('candidates', [])
            self.post('track', track)
        self.track = track
        if not self.enabled:
            self.status('监控已停止')
        elif not track:
            self.status('等待网易云。在设置 → 系统中开启 SMTC，再播放一首歌。')
        elif not self.owned and self.last_attempt != track.key:
            if track.state == 'playing':
                self.last_attempt = track.key
                self.job = asyncio.create_task(self.lookup(track))
            else:
                self.status('等待网易云开始播放')

    async def lookup(self, track):
        reference_task = None
        try:
            self.status('查询网易云曲目和会员状态…')
            song = await self.catalog.song(track)
            if not song:
                self.status('无法唯一确认网易云曲目或会员状态')
                return
            if not song.vip:
                self.status('网易云标准音质可播放，或曲目属于其他付费类型')
                return
            self.status('已确认会员曲目，正在搜索 B 站并准备比对音频…')
            reference_task = asyncio.create_task(self.reference(track, song))
            try:
                search = await self.biu.search(f'{song.title} {track.artist}', self.http)
            except httpx.HTTPError:
                search = []
            if not search:
                search = await self.biu.search(song.title, self.http)
            self.candidates = rank_candidates(search, song, track)
            self.post('candidates', self.candidates)
            if not self.candidates:
                self.status('Biu 未找到 B 站候选')
                return
            reference, preview_offset = await reference_task
            if not reference:
                self.status('没有可比对的网易云片段，可手动选择 B 站候选')
                return
            self.status('正在核对 B 站候选的音频指纹…')
            attempts = 0
            for candidate in self.candidates:
                tolerance = max(22, 0.12 * song.duration)
                if candidate.duration and song.duration and abs(candidate.duration - song.duration) > tolerance:
                    continue
                attempts += 1
                try:
                    stream = await self.biu.call('resolve', bvid=candidate.bvid)
                    if song.duration and abs(stream['duration'] - song.duration) > tolerance:
                        continue
                    snippet = await self.fingerprints.remote(stream['url'], 'bili')
                    match = compare(reference, snippet)
                except (RuntimeError, OSError, httpx.HTTPError) as error:
                    LOG.info('Candidate %s: %s', candidate.bvid, type(error).__name__)
                    match = None
                if match:
                    offset = max(0, match.candidate_start - preview_offset) if preview_offset is not None else 0
                    await self.take_over(track, candidate, stream, offset, match.score, manual=False)
                    return
                if attempts >= 6:
                    break
            self.status('指纹比对未通过，可手动选择 B 站候选')
        except (RuntimeError, TimeoutError, OSError, httpx.HTTPError, ValueError, KeyError) as error:
            LOG.warning('Lookup failed: %s', type(error).__name__)
            self.status(str(error) if type(error) is RuntimeError else '曲目查询失败，可以点重试')
        finally:
            if reference_task and not reference_task.done():
                reference_task.cancel()
                await asyncio.gather(reference_task, return_exceptions=True)

    async def reference(self, track, song):
        if song.preview_url:
            try:
                result = await self.fingerprints.remote(song.preview_url, 'netease')
                if len(result) >= MIN_FRAMES:
                    return result, song.preview_offset
            except (RuntimeError, OSError, httpx.HTTPError):
                pass
        return await self.fingerprints.rendered(self.cloud, track), track.position

    async def take_over(self, track, candidate, stream, offset, score, manual):
        async with self.handoff:
            fresh = await self.cloud.current()
            if not self.enabled or not fresh or fresh.key != track.key:
                return
            if fresh.state != 'playing' and not (manual and fresh.state == 'paused'):
                self.status('网易云当前已暂停，可选择候选手动接管')
                return
            paused_by_bridge = False
            committed = False
            try:
                if fresh.state == 'playing':
                    paused_by_bridge = await self.cloud.control(track, 'pause', {'playing'})
                    if not paused_by_bridge:
                        raise RuntimeError('网易云没有接受暂停指令')
                    for _ in range(8):
                        fresh = await self.cloud.current()
                        if not fresh or fresh.key != track.key:
                            return
                        if fresh.state == 'paused':
                            break
                        await asyncio.sleep(0.12)
                    else:
                        raise RuntimeError('网易云暂停未确认，已取消接管')
                state = await self.biu.call('play', id=stream['id'], offset=offset)
                if state != 'playing':
                    raise RuntimeError('Biu 播放未启动')
                self.owned = (track, paused_by_bridge)
                fresh = await self.cloud.current()
                if not fresh or fresh.key != track.key or fresh.state != 'paused':
                    self.owned = None
                    return
                committed = True
                label = '手动选择' if score is None else f'指纹匹配 {score:.1%}'
                self.status(f'Biu 正在播放（{label}） · {candidate.title}')
                self.post('owned', True)
            finally:
                if not committed:
                    self.owned = None
                    await self.stop_biu()
                    if paused_by_bridge:
                        await self.cloud.control(track, 'play', {'paused'})

    async def stop_biu(self):
        if self.biu.child and self.biu.child.poll() is None:
            try:
                await self.biu.call('stop', timeout=3)
            except (OSError, RuntimeError):
                await self.biu.close()

    async def release(self, resume):
        async with self.handoff:
            if not self.owned:
                return
            track, paused_by_bridge = self.owned
            self.owned = None
            self.post('owned', False)
            try:
                await self.stop_biu()
            finally:
                if resume and paused_by_bridge:
                    await self.cloud.control(track, 'play', {'paused'})

    async def update_handoff(self, fresh):
        track, _ = self.owned
        if not fresh or fresh.key != track.key or fresh.state != 'paused':
            await self.release(resume=False)
            self.status('播放已交回网易云')
            return
        try:
            state = await self.biu.call('status', timeout=2) if self.biu.child.poll() is None else 'error'
        except (OSError, RuntimeError):
            state = 'error'
        if state in ('idle', 'error'):
            await self.release(resume=True)
            self.status('Biu 播放已中断，播放已交回网易云')
        elif state == 'ended':
            await self.advance()

    async def advance(self):
        if not self.owned:
            return
        track, _ = self.owned
        await self.release(resume=False)
        if await self.cloud.control(track, 'next', {'paused'}):
            self.status('已请求网易云播放下一首')
            until = time.monotonic() + 3.5
            next_track = None
            resume_requested = False
            while time.monotonic() < until:
                fresh = await self.cloud.current()
                if fresh and fresh.source == track.source and fresh.key != track.key:
                    if next_track and fresh.key != next_track.key:
                        return
                    next_track = fresh
                    if fresh.state == 'playing':
                        self.status('网易云已开始播放下一首')
                        return
                    if fresh.state == 'paused' and not resume_requested:
                        resume_requested = await self.cloud.control(fresh, 'play', {'paused'})
                await asyncio.sleep(0.15)
            if next_track:
                self.status('网易云已切到下一首，可在网易云继续播放')
                return
        self.status('Biu 已播完，网易云当前队列无法继续')

    async def action(self, name, arg=None):
        try:
            if name == 'enable':
                self.enabled = arg
                if not arg:
                    await self.cancel_lookup()
                    await self.release(resume=True)
                self.last_attempt = None
            elif name == 'retry':
                await self.cancel_lookup()
                self.last_attempt = None
                if self.track and self.track.state == 'paused':
                    self.last_attempt = self.track.key
                    self.job = asyncio.create_task(self.lookup(self.track))
            elif name == 'select' and self.enabled and self.track and not self.owned and arg in self.candidates:
                await self.cancel_lookup()
                track = self.track
                self.status('准备手动选择的 B 站音源…')
                stream = await self.biu.call('resolve', bvid=arg.bvid)
                await self.take_over(track, arg, stream, 0, None, manual=True)
            elif name == 'show':
                await self.biu.call('show')
            elif name == 'toggle' and self.owned:
                await self.biu.call('toggle')
            elif name == 'next':
                await self.advance()
            elif name == 'return':
                await self.release(resume=True)
                self.status('播放已交回网易云')
            elif name == 'quit':
                self.enabled = False
                self.quit = True
        except (OSError, RuntimeError, httpx.HTTPError, ValueError) as error:
            self.status(str(error))
