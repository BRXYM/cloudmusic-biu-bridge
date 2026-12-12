import asyncio
from dataclasses import dataclass, replace
import logging
from urllib.parse import urljoin, urlsplit

import httpx

from controller import Controller
from library import SHORT_HOSTS, Song, video_reference
from local_api import LocalAudioAPI, local_token
from sources import BILIBILI, Biu, DATA_DIR, USER_AGENT


LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Playback:
    song: Song | None = None
    playlist: str = ''
    state: str = 'idle'
    position: float = 0
    duration: float = 0


class Player:
    def __init__(self, post, source_id=None):
        self.post = post
        self.biu = Biu()
        self.lock = asyncio.Lock()
        self.api_lock = asyncio.Lock()
        self.api = None
        self.source_id = source_id
        self.follow = None
        self.follow_task = None
        self.quit = asyncio.Event()
        self.tasks = set()
        self.songs = ()
        self.playlist = ''
        self.index = -1
        self.playback = Playback()
        self.volume = 0.5
        self.repeat = False

    async def run(self, api_port=None):
        async with httpx.AsyncClient(timeout=8) as client:
            self.client = client
            try:
                if api_port is not None:
                    await self.configure_api(True, api_port)
                while not self.quit.is_set():
                    if self.follow_task and self.follow_task.done():
                        async with self.lock:
                            if self.follow_task and self.follow_task.done():
                                await self.stop_follow()
                                self.post('notice', '网易云跟随已结束，请重新开启')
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
                await self.stop_follow()
                if self.api:
                    await self.api.close()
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

    async def find_tracks(self, text):
        reference = await self.video_link(text)
        if reference:
            bvid, page = reference
            results = await self.biu.call('inspect', bvid=bvid, timeout=14)
            songs = [Song.from_result(row) for row in results]
            index = next((i for i, song in enumerate(songs) if song.page == page), None)
            if index is None:
                raise ValueError('这个视频没有所选分集')
            return songs, index
        results = await self.biu.search(text, self.client)
        songs = {song.key: song for song in map(Song.from_result, results)}
        return list(songs.values()), 0

    async def resolve_track(self, bvid, page):
        return await self.biu.call('resolve', bvid=bvid, page=page, timeout=24)

    async def configure_api(self, enabled, port):
        async with self.api_lock:
            try:
                if not enabled and self.api:
                    api, self.api = self.api, None
                    await api.close()
                elif enabled and not self.api:
                    token = local_token(DATA_DIR / 'local-api.token')
                    api = LocalAudioAPI(self.client, self.find_tracks, self.resolve_track, token, port)
                    await api.start()
                    self.api = api
            except OSError as error:
                LOG.warning('Local audio API: %s', error)
                self.post('notice', f'无法启用本机接口，请检查端口 {port} 是否可用')
            self.post('api', (self.api.url, self.api.token) if self.api else None)

    async def stop_follow(self):
        if self.follow:
            await self.follow.action('quit')
            result = await asyncio.gather(self.follow_task, return_exceptions=True)
            self.follow = self.follow_task = None
            self.post('follow-state', False)
            if isinstance(result[0], Exception):
                LOG.error('NetEase follow stopped: %s', result[0])

    async def set_follow(self, enabled):
        if not enabled:
            await self.stop_follow()
            return
        if self.follow:
            return
        if self.biu.child and self.biu.child.poll() is None:
            await self.biu.call('stop', timeout=4)
        self.songs, self.playlist, self.index = (), '', -1
        self.update(song=None, playlist='', state='idle', position=0, duration=0)
        self.follow = Controller(lambda kind, value: self.post('follow-' + kind, value), self.source_id, self.biu)
        self.follow_task = asyncio.create_task(self.follow.run())
        self.post('follow-state', True)

    async def follow_command(self, name, value=None):
        if self.follow:
            if self.follow_task.done():
                await self.stop_follow()
                self.post('notice', '网易云跟随已结束，请重新开启')
                return
            await self.follow.action(name, value)

    async def start_track(self, playlist, songs, index):
        track = songs[index]
        stream = await self.resolve_track(track.bvid, track.page)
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
                self.post('results', await self.find_tracks(args[0]))
                return
            if name == 'api':
                await self.configure_api(*args)
                return
            async with self.lock:
                if name == 'follow':
                    await self.set_follow(args[0])
                    return
                if name == 'follow-command':
                    await self.follow_command(*args)
                    return
                if self.follow and name in {'play', 'step', 'toggle', 'seek'}:
                    self.post('notice', '正在跟随网易云。暂停跟随后可以播放自选歌单。')
                    return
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
                        if self.playback.state in {'playing', 'paused'} or (self.follow and self.follow.owned):
                            await self.biu.call('volume', volume=self.volume, timeout=4)
        except (httpx.HTTPError, KeyError, OSError, RuntimeError, ValueError) as error:
            LOG.warning('%s: %s', name, error)
            message = str(error) if not isinstance(error, httpx.HTTPError) else 'B 站当前无法访问，请稍后重试'
            self.post('search-error' if name == 'search' else 'notice', message)
            if name == 'follow':
                self.post('follow-state', self.follow is not None)
        finally:
            self.tasks.discard(task)
