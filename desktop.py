import asyncio
import logging
from threading import Thread

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QClipboard, QFont, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QFrame, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox,
    QPushButton, QSlider, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from desktop_style import STYLES
from player import Playback, Player
from sources import LOG_DIR, RUNTIME


NAME = '自选歌单'


def duration(seconds):
    seconds = max(0, int(seconds))
    return f'{seconds // 60}:{seconds % 60:02}'


def label(text='', role='', wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(role)
    widget.setWordWrap(wrap)
    return widget


def button(text, action, role=''):
    widget = QPushButton(text)
    widget.setObjectName(role)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.clicked.connect(action)
    return widget


def column(widget, margin=0, gap=10):
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(gap)
    return layout


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for widget in items:
        if widget is None:
            layout.addStretch(1)
        else:
            layout.addWidget(widget)
    return layout


def frame(role='card', margin=18):
    widget = QFrame()
    widget.setObjectName(role)
    return widget, column(widget, margin)


def track_table(title='歌曲'):
    table = QTableWidget(0, 3)
    table.setHorizontalHeaderLabels([title, 'UP 主', '时长'])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(37)
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
    header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
    table.setColumnWidth(1, 130)
    table.setColumnWidth(2, 68)
    return table


def fill_tracks(table, tracks):
    table.clearContents()
    table.setRowCount(len(tracks))
    for i, song in enumerate(tracks):
        for j, value in enumerate((song.title, song.author, duration(song.duration) if song.duration else '—')):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            table.setItem(i, j, item)


def selected(table):
    return sorted(index.row() for index in table.selectionModel().selectedRows())


class Desktop(QMainWindow):
    events = Signal(str, object)
    worker_finished = Signal()

    def __init__(self, library, api_port, start_api=False, source_id=None):
        super().__init__()
        self.library = library
        self.current = library.playlists[0]
        self.api_port = api_port
        self.api_connection = None
        self.follow_enabled = False
        self.follow_owned = False
        self.follow_track = None
        self.follow_candidates = []
        self.results = []
        self.playback = Playback()
        self.loop = None
        self.player = None
        self.closing = False
        self.finished = False
        self.setWindowTitle(NAME)
        self.resize(1110, 710)
        self.setMinimumSize(860, 580)
        if (RUNTIME / 'app.ico').exists():
            self.setWindowIcon(QIcon(str(RUNTIME / 'app.ico')))
        self.build()
        self.refresh_library()
        self.events.connect(self.update_from_worker, Qt.ConnectionType.QueuedConnection)
        self.worker_finished.connect(self.handle_worker_finished, Qt.ConnectionType.QueuedConnection)
        Thread(target=self.run, args=(start_api, source_id), daemon=True).start()

    def build(self):
        app = QWidget()
        app.setObjectName('workspace')
        self.setCentralWidget(app)
        root = column(app, 14, 12)
        body = QHBoxLayout()
        body.setSpacing(14)
        rail, navigation = frame('rail', 13)
        rail.setFixedWidth(218)
        branding = row(label(NAME, 'brand'))
        branding.setContentsMargins(9, 3, 0, 10)
        navigation.addLayout(branding)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.playlist_page())
        self.pages.addWidget(self.follow_page())
        self.pages.addWidget(self.search_page())
        self.pages.addWidget(self.api_page())
        self.nav = QButtonGroup(self)
        for index, text in enumerate(('我的歌单', '跟随网易云', '搜索 B 站', '本机音频接口')):
            entry = button(text, lambda _=False, index=index: self.navigate(index), 'nav')
            entry.setCheckable(True)
            self.nav.addButton(entry, index)
            navigation.addWidget(entry)
        self.nav.button(0).setChecked(True)
        navigation.addSpacing(12)
        navigation.addLayout(row(label('歌单', 'label'), None, button('＋ 新建', self.create_playlist)))
        self.playlists = QListWidget()
        self.playlists.currentRowChanged.connect(self.select_playlist)
        navigation.addWidget(self.playlists, 1)
        navigation.addLayout(row(button('重命名', self.rename_playlist), button('删除歌单', self.delete_playlist)))
        body.addWidget(rail)
        body.addWidget(self.pages, 1)
        root.addLayout(body, 1)
        root.addWidget(self.build_transport())
        self.notice = label('', 'muted', wrap=True)
        root.addWidget(self.notice)
        QShortcut(QKeySequence('Ctrl+F'), self, activated=self.open_search)

    def playlist_page(self):
        page, layout = frame()
        self.playlist_title = label('', 'title')
        self.playlist_count = label('', 'muted')
        layout.addLayout(row(self.playlist_title, self.playlist_count, None,
                             button('搜索加歌', self.open_search), button('播放全部', lambda: self.play_at(0), 'primary')))
        self.tracks = track_table()
        self.tracks.cellDoubleClicked.connect(lambda index, _: self.play_at(index))
        self.playlist_content = QStackedWidget()
        empty, empty_layout = frame('summary', 22)
        empty_layout.addStretch()
        empty_layout.addWidget(label('这张歌单还没有歌曲', 'heading'), 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(label('用歌名、歌手或 B 站视频链接找到想听的版本。', 'muted', True),
                               0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(button('搜索 B 站', self.open_search, 'primary'), 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch()
        self.playlist_content.addWidget(empty)
        self.playlist_content.addWidget(self.tracks)
        layout.addWidget(self.playlist_content, 1)
        self.playlist_tools = QWidget()
        self.playlist_tools.setLayout(row(button('播放所选', self.play_selected), button('上移', lambda: self.move_tracks(-1)),
                                          button('下移', lambda: self.move_tracks(1)), None, button('移除', self.remove)))
        layout.addWidget(self.playlist_tools)
        return page

    def search_page(self):
        page, layout = frame()
        layout.addWidget(label('搜索 B 站', 'title'))
        self.query = QLineEdit()
        self.query.setPlaceholderText('搜索歌名、歌手，或粘贴 B 站视频链接')
        self.query.setMaxLength(2048)
        self.query.returnPressed.connect(self.search)
        self.search_button = button('搜索 / 解析', self.search, 'primary')
        search_row = row(self.query, self.search_button)
        search_row.setStretch(0, 1)
        layout.addLayout(search_row)
        self.search_results = track_table('视频或分集')
        self.search_results.cellDoubleClicked.connect(lambda *_: self.add_results())
        layout.addWidget(self.search_results, 1)
        self.destination = label('', 'muted')
        layout.addLayout(row(button('添加所选', self.add_results, 'primary'), button('试听所选', self.preview),
                             None, self.destination))
        return page

    def follow_page(self):
        page, layout = frame()
        self.follow_badge = label('跟随已关闭', 'muted')
        self.follow_toggle = button('开启自动跟随', self.toggle_follow, 'primary')
        layout.addLayout(row(label('跟随网易云', 'title'), None, self.follow_badge, self.follow_toggle))
        layout.addWidget(label('开启网易云客户端的「设置 → 系统 → 开启 SMTC」，在网易云里照常播放。', 'muted', True))
        summary, fields = frame('summary', 14)
        fields.addWidget(label('网易云当前曲目', 'label'))
        self.follow_now = label('等待播放', 'heading')
        self.follow_status = label('会员曲目通过音频指纹比对后，自动改用 B 站音源。播完继续网易云队列。', wrap=True)
        fields.addWidget(self.follow_now)
        fields.addWidget(self.follow_status)
        layout.addWidget(summary)
        self.candidates = track_table('B 站候选')
        self.candidates.cellDoubleClicked.connect(lambda *_: self.select_follow())
        layout.addWidget(self.candidates, 1)
        self.retry_follow = button('重新匹配', lambda: self.send('follow-command', 'retry'))
        self.select_candidate = button('播放所选', self.select_follow)
        self.return_cloud = button('交回网易云', lambda: self.send('follow-command', 'return'))
        for control in (self.retry_follow, self.select_candidate, self.return_cloud):
            control.setDisabled(True)
        layout.addLayout(row(self.retry_follow, self.select_candidate, None, self.return_cloud))
        return page

    def api_page(self):
        page, layout = frame()
        layout.addWidget(label('本机音频接口', 'title'))
        layout.addWidget(label('其他应用可以在本机搜索 B 站、获取播放链接，再用自己的播放器播放。', 'muted', True))
        summary, fields = frame('summary', 15)
        self.api_address = label('接口已关闭', 'heading')
        self.api_address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        fields.addWidget(label('服务地址', 'label'))
        fields.addWidget(self.api_address)
        self.api_toggle = button('启用接口', self.toggle_api, 'primary')
        self.api_copy = button('复制地址和令牌', self.copy_api)
        self.api_copy.setDisabled(True)
        fields.addLayout(row(self.api_toggle, self.api_copy, None))
        layout.addWidget(summary)
        layout.addWidget(label('GET  /v1/search\nPOST  /v1/resolve\nGET  /v1/audio/…', 'muted'))
        layout.addStretch()
        return page

    def build_transport(self):
        transport, layout = frame('transport', 12)
        self.now = label('当前没有播放', 'heading')
        self.context = label('', 'muted')
        self.timeline = QSlider(Qt.Orientation.Horizontal)
        self.timeline.setRange(0, 1)
        self.timeline.setEnabled(False)
        self.timeline.sliderReleased.connect(lambda: self.send('seek', self.timeline.value()))
        self.timeline.actionTriggered.connect(self.keyboard_seek)
        self.time = label('0:00 / 0:00', 'muted')
        self.prev = button('上一首', lambda: self.send('step', -1))
        self.play_toggle = button('播放', self.toggle_play, 'primary')
        self.next = button('下一首', self.next_track)
        self.repeat = QCheckBox('列表循环')
        self.repeat.toggled.connect(lambda enabled: self.send('repeat', enabled))
        volume = QSlider(Qt.Orientation.Horizontal)
        volume.setRange(0, 100)
        volume.setValue(50)
        volume.setFixedWidth(95)
        volume.valueChanged.connect(lambda value: self.send('volume', value / 100))
        layout.addLayout(row(self.now, None, self.context))
        timeline = row(self.timeline, self.time)
        timeline.setStretch(0, 1)
        layout.addLayout(timeline)
        layout.addLayout(row(self.prev, self.play_toggle, self.next, self.repeat, None, label('音量', 'muted'), volume))
        return transport

    def navigate(self, index):
        self.pages.setCurrentIndex(index)
        self.nav.button(index).setChecked(True)

    def open_search(self):
        self.navigate(2)
        self.query.setFocus()

    def refresh_library(self, playlist_id=None, index=None):
        self.current = self.library.get(playlist_id or self.current.id) or self.library.playlists[0]
        self.playlists.blockSignals(True)
        self.playlists.clear()
        self.playlists.addItems([p.name for p in self.library.playlists])
        self.playlists.setCurrentRow(self.library.playlists.index(self.current))
        self.playlists.blockSignals(False)
        name = self.current.name
        self.playlist_title.setText(name if len(name) <= 16 else name[:15] + '…')
        self.playlist_title.setToolTip(name)
        self.playlist_count.setText(f'{len(self.current.songs)} 首')
        self.destination.setText(f'添加到 · {name[:24]}')
        self.destination.setToolTip(name)
        self.playlist_content.setCurrentIndex(int(bool(self.current.songs)))
        self.playlist_tools.setVisible(bool(self.current.songs))
        fill_tracks(self.tracks, self.current.songs)
        if index is not None and 0 <= index < len(self.current.songs):
            self.tracks.selectRow(index)

    def select_playlist(self, index):
        if 0 <= index < len(self.library.playlists):
            self.refresh_library(self.library.playlists[index].id)
            self.navigate(0)

    def change_library(self, operation, *args):
        try:
            return operation(*args)
        except (OSError, ValueError) as error:
            self.notice.setText(str(error))
            return None

    def create_playlist(self):
        name, accepted = QInputDialog.getText(self, '新建歌单', '歌单名称')
        if accepted:
            playlist = self.change_library(self.library.create, name)
            if playlist:
                self.refresh_library(playlist.id)
                self.navigate(0)

    def rename_playlist(self):
        name, accepted = QInputDialog.getText(self, '重命名', '歌单名称', text=self.current.name)
        if accepted:
            self.change_library(self.library.rename, self.current, name)
            self.refresh_library()

    def delete_playlist(self):
        response = QMessageBox.question(self, '删除歌单', f'删除「{self.current.name}」？',
                                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                        QMessageBox.StandardButton.No)
        if response == QMessageBox.StandardButton.Yes:
            self.change_library(self.library.delete, self.current)
            self.refresh_library()

    def remove(self):
        keys = {self.current.songs[i].key for i in selected(self.tracks)}
        if keys:
            self.change_library(self.library.remove, self.current, keys)
            self.refresh_library()

    def move_tracks(self, step):
        rows = selected(self.tracks)
        if len(rows) == 1:
            self.refresh_library(index=self.change_library(self.library.move, self.current, rows[0], step))

    def search(self):
        text = self.query.text().strip()
        if text and self.search_button.isEnabled() and self.send('search', text):
            self.search_button.setDisabled(True)
            self.notice.setText('正在搜索 B 站…')

    def add_results(self):
        songs = [self.results[i] for i in selected(self.search_results)]
        if songs:
            count = self.change_library(self.library.add, self.current, songs)
            if count is not None:
                self.refresh_library()
                self.notice.setText(f'已添加 {count} 首到「{self.current.name}」' if count else '所选歌曲已在这张歌单')

    def preview(self):
        rows = selected(self.search_results)
        if rows:
            self.send('play', '试听', (self.results[rows[0]],), 0)

    def play_at(self, index):
        if 0 <= index < len(self.current.songs):
            self.send('play', self.current.name, self.current.songs, index)
        else:
            self.open_search()

    def play_selected(self):
        rows = selected(self.tracks)
        if rows:
            self.play_at(rows[0])

    def toggle_follow(self):
        if self.send('follow', not self.follow_enabled):
            self.follow_toggle.setDisabled(True)

    def select_follow(self):
        rows = selected(self.candidates)
        if len(rows) == 1:
            self.send('follow-command', 'select', self.follow_candidates[rows[0]])

    def toggle_api(self):
        if self.send('api', self.api_connection is None, self.api_port):
            self.api_toggle.setDisabled(True)

    def copy_api(self):
        if self.api_connection:
            url, token = self.api_connection
            QApplication.clipboard().setText(f'{url}\nAuthorization: Bearer {token}', QClipboard.Mode.Clipboard)
            self.notice.setText('地址和令牌已复制')

    def toggle_play(self):
        if self.follow_enabled:
            self.send('follow-command', 'toggle')
        elif self.playback.song:
            self.send('toggle')
        else:
            rows = selected(self.tracks)
            self.play_at(rows[0] if rows else 0)

    def next_track(self):
        if self.follow_enabled:
            self.send('follow-command', 'next')
        else:
            self.send('step', 1)

    def keyboard_seek(self, _):
        if self.timeline.hasFocus() and not self.timeline.isSliderDown():
            self.send('seek', self.timeline.sliderPosition())

    def draw_transport(self):
        state = self.playback
        if self.follow_enabled:
            self.now.setText(self.follow_track.title[:60] if self.follow_track else '等待网易云播放')
            self.context.setText('Biu 接管中' if self.follow_owned else '跟随网易云')
            self.play_toggle.setText('暂停 / 继续')
        else:
            self.now.setText(state.song.title[:60] if state.song else '当前没有播放')
            status = {'paused': '已暂停', 'ended': '已播完', 'error': '音源中断'}.get(state.state, 'B 站')
            self.context.setText(f'{state.playlist} · {status}' if state.song else '')
            self.play_toggle.setText('暂停' if state.state == 'playing' else '播放')
        self.play_toggle.setEnabled(not self.follow_enabled or self.follow_owned)
        self.next.setEnabled(not self.follow_enabled or self.follow_owned)
        self.prev.setEnabled(not self.follow_enabled)
        self.repeat.setEnabled(not self.follow_enabled)
        self.timeline.setEnabled(not self.follow_enabled and state.duration > 0)
        if not self.timeline.isSliderDown():
            self.timeline.setRange(0, max(1, int(state.duration)))
            self.timeline.setValue(int(state.position))
        self.time.setText(f'{duration(state.position)} / {duration(state.duration)}')

    def run(self, start_api, source_id):
        async def start():
            self.loop = asyncio.get_running_loop()
            self.player = Player(self.events.emit, source_id)
            if self.closing:
                self.player.quit.set()
            await self.player.run(self.api_port if start_api else None)

        try:
            asyncio.run(start())
        except Exception:
            logging.exception('Playback service stopped')
            self.events.emit('notice', f'播放器已停止，详见 {LOG_DIR / "playlist.log"}')
        finally:
            self.worker_finished.emit()

    def send(self, action, *args):
        if self.loop and self.loop.is_running() and self.player and (not self.closing or action == 'quit'):
            asyncio.run_coroutine_threadsafe(self.player.action(action, args), self.loop)
            return True
        return False

    @Slot(str, object)
    def update_from_worker(self, kind, value):
        if kind == 'playback':
            self.playback = value
            self.draw_transport()
        elif kind == 'results':
            self.results, index = value
            fill_tracks(self.search_results, self.results)
            if self.results:
                self.search_results.selectRow(index)
            self.search_button.setEnabled(True)
            self.notice.setText(f'找到 {len(self.results)} 条结果' if self.results else '未找到可用候选')
        elif kind in {'notice', 'search-error'}:
            self.notice.setText(value)
            if kind == 'search-error':
                self.search_button.setEnabled(True)
        elif kind == 'api':
            self.api_connection = value
            self.api_address.setText(value[0] if value else '接口已关闭')
            self.api_toggle.setText('停用接口' if value else '启用接口')
            self.api_toggle.setEnabled(True)
            self.api_copy.setEnabled(value is not None)
        elif kind.startswith('follow-'):
            self.update_follow(kind, value)

    def update_follow(self, kind, value):
        if kind == 'follow-state':
            self.follow_enabled = value
            self.follow_badge.setText('跟随中' if value else '跟随已关闭')
            self.follow_toggle.setText('停止跟随' if value else '开启自动跟随')
            self.follow_toggle.setEnabled(True)
            if not value:
                self.follow_track = None
                self.follow_owned = False
                self.follow_candidates = []
                self.follow_now.setText('等待播放')
                self.follow_status.setText('开启后自动读取网易云当前曲目。')
                fill_tracks(self.candidates, [])
        elif kind == 'follow-track':
            self.follow_track = value
            self.follow_now.setText(f'{value.title[:70]} · {value.artist[:36]}' if value else '等待播放')
        elif kind == 'follow-candidates':
            self.follow_candidates = value
            fill_tracks(self.candidates, value)
        elif kind == 'follow-status':
            self.follow_status.setText(value)
        elif kind == 'follow-owned':
            self.follow_owned = value
        self.retry_follow.setEnabled(self.follow_enabled and self.follow_track is not None and not self.follow_owned)
        self.select_candidate.setEnabled(self.follow_enabled and bool(self.follow_candidates) and not self.follow_owned)
        self.return_cloud.setEnabled(self.follow_owned)
        self.draw_transport()

    @Slot()
    def handle_worker_finished(self):
        self.finished = True
        if self.closing:
            self.close()

    def closeEvent(self, event):
        if self.finished:
            event.accept()
            return
        self.closing = True
        self.notice.setText('正在关闭播放器…')
        self.send('quit')
        event.ignore()


def make_application():
    app = QApplication([])
    app.setApplicationName(NAME)
    app.setStyle('Fusion')
    app.setFont(QFont('Microsoft YaHei UI', 10))
    app.setStyleSheet(STYLES)
    return app
