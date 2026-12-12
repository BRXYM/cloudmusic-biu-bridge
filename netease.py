from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
import json
import re
import unicodedata

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as MediaManager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
)

from sources import USER_AGENT


NETEASE = 'https://music.163.com/'


def normalized(text):
    return ''.join(char for char in unicodedata.normalize('NFKC', unescape(text)).casefold() if char.isalnum())


def title_keys(text):
    standard = normalized(text)
    suffix = re.search(r'[(（]([^()（）]+)[)）]\s*$', text)
    if suffix and not re.search(r'live|remix|ver\b|现场|演唱会|版|翻唱|伴奏|纯音乐|重制|混音|加速',
                                suffix[1], re.IGNORECASE):
        return {standard, normalized(text[:suffix.start()])} - {''}
    return {standard} - {''}


@dataclass(frozen=True)
class Track:
    source: str
    title: str
    artist: str
    album: str
    state: str
    duration: float
    position: float | None

    @property
    def key(self):
        return self.source, self.title, self.artist, self.album


class CloudMusic:
    def __init__(self, source_override=None):
        self.manager = None
        self.source_override = source_override

    async def sessions(self):
        if self.manager is None:
            self.manager = await MediaManager.request_async()
        return self.manager.get_sessions()

    def matches(self, source):
        if self.source_override:
            return source.casefold() == self.source_override.casefold()
        return bool(re.search(r'(?:^|[.\\/!_])(?:cloudmusic(?:\.exe)?|neteasecloudmusic)(?:$|[.!_])',
                              source, re.IGNORECASE))

    async def read_session(self, session):
        props = await session.try_get_media_properties_async()
        if not props.title.strip():
            return None
        state = session.get_playback_info().playback_status
        timeline = session.get_timeline_properties()
        duration = (timeline.end_time - timeline.start_time).total_seconds()
        position = None
        if duration > 0 and timeline.last_updated_time.year > 2000:
            position = (timeline.position - timeline.start_time).total_seconds()
            if state == PlaybackStatus.PLAYING:
                position += max(0, (datetime.now(timezone.utc) - timeline.last_updated_time).total_seconds())
            position = max(0, min(duration, position))
        return Track(session.source_app_user_model_id, props.title.strip(), props.artist.strip(),
                     props.album_title.strip(), state.name.lower(), max(0, duration), position)

    async def current(self):
        matches = []
        for session in await self.sessions():
            if self.matches(session.source_app_user_model_id):
                track = await self.read_session(session)
                if track:
                    matches.append(track)
        return max(matches, key=lambda track: track.state == 'playing', default=None)

    async def control(self, track, action, states=None):
        for session in await self.sessions():
            if session.source_app_user_model_id != track.source:
                continue
            fresh = await self.read_session(session)
            if not fresh or fresh.key != track.key or (states and fresh.state not in states):
                continue
            playback = session.get_playback_info().controls
            enabled, callback = {
                'pause': (playback.is_pause_enabled, session.try_pause_async),
                'play': (playback.is_play_enabled, session.try_play_async),
                'next': (playback.is_next_enabled, session.try_skip_next_async),
            }[action]
            return bool(enabled and await callback())
        return False


@dataclass(frozen=True)
class Song:
    id: int
    title: str
    duration: float
    vip: bool
    preview_url: str = ''
    preview_offset: float = 0.0


class NeteaseCatalog:
    def __init__(self, client):
        self.client = client

    async def request(self, endpoint, params):
        response = await self.client.get(NETEASE + 'api/' + endpoint, params=params,
                                         headers={'Referer': NETEASE, 'User-Agent': USER_AGENT})
        response.raise_for_status()
        result = response.json()
        if result.get('code') != 200:
            raise RuntimeError('网易云没有返回曲目信息')
        return result

    async def song(self, track):
        if not track.artist or not normalized(track.title):
            return None
        expected_artists = [normalized(name) for name in re.split(r'\s*[/、;；&]\s*|\s+,\s+', track.artist)]
        expected_artists = [name for name in expected_artists if name]
        if not expected_artists:
            return None

        def matching(search_song):
            if not title_keys(track.title) & title_keys(search_song.get('name', '')):
                return False
            artists = [normalized(artist['name']) for artist in search_song.get('artists', []) if artist.get('name')]
            return all(any(name == artist or (min(len(name), len(artist)) >= 2 and
                                             (artist.endswith(name) or name.endswith(artist)))
                           for artist in artists) for name in expected_artists)

        for query in [f'{track.title} {track.artist}', track.title]:
            search = await self.request('search/get/web', {'type': 1, 'limit': 20, 's': query})
            matches = [item for item in (search.get('result') or {}).get('songs', []) if matching(item)]
            if matches:
                break
        else:
            return None
        album_matches = [item for item in matches if track.album and
                         normalized((item.get('album') or {}).get('name', '')) == normalized(track.album)]
        if album_matches:
            matches = album_matches
        exact_titles = [item for item in matches if normalized(item['name']) == normalized(track.title)]
        if exact_titles:
            matches = exact_titles
        if track.duration > 60:
            duration_matches = [item for item in matches if abs(item.get('duration', 0) / 1000 - track.duration) < 4]
            if duration_matches:
                matches = duration_matches
        records = await self.request('v3/song/detail', {'c': json.dumps([{'id': item['id']} for item in matches[:8]])})
        privileges = {row['id']: row for row in records.get('privileges', [])}
        songs = [item for item in records.get('songs', []) if item['id'] in privileges]
        if not songs or len({(privileges[item['id']].get('fee'), privileges[item['id']].get('st', -1) < 0)
                             for item in songs}) != 1:
            return None
        item = songs[0]
        priv = privileges[item['id']]
        if priv.get('st', -1) < 0 or priv.get('fee') is None:
            return None
        song = Song(item['id'], item['name'], item.get('dt', 0) / 1000, False)
        # Fee 8 can be free at standard quality. A region block is also distinct from a VIP requirement.
        if priv['fee'] != 1:
            return song
        urls = await self.request('song/enhance/player/url/v1',
                                  {'ids': f'[{song.id}]', 'level': 'standard', 'encodeType': 'mp3'})
        stream = next((entry for entry in urls.get('data', []) if entry.get('id') == song.id), {})
        trial = stream.get('freeTrialInfo') or {}
        if stream.get('url') and stream.get('code') == 200 and not trial:
            return song
        vip = bool(trial) or (stream.get('code') == -110 and stream.get('fee') == 1)
        if not vip:
            return None
        preview_url = (stream.get('url') or '') if trial else ''
        return Song(song.id, song.title, song.duration, True, preview_url, float(trial.get('start', 0) or 0))
