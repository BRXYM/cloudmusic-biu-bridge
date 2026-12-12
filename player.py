import asyncio
from dataclasses import dataclass, replace
import logging
from urllib.parse import urljoin, urlsplit

import httpx

from library import SHORT_HOSTS, Song, video_reference
from sources import BILIBILI, Biu, USER_AGENT


LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Playback:
    song: Song | None = None
    playlist: str = ''
    state: str = 'idle'
    position: float = 0
    duration: float = 0


class Player:
    def __init__(self, post):
        self.post = post
        self.biu = Biu()
        self.lock = asyncio.Lock()
        self.quit = asyncio.Event()
        self.tasks = set()
        self.songs = ()
        self.playlist = ''
        self.index = -1
        self.playback = Playback()
        self.volume = 0.5
        self.repeat = False

    async def run(self):
        async with httpx.AsyncClient(timeout=8) as client:
            self.client = client
            try:
                while not self.quit.is_set():
                    if self.index >= 0 and self.playback.state in {'playing', 'paused'}:
                        async with self.lock:
                            if self.playback.state in {'playing', 'paused'}:
                                await self.poll()
                    try:
                        await asyncio.wait_for(self.quit.wait(), 0.4)
                    except TimeoutError:
                        pass
            finally:
                for task in tuple(self.tasks):
                    task.cancel()
                await asyncio.gather(*tuple(self.tasks), return_exceptions=True)
                await self.biu.close()

    def update(self, **fields):
        self.playback = replace(self.playback, **fields)
        self.post('playback', self.playback)

    async def video_link(self, query):
        direct = video_reference(query)
        if direct:
            return direct
        if query.split('/')[0] in SHORT_HOSTS:
            query = 'https://' + query
        url = urlsplit(query)
        if url.scheme not in {'http', 'https'}:
            return None
        for _ in range(4):
            if url.hostname not in SHORT_HOSTS or url.username or url.port not in {None, 80, 443}:
                break
            current = url._replace(scheme='https', fragment='').geturl()
            async with self.client.stream('GET', current, headers={'User-Agent': USER_AGENT, 'Referer': BILIBILI},
                                          follow_redirects=False) as response:
                redirects = response.headers.get('Location')
                if not response.is_redirect or not redirects:
                    break
            next_url = urljoin(current, redirects)
            direct = video_reference(next_url)
            if direct:
                return direct
            url = urlsplit(next_url)
        raise ValueError('请输入 B 站视频链接或 BV 号')

    async def lookup(self, text):
        reference = await self.video_link(text)
        if reference:
            bvid, page = reference
            results = await self.biu.call('inspect', bvid=bvid, timeout=14)
            songs = [Song.from_result(row) for row in results]
            index = next((i for i, song in enumerate(songs) if song.page == page), None)
            if index is None:
                raise ValueError('这个视频没有所选分集')
            self.post('results', (songs, index))
        else:
            results = await self.biu.search(text, self.client)
            songs = {song.key: song for song in map(Song.from_result, results)}
            self.post('results', (list(songs.values()), 0))

    async def start_track(self, playlist, songs, index):
        track = songs[index]
        stream = await self.biu.call('resolve', bvid=track.bvid, page=track.page, timeout=24)
        try:
            await self.biu.call('volume', volume=self.volume, timeout=4)
            state = await self.biu.call('play', id=stream['id'], timeout=13)
            if state != 'playing':
                raise RuntimeError('音源未能开始播放')
        except (OSError, RuntimeError):
            self.update(state='error')
            raise
        self.playlist, self.songs, self.index = playlist, songs, index
        self.update(song=track, playlist=playlist, state='playing', position=0,
                    duration=stream['duration'] or track.duration)
        self.post('notice', f'正在播放 · {track.title[:56]}')

    async def advance(self, shift, automatic=False):
        if self.index < 0:
            return
        count = len(self.songs)
        target = self.index + shift
        remaining = count if automatic else 1
        while remaining:
            if self.repeat:
                target %= count
            if not 0 <= target < count:
                if automatic:
                    self.update(state='ended')
                else:
                    self.post('notice', '已到队列末尾' if shift > 0 else '已到队列开头')
                return
            try:
                await self.start_track(self.playlist, self.songs, target)
                return
            except (OSError, RuntimeError) as error:
                if not automatic:
                    raise
                LOG.warning('Skipped %s: %s', self.songs[target].bvid, error)
                self.post('notice', f'已跳过无法播放的音源 · {self.songs[target].title}')
                target += 1
                remaining -= 1
        self.update(state='error')

    async def poll(self):
        try:
            if not self.biu.child or self.biu.child.poll() is not None:
                raise RuntimeError('Biu 已关闭')
            info = await self.biu.call('status', timeout=3)
            if info['state'] == 'ended':
                self.update(state='ended', position=info['duration'] or self.playback.duration)
                await self.advance(1, automatic=True)
            elif info['state'] in {'idle', 'error'}:
                raise RuntimeError('这首歌的音源已中断')
            else:
                self.update(state=info['state'], position=info['position'],
                            duration=info['duration'] or self.playback.duration)
        except (OSError, RuntimeError, KeyError) as error:
            self.update(state='error')
            self.post('notice', str(error))

    async def action(self, name, args):
        if name == 'quit':
            self.quit.set()
            return
        if self.quit.is_set():
            return
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            if name == 'search':
                await self.lookup(args[0])
                return
            async with self.lock:
                match name:
                    case 'play':
                        await self.start_track(*args)
                    case 'step':
                        await self.advance(args[0])
                    case 'toggle':
                        if self.playback.state in {'playing', 'paused'}:
                            await self.biu.call('toggle', timeout=5)
                        elif self.index >= 0:
                            await self.start_track(self.playlist, self.songs, self.index)
                    case 'seek':
                        if self.playback.state in {'playing', 'paused'}:
                            await self.biu.call('seek', position=args[0], timeout=4)
                    case 'repeat':
                        self.repeat = args[0]
                    case 'volume':
                        self.volume = args[0]
                        if self.playback.state in {'playing', 'paused'}:
                            await self.biu.call('volume', volume=self.volume, timeout=4)
        except (httpx.HTTPError, KeyError, OSError, RuntimeError, ValueError) as error:
            LOG.warning('%s: %s', name, error)
            message = str(error) if not isinstance(error, httpx.HTTPError) else 'B 站当前无法访问，请稍后重试'
            self.post('search-error' if name == 'search' else 'notice', message)
        finally:
            self.tasks.discard(task)
