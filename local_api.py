import asyncio
from dataclasses import asdict, dataclass
import hmac
from pathlib import Path
import re
import secrets
import time
from urllib.parse import parse_qs, urljoin, urlsplit

from aiohttp import web
import httpx

from library import BVID, Song
from sources import BILIBILI, USER_AGENT


DEFAULT_PORT = 17864
TICKET_LIFETIME = 1800
ALLOWED_CDN = ('.bilivideo.com', '.bilivideo.cn', '.hdslb.com')
BYTE_RANGE = re.compile(r'bytes=(?:[0-9]{1,19}-[0-9]{0,19}|-[0-9]{1,19})')
MEDIA_HEADERS = ('Accept-Ranges', 'Content-Range', 'Content-Length')


def local_token(path: Path):
    try:
        token = path.read_text(encoding='ascii').strip()
        if re.fullmatch(r'[a-zA-Z0-9_-]{43}', token):
            return token
    except (FileNotFoundError, UnicodeError):
        pass
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(token + '\n', encoding='ascii')
    temporary.replace(path)
    return token


def cdn_url(value):
    url = urlsplit(value)
    host = url.hostname or ''
    port = url.port
    allowed_port = port in {None, 443} or (port == 8082 and host.endswith('.mcdn.bilivideo.cn'))
    if (url.scheme not in {'http', 'https'} or url.username is not None or not allowed_port
            or not host.endswith(ALLOWED_CDN)):
        raise ValueError('B 站返回的音频地址不可用')
    return url._replace(scheme='https', fragment='').geturl()


@dataclass(frozen=True)
class Ticket:
    url: str
    expires: float


class LocalAudioAPI:
    def __init__(self, client, find_tracks, resolve, token, port=DEFAULT_PORT):
        self.client = client
        self.find_tracks = find_tracks
        self.resolve = resolve
        self.token = token
        self.port = port
        self.runner = None
        self.tickets = {}
        self.lookups = asyncio.Semaphore(2)
        self.streams = asyncio.Semaphore(6)

    @property
    def url(self):
        return f'http://127.0.0.1:{self.port}'

    async def start(self):
        app = web.Application(middlewares=[self.guard], client_max_size=4096)
        app.add_routes([web.get('/v1/search', self.search), web.post('/v1/resolve', self.create_ticket),
                        web.get('/v1/audio/{ticket}.m4a', self.audio)])
        runner = web.AppRunner(app, access_log=None, handler_cancellation=True, shutdown_timeout=1)
        await runner.setup()
        try:
            await web.TCPSite(runner, '127.0.0.1', self.port).start()
        except (OSError, asyncio.CancelledError):
            await runner.cleanup()
            raise
        self.port = runner.addresses[0][1]
        self.runner = runner
        return self.url

    async def close(self):
        if self.runner:
            runner, self.runner = self.runner, None
            self.tickets.clear()
            await runner.cleanup()

    @staticmethod
    def error(message, status):
        return web.json_response({'error': message}, status=status, headers={'Cache-Control': 'no-store'})

    @web.middleware
    async def guard(self, request, handler):
        if request.host not in {f'127.0.0.1:{self.port}', f'localhost:{self.port}'}:
            return self.error('仅限本机访问', 403)
        if not request.path.startswith('/v1/audio/'):
            authorization = request.headers.get('Authorization', '').encode('utf-8')
            if not hmac.compare_digest(authorization, f'Bearer {self.token}'.encode('ascii')):
                return self.error('需要 API 访问令牌', 401)
        return await handler(request)

    async def search(self, request):
        query = request.query.get('q', '').strip()
        if not 1 <= len(query) <= 2048:
            return self.error('请输入歌名、歌手或 B 站视频链接', 400)
        if self.lookups.locked():
            return self.error('搜索服务正在处理请求', 429)
        try:
            async with self.lookups:
                tracks, selected = await self.find_tracks(query)
        except ValueError as error:
            return self.error(str(error), 400)
        except (httpx.HTTPError, RuntimeError, OSError, KeyError):
            return self.error('B 站搜索暂不可用', 502)
        return web.json_response({'tracks': [asdict(song) for song in tracks], 'selected': selected if tracks else None},
                                 headers={'Cache-Control': 'no-store'})

    async def create_ticket(self, request):
        if request.content_type != 'application/json':
            return self.error('请求需要 application/json', 415)
        try:
            body = await request.json()
        except (ValueError, UnicodeError):
            return self.error('JSON 格式无效', 400)
        if not isinstance(body, dict):
            return self.error('JSON 请求需要对象', 400)
        bvid, page = body.get('bvid'), body.get('page', 1)
        if not isinstance(bvid, str) or not BVID.fullmatch(bvid) or type(page) is not int or not 1 <= page <= 9999:
            return self.error('需要有效的 BV 号和分集编号', 400)
        if self.lookups.locked():
            return self.error('音源服务正在处理请求', 429)
        try:
            async with self.lookups:
                result = await self.resolve(bvid, page)
            upstream = cdn_url(result['audioUrl'])
            track = Song.from_result(result)
        except (httpx.HTTPError, RuntimeError, OSError, KeyError, ValueError):
            return self.error('B 站当前没有可用的公开音源', 502)
        now = time.time()
        expires = int(now) + TICKET_LIFETIME
        deadline = parse_qs(urlsplit(upstream).query).get('deadline', [''])[0]
        if re.fullmatch(r'[0-9]{10}', deadline):
            expires = min(expires, int(deadline))
        if expires <= now:
            return self.error('B 站音源已过期，请重新请求', 502)
        self.tickets = {key: ticket for key, ticket in self.tickets.items() if ticket.expires > now}
        if len(self.tickets) >= 512:
            return self.error('播放链接已达上限，请稍后重试', 429)
        ticket_id = secrets.token_urlsafe(24)
        self.tickets[ticket_id] = Ticket(upstream, expires)
        return web.json_response({'track': asdict(track), 'url': f'{self.url}/v1/audio/{ticket_id}.m4a',
                                  'expires_at': expires}, headers={'Cache-Control': 'no-store'})

    async def open_audio(self, method, url, headers):
        for _ in range(4):
            request = self.client.build_request(method, url, headers=headers)
            response = await self.client.send(request, stream=True, follow_redirects=False)
            if not response.is_redirect:
                return response
            await response.aclose()
            url = cdn_url(urljoin(url, response.headers.get('Location', '')))
        raise ValueError('音源重定向过多')

    async def audio(self, request):
        ticket = self.tickets.get(request.match_info['ticket'])
        if not ticket or ticket.expires < time.time():
            return self.error('播放链接不存在或已过期', 404)
        headers = {'Referer': BILIBILI, 'User-Agent': USER_AGENT, 'Accept-Encoding': 'identity'}
        if 'Range' in request.headers:
            if not BYTE_RANGE.fullmatch(request.headers['Range']):
                return self.error('只支持单个字节范围', 416)
            headers['Range'] = request.headers['Range']
        if self.streams.locked():
            return self.error('播放连接已满', 429)
        async with self.streams:
            try:
                upstream = await self.open_audio(request.method, ticket.url, headers)
            except (httpx.HTTPError, ValueError):
                return self.error('暂时无法读取音源', 502)
            try:
                if upstream.status_code == 416:
                    return web.Response(status=416, headers={'Content-Range': upstream.headers.get('Content-Range', 'bytes */*')})
                if upstream.status_code not in {200, 206}:
                    return self.error('暂时无法读取音源，请重新请求播放链接', 502)
                outgoing = {'Content-Type': 'audio/mp4', 'Cache-Control': 'no-store'}
                outgoing.update({name: upstream.headers[name] for name in MEDIA_HEADERS if name in upstream.headers})
                response = web.StreamResponse(status=upstream.status_code, headers=outgoing)
                await response.prepare(request)
                if request.method != 'HEAD':
                    try:
                        async for chunk in upstream.aiter_raw(65536):
                            await response.write(chunk)
                    except (httpx.HTTPError, ConnectionError):
                        if request.transport:
                            request.transport.close()
                        return response
                await response.write_eof()
                return response
            finally:
                await upstream.aclose()
