import time
import unittest
from unittest.mock import AsyncMock

import httpx

from library import Song
from local_api import LocalAudioAPI


TRACK = Song('BV1BZbSzZEGT', '晴天', 'UP 主', 270)
TOKEN = 'a' * 43


class LocalAudioTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []

        def upstream(request):
            self.requests.append(request)
            return httpx.Response(206, headers={'Content-Range': 'bytes 2-5/12', 'Content-Length': '4'},
                                  stream=httpx.ByteStream(b'audio'[0:4]))

        self.client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        self.lookup = AsyncMock(return_value=([TRACK], 0))
        self.resolve = AsyncMock(return_value={'bvid': TRACK.bvid, 'page': 1, 'title': TRACK.title,
                                              'audioUrl': 'https://audio.mcdn.bilivideo.cn:8082/test.m4a'})
        self.service = LocalAudioAPI(self.client, self.lookup, self.resolve, TOKEN, port=0)
        await self.service.start()
        self.caller = httpx.AsyncClient(base_url=self.service.url, trust_env=False)
        self.auth = {'Authorization': 'Bearer ' + TOKEN}

    async def asyncTearDown(self):
        await self.caller.aclose()
        await self.service.close()
        await self.client.aclose()

    async def test_requires_token_and_local_host(self):
        path = '/v1/search'
        self.assertEqual((await self.caller.get(path)).status_code, 401)
        self.assertEqual((await self.caller.get(path, headers={**self.auth, 'Host': 'outside.example'})).status_code, 403)
        self.lookup.assert_not_awaited()
        result = await self.caller.get(path, params={'q': TRACK.title}, headers=self.auth)
        self.assertEqual(result.json()['tracks'][0]['bvid'], TRACK.bvid)

    async def test_ticket_plays_ranged_audio_without_exposing_provider_url(self):
        result = await self.caller.post('/v1/resolve', json={'bvid': TRACK.bvid}, headers=self.auth)
        self.assertEqual(result.status_code, 200, result.text)
        ticket = result.json()
        self.assertGreater(ticket['expires_at'], time.time())
        self.assertTrue(ticket['url'].startswith(self.service.url))
        chunk = await self.caller.get(ticket['url'], headers={'Range': 'bytes=2-5'})
        self.assertEqual(chunk.status_code, 206, chunk.text)
        self.assertEqual(chunk.content, b'audi')
        self.assertEqual(chunk.headers['Content-Range'], 'bytes 2-5/12')
        self.assertEqual(self.requests[0].headers['Range'], 'bytes=2-5')
        self.assertNotIn('Authorization', self.requests[0].headers)

    async def test_invalid_input_and_unapproved_source_are_rejected(self):
        path = '/v1/resolve'
        response = await self.caller.post(path, json={'bvid': TRACK.bvid, 'page': True}, headers=self.auth)
        self.assertEqual(response.status_code, 400)
        self.resolve.assert_not_awaited()
        self.resolve.return_value['audioUrl'] = 'http://127.0.0.1/other-service'
        response = await self.caller.post(path, json={'bvid': TRACK.bvid}, headers=self.auth)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.requests, [])
