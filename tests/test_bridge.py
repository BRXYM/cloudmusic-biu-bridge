from dataclasses import replace
import random
import unittest
from unittest.mock import AsyncMock

from controller import Controller
from fingerprint import FRAME_SECONDS, compare
from library import Song
from netease import Track


class FingerprintTests(unittest.TestCase):
    def test_aligns_shifted_recording_and_rejects_unrelated_audio(self):
        random_bits = random.Random(23)
        track = [random_bits.getrandbits(32) for _ in range(400)]
        unrelated = [random_bits.getrandbits(32) for _ in track]
        reference = [frame ^ 3 for frame in track[24:120]]
        match = compare(reference, track)
        self.assertIsNotNone(match)
        self.assertAlmostEqual(match.candidate_start, 24 * FRAME_SECONDS)
        self.assertIsNone(compare(reference, unrelated))
        self.assertIsNone(compare([0] * 150, track))
        self.assertIsNone(compare(track[:45], track))


class HandoffTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bridge = Controller(lambda *args: None)
        self.track = Track('cloudmusic.exe', 'Title', 'Artist', '', 'playing', 0, None)
        self.current = self.track
        self.ops = []
        self.bridge.cloud.current = AsyncMock(side_effect=lambda: self.current)
        self.bridge.cloud.control = AsyncMock(side_effect=self.control)
        self.bridge.biu.call = AsyncMock(side_effect=self.biu_play)
        self.bridge.stop_biu = AsyncMock()
        self.candidate = Song('BV1xx411c7mD', 'Title', 'Uploader', 180)

    async def control(self, track, action, states):
        self.ops.append(action)
        if action == 'pause':
            self.current = replace(track, state='paused')
        elif action == 'play':
            self.current = replace(track, state='playing')
        elif action == 'next':
            self.current = replace(track, title='Next', state='playing')
        return True

    async def biu_play(self, command, **kwargs):
        self.assertEqual(self.current.state, 'paused')
        self.ops.append('biu:' + command)
        return 'playing'

    async def take_over(self):
        await self.bridge.take_over(self.track, self.candidate, {'id': 'test'}, 0, 0.95, manual=False)

    async def test_confirmed_pause_precedes_biu_and_advance_returns_to_queue(self):
        await self.take_over()
        self.assertEqual(self.ops, ['pause', 'biu:play'])
        self.assertIsNotNone(self.bridge.owned)
        await self.bridge.advance()
        self.assertEqual(self.ops[-1], 'next')
        self.assertEqual(self.current.title, 'Next')
        self.assertIsNone(self.bridge.owned)
        self.bridge.stop_biu.assert_awaited_once()

    async def test_playback_failure_restores_netease(self):
        self.bridge.biu.call.side_effect = RuntimeError('Biu unavailable')
        with self.assertRaisesRegex(RuntimeError, 'unavailable'):
            await self.take_over()
        self.assertEqual(self.ops, ['pause', 'play'])
        self.assertIsNone(self.bridge.owned)

    async def test_stale_track_produces_no_playback_actions(self):
        self.current = replace(self.track, title='Other')
        await self.take_over()
        self.assertEqual(self.ops, [])
        self.bridge.biu.call.assert_not_called()

    async def test_structured_biu_end_event_returns_to_netease(self):
        await self.take_over()
        self.bridge.biu.child = type('Running', (), {'poll': lambda _: None})()
        self.bridge.biu.call = AsyncMock(return_value={'state': 'ended', 'duration': 180, 'position': 180})
        await self.bridge.update_handoff(self.current)
        self.assertEqual(self.ops[-1], 'next')
        self.assertIsNone(self.bridge.owned)
