from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4


BVID = re.compile(r'BV[a-zA-Z0-9]{10}')
VIDEO_HOSTS = {'www.bilibili.com', 'bilibili.com', 'm.bilibili.com'}
SHORT_HOSTS = {'b23.tv', 'bili2233.cn'}


def video_reference(value):
    query = value.strip()
    if BVID.fullmatch(query):
        return query, 1
    url = urlsplit(query)
    if not url.scheme and query.split('/')[0] in VIDEO_HOSTS | SHORT_HOSTS:
        url = urlsplit('https://' + query)
    if url.scheme not in {'http', 'https'} or url.username or url.hostname not in VIDEO_HOSTS:
        return None
    match = re.fullmatch(r'/video/(BV[a-zA-Z0-9]{10})/?', url.path)
    if not match:
        return None
    page = parse_qs(url.query).get('p', ['1'])[0]
    if not re.fullmatch(r'[1-9][0-9]{0,3}', page):
        raise ValueError('B 站分集编号无效')
    return match[1], int(page)


def duration_seconds(value):
    try:
        seconds = 0
        for part in str(value).split(':'):
            seconds = seconds * 60 + int(part)
        return max(0, seconds)
    except ValueError:
        return 0


@dataclass(frozen=True)
class Song:
    bvid: str
    title: str
    author: str = ''
    duration: int = 0
    page: int = 1

    @property
    def key(self):
        return self.bvid, self.page

    @classmethod
    def from_result(cls, result):
        return cls(result['bvid'], result.get('title') or result['bvid'], result.get('author') or '',
                   duration_seconds(result.get('duration', 0)), int(result.get('page', 1)))


@dataclass(frozen=True)
class Playlist:
    id: str
    name: str
    songs: tuple[Song, ...] = ()


class Library:
    def __init__(self, path):
        self.path = Path(path)
        if not self.path.exists():
            self.playlists = (Playlist(uuid4().hex, '我的收藏'),)
            self._save(self.playlists)
            return
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if data['version'] != 1:
                raise ValueError('unsupported version')
            self.playlists = tuple(Playlist(row['id'], row['name'], tuple(Song(**song) for song in row['songs']))
                                   for row in data['playlists'])
            if not self.playlists or len({row.id for row in self.playlists}) != len(self.playlists):
                raise ValueError('invalid playlists')
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f'歌单文件无法读取：{self.path}') from error

    def _save(self, playlists):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        data = {'version': 1, 'playlists': [asdict(playlist) for playlist in playlists]}
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(self.path)
        self.playlists = playlists

    def get(self, playlist_id):
        return next((row for row in self.playlists if row.id == playlist_id), None)

    def _name(self, name, except_id=None):
        name = name.strip()
        if not 1 <= len(name) <= 60:
            raise ValueError('歌单名称需要 1 到 60 个字符')
        if any(row.id != except_id and row.name.casefold() == name.casefold() for row in self.playlists):
            raise ValueError('已有同名歌单')
        return name

    def create(self, name):
        playlist = Playlist(uuid4().hex, self._name(name))
        self._save((*self.playlists, playlist))
        return playlist

    def _change(self, playlist):
        self._save(tuple(playlist if row.id == playlist.id else row for row in self.playlists))

    def rename(self, playlist, name):
        self._change(replace(playlist, name=self._name(name, playlist.id)))

    def delete(self, playlist):
        remaining = tuple(row for row in self.playlists if row.id != playlist.id)
        self._save(remaining or (Playlist(uuid4().hex, '我的收藏'),))

    def add(self, playlist, songs):
        known = {song.key for song in playlist.songs}
        unique = []
        for song in songs:
            if song.key not in known:
                known.add(song.key)
                unique.append(song)
        if unique:
            self._change(replace(playlist, songs=(*playlist.songs, *unique)))
        return len(unique)

    def remove(self, playlist, keys):
        self._change(replace(playlist, songs=tuple(song for song in playlist.songs if song.key not in keys)))

    def move(self, playlist, index, shift):
        target = index + shift
        if not 0 <= target < len(playlist.songs):
            return index
        songs = list(playlist.songs)
        songs[index], songs[target] = songs[target], songs[index]
        self._change(replace(playlist, songs=tuple(songs)))
        return target
