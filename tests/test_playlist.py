import tempfile
from pathlib import Path
import unittest
from unittest.mock import AsyncMock

from library import Library, Song, video_reference
from player import Playback, Player


A = Song('BV1xx411c7mD', 'A')
B = Song('BV1y8411i7Dd', 'B')
C = Song('BV13L4y1M7Zs', 'C')


class LibraryTests(unittest.TestCase):
    def test_edits_are_saved_and_same_video_parts_remain_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'playlists.json'
            library = Library(path)
            playlist = library.create('通勤')
            second_part = Song(A.bvid, 'A · P2', page=2)
            self.assertEqual(library.add(playlist, [A, B, A, second_part]), 3)
            library.move(library.get(playlist.id), 2, -1)
            library.rename(library.get(playlist.id), '早班')
            library.remove(library.get(playlist.id), {B.key})
            reopened = Library(path)
            playlist = reopened.get(playlist.id)
            self.assertEqual(playlist.name, '早班')
            self.assertEqual(playlist.songs, (A, second_part))
            reopened.delete(playlist)
            self.assertIsNone(Library(path).get(playlist.id))

    def test_bili_reference_handles_pages_and_ignores_unrelated_hosts(self):
        self.assertEqual(video_reference(A.bvid), (A.bvid, 1))
        self.assertEqual(video_reference(f'https://www.bilibili.com/video/{A.bvid}/?p=4'), (A.bvid, 4))
        self.assertIsNone(video_reference(f'https://elsewhere.test/video/{A.bvid}'))
        with self.assertRaises(ValueError):
            video_reference(f'https://www.bilibili.com/video/{A.bvid}/?p=-1')


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_end_of_song_starts_the_next_available_audio(self):
        events = []
        player = Player(lambda kind, value: events.append((kind, value)))
        player.playlist, player.songs, player.index = '早班', (A, B, C), 0
        player.playback = Playback(song=A, state='playing', duration=90)
        player.biu.child = type('Running', (), {'poll': lambda _: None})()
        player.biu.call = AsyncMock(return_value={'state': 'ended', 'duration': 90})
        player.start_track = AsyncMock(side_effect=[RuntimeError('removed'), None])
        await player.poll()
        self.assertEqual(player.start_track.await_args.args, ('早班', (A, B, C), 2))
        self.assertEqual(player.start_track.await_count, 2)

    async def test_manual_next_does_not_loop_unless_selected(self):
        player = Player(lambda *_: None)
        player.playlist, player.songs, player.index = '早班', (A, B), 1
        player.start_track = AsyncMock()
        await player.advance(1)
        player.start_track.assert_not_awaited()
        player.repeat = True
        await player.advance(1)
        player.start_track.assert_awaited_once_with('早班', (A, B), 0)
