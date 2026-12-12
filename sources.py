import asyncio
from html import unescape
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote, urlencode
from uuid import uuid4


ROOT = Path(__file__).resolve().parent
PACKAGED = getattr(sys, 'frozen', False)
DATA_DIR = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'CloudMusicBiu'
LOG_DIR = DATA_DIR / 'logs'
RUNTIME = Path(sys.executable).resolve().parent / 'runtime' if PACKAGED else ROOT / '.runtime'
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
BILIBILI = 'https://www.bilibili.com/'


class Biu:
    def __init__(self):
        self.child = None
        self.directory = None
        self.lock = asyncio.Lock()

    async def start(self):
        if self.child and self.child.poll() is None:
            return
        await self.close()
        biu = RUNTIME / 'biu'
        if PACKAGED:
            app_dir = biu / 'resources' / 'app'
            exe = biu / 'electron.exe'
        else:
            app_dir = biu
            exe = biu / 'node_modules' / 'electron' / 'dist' / 'electron.exe'
        if not exe.exists() or not (app_dir / 'dist' / 'web' / 'index.html').exists():
            raise RuntimeError('Biu 运行文件缺失，请重新解压或安装软件' if PACKAGED else 'Biu 尚未构建，请运行 setup.ps1')
        self.directory = tempfile.TemporaryDirectory(prefix='cloudmusic-biu-', ignore_cleanup_errors=True)
        (Path(self.directory.name) / 'profile').mkdir()
        env = {**os.environ, 'CLOUDMUSIC_BRIDGE_DIR': self.directory.name, 'ELECTRON_IS_DEV': '0'}
        with (LOG_DIR / 'biu.log').open('w', encoding='utf-8') as log:
            self.child = subprocess.Popen([str(exe), str(app_dir)], cwd=app_dir, env=env,
                                          stdout=log, stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW)
        until = time.monotonic() + 20
        try:
            while time.monotonic() < until:
                try:
                    if await self.send('ping', timeout=1.3) == 1:
                        return
                except RuntimeError:
                    if self.child.poll() is not None:
                        raise RuntimeError(f'Biu 启动失败，详见 {LOG_DIR / "biu.log"}') from None
            raise RuntimeError(f'Biu 启动超时，详见 {LOG_DIR / "biu.log"}')
        except BaseException:
            await self.close()
            raise

    async def send(self, command, timeout=12, **args):
        if not self.child or self.child.poll() is not None:
            raise RuntimeError('Biu 已关闭')
        directory = Path(self.directory.name)
        ident = uuid4().hex
        request = directory / f'request-{ident}.json'
        response = directory / f'response-{ident}.json'
        temporary = request.with_suffix('.tmp')
        deadline = time.monotonic() + timeout
        temporary.write_text(json.dumps({'command': command, 'args': args,
                                         'deadline': int((time.time() + timeout) * 1000)}), encoding='utf-8')
        temporary.replace(request)
        try:
            while time.monotonic() < deadline:
                if self.child.poll() is not None:
                    raise RuntimeError('Biu 已关闭')
                if response.exists():
                    result = json.loads(response.read_text(encoding='utf-8'))
                    if not result['ok']:
                        raise RuntimeError(result['error'])
                    return result.get('data')
                await asyncio.sleep(0.06)
            raise RuntimeError(f'Biu 操作超时（{command}）')
        finally:
            request.unlink(missing_ok=True)
            response.unlink(missing_ok=True)

    async def call(self, command, **args):
        async with self.lock:
            await self.start()
            return await self.send(command, **args)

    async def search(self, keyword, client):
        async with self.lock:
            await self.start()
            try:
                results = await self.send('search', keyword=keyword)
            except RuntimeError as error:
                if not str(error).startswith('B 站搜索返回'):
                    raise
                results = []
        if results:
            return results
        # The signed Biu endpoint sometimes returns an empty guest page. Try the public search endpoint.
        query = urlencode({'search_type': 'video', 'keyword': keyword[:150], 'order': 'totalrank', 'page': 1},
                          quote_via=quote)
        search_url = 'https://api.bilibili.com/x/web-interface/search/type?' + query
        headers = {'Referer': BILIBILI, 'User-Agent': USER_AGENT, 'Accept': 'application/json'}
        response = await client.get(search_url, headers=headers)
        if response.status_code == 412 or 500 <= response.status_code < 600:
            await asyncio.sleep(1)
            response = await client.get(search_url, headers=headers)
        response.raise_for_status()
        data = response.json()
        if data.get('code') != 0:
            raise RuntimeError(f'B 站搜索暂不可用（{data.get("code", "无状态")}）')
        return [{'bvid': row['bvid'], 'title': unescape(re.sub(r'<[^>]+>', '', row.get('title', ''))),
                 'author': row.get('author', ''), 'duration': row.get('duration', '')}
                for row in (data.get('data') or {}).get('result', [])
                if re.fullmatch(r'BV[a-zA-Z0-9]{10}', row.get('bvid') or '')]

    async def close(self):
        if self.child:
            if self.child.poll() is None:
                self.child.terminate()
                await asyncio.to_thread(self.child.wait, 5)
            self.child = None
        if self.directory:
            # Chromium can hold short-lived file handles while its subprocesses exit.
            self.directory.cleanup()
            self.directory = None
