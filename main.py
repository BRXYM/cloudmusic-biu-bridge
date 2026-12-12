import argparse
import asyncio
import ctypes
from ctypes import wintypes
import logging
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from library import Library
from player import Playback, Player
from sources import Biu, DATA_DIR, LOG_DIR, PACKAGED, RUNTIME


NAME = '自选歌单'
BG = '#f5f2ef'
SIDE = '#ece7e2'
CARD = '#fffdfa'
INK = '#25202a'
MUTED = '#6e6572'
ACCENT = '#6246a5'
EDGE = '#e1d9df'
FONT = 'Microsoft YaHei UI'


def clock(seconds):
    value = max(0, int(seconds))
    return f'{value // 60}:{value % 60:02}'


class App:
    def __init__(self, root, library):
        self.root = root
        self.library = library
        self.playlist = library.playlists[0]
        self.messages = queue.SimpleQueue()
        self.loop = None
        self.player = None
        self.playback = Playback()
        self.results = []
        self.closing = False
        self.searching = False
        self.seeking = False
        self.query = tk.StringVar()
        self.heading = tk.StringVar()
        self.count = tk.StringVar()
        self.now = tk.StringVar(value='当前没有播放')
        self.context = tk.StringVar()
        self.time = tk.StringVar(value='0:00 / 0:00')
        self.notice = tk.StringVar(value='搜索歌名或粘贴 B 站视频链接，添加到你的歌单。')
        self.progress = tk.DoubleVar()
        self.volume = tk.DoubleVar(value=50)
        self.repeat = tk.BooleanVar()
        root.title(NAME)
        root.geometry('930x630')
        root.minsize(790, 530)
        root.configure(bg=BG)
        icon = RUNTIME / 'app.ico'
        if icon.is_file():
            root.iconbitmap(str(icon))
        self.styles()
        self.layout()
        self.refresh_library()
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(90, self.refresh)

    def styles(self):
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('Music.TButton', font=(FONT, 9), padding=(10, 7), foreground=INK,
                        background=CARD, bordercolor=EDGE, relief='flat')
        style.map('Music.TButton', background=[('active', '#ede6f7')], foreground=[('disabled', '#a39aa9')])
        style.configure('Accent.TButton', font=(FONT, 9, 'bold'), padding=(12, 7),
                        foreground='white', background=ACCENT, bordercolor=ACCENT, relief='flat')
        style.map('Accent.TButton', background=[('active', '#51358e')])
        style.configure('Music.TNotebook', background=BG, borderwidth=0)
        style.configure('Music.TNotebook.Tab', font=(FONT, 10), padding=(15, 8), background=SIDE)
        style.map('Music.TNotebook.Tab', background=[('selected', CARD)], foreground=[('selected', ACCENT)])
        style.configure('Music.Treeview', font=(FONT, 10), rowheight=34, background=CARD,
                        foreground=INK, fieldbackground=CARD, borderwidth=0)
        style.map('Music.Treeview', background=[('selected', '#eae2f8')], foreground=[('selected', INK)])
        style.configure('Music.Treeview.Heading', font=(FONT, 9, 'bold'), background=BG,
                        foreground=MUTED, relief='flat', padding=(6, 8))
        style.configure('Music.TCheckbutton', font=(FONT, 9), foreground=INK, background=CARD)
        style.map('Music.TCheckbutton', background=[('active', CARD)])
        style.configure('Music.Horizontal.TScale', background=CARD, troughcolor='#e8e1ed', sliderlength=13)

    def button(self, parent, label, action, primary=False, side='left'):
        widget = ttk.Button(parent, text=label, command=action,
                            style='Accent.TButton' if primary else 'Music.TButton')
        widget.pack(side=side, padx=(0, 6) if side == 'left' else (6, 0))
        return widget

    def label(self, parent, *, text='', variable=None, size=9, color=MUTED, bold=False, bg=CARD):
        return tk.Label(parent, text=text, textvariable=variable, fg=color, bg=bg,
                        font=(FONT, size, 'bold' if bold else 'normal'), anchor='w')

    def layout(self):
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill='both', expand=True, padx=16, pady=(16, 10))
        sidebar = tk.Frame(body, bg=SIDE, width=213, padx=13, pady=13)
        sidebar.pack(side='left', fill='y', padx=(0, 15))
        sidebar.pack_propagate(False)
        self.label(sidebar, text=NAME, size=20, color=INK, bold=True, bg=SIDE).pack(fill='x')
        side_header = tk.Frame(sidebar, bg=SIDE)
        side_header.pack(fill='x', pady=(18, 8))
        self.label(side_header, text='我的歌单', color=INK, bold=True, bg=SIDE).pack(side='left')
        self.button(side_header, '＋ 新建', lambda: self.edit_playlist('create'), side='right')
        self.sidebar = tk.Listbox(sidebar, bg=CARD, fg=INK, selectbackground='#e6dcf6', selectforeground=INK,
                                  highlightthickness=0, activestyle='none', borderwidth=0, exportselection=False,
                                  font=(FONT, 11))
        self.sidebar.pack(fill='both', expand=True)
        self.sidebar.bind('<<ListboxSelect>>', self.select_playlist)
        side_tools = tk.Frame(sidebar, bg=SIDE)
        side_tools.pack(fill='x', pady=(10, 0))
        self.button(side_tools, '重命名', lambda: self.edit_playlist('rename'))
        self.button(side_tools, '删除歌单', lambda: self.edit_playlist('delete'))

        self.tabs = ttk.Notebook(body, style='Music.TNotebook')
        self.tabs.pack(side='left', fill='both', expand=True)
        playlist_panel = tk.Frame(self.tabs, bg=CARD, padx=16, pady=14)
        search_panel = tk.Frame(self.tabs, bg=CARD, padx=16, pady=14)
        self.tabs.add(playlist_panel, text='歌单')
        self.tabs.add(search_panel, text='搜索 B 站')
        header = tk.Frame(playlist_panel, bg=CARD)
        header.pack(fill='x')
        self.label(header, variable=self.heading, size=17, color=INK, bold=True).pack(side='left')
        self.label(header, variable=self.count).pack(side='left', padx=11)
        self.button(header, '搜索加歌', self.open_search, side='right')
        self.button(header, '播放全部', lambda: self.play_song(0), primary=True, side='right')
        self.tracks = self.table(playlist_panel, '歌曲', pady=(12, 9))
        self.tracks.bind('<Double-1>', self.play_row)
        tools = tk.Frame(playlist_panel, bg=CARD)
        tools.pack(fill='x')
        self.button(tools, '播放所选', self.play_row)
        self.button(tools, '上移', lambda: self.move(-1))
        self.button(tools, '下移', lambda: self.move(1))
        self.button(tools, '移除', self.remove, side='right')

        self.label(search_panel, text='歌名、歌手、BV 号或 B 站视频链接', color=INK, bold=True).pack(fill='x')
        search_tools = tk.Frame(search_panel, bg=CARD)
        search_tools.pack(fill='x', pady=(8, 0))
        self.entry = ttk.Entry(search_tools, textvariable=self.query, font=(FONT, 11))
        self.entry.pack(fill='x', side='left', expand=True, ipady=5, padx=(0, 8))
        self.entry.bind('<Return>', self.search)
        self.search_button = self.button(search_tools, '搜索 / 解析', self.search, primary=True, side='right')
        self.search_rows = self.table(search_panel, '视频或分集', pady=(12, 9))
        self.search_rows.bind('<Double-1>', self.add_results)
        search_actions = tk.Frame(search_panel, bg=CARD)
        search_actions.pack(fill='x')
        self.button(search_actions, '添加所选', self.add_results, primary=True)
        self.button(search_actions, '试听所选', self.preview)
        self.destination = self.label(search_actions)
        self.destination.pack(side='right')
        self.search_panel = search_panel

        footer = tk.Frame(self.root, bg=CARD, padx=15, pady=12)
        footer.pack(side='bottom', before=body, fill='x', padx=16)
        current = tk.Frame(footer, bg=CARD)
        current.pack(fill='x')
        self.label(current, variable=self.now, size=11, color=INK, bold=True).pack(side='left', fill='x', expand=True)
        self.label(current, variable=self.context).pack(side='right', padx=(12, 0))
        progress_row = tk.Frame(footer, bg=CARD)
        progress_row.pack(fill='x', pady=(6, 7))
        self.seek = ttk.Scale(progress_row, from_=0, to=1, variable=self.progress, style='Music.Horizontal.TScale')
        self.seek.pack(side='left', fill='x', expand=True)
        self.seek.bind('<ButtonPress-1>', self.seek_press)
        self.seek.bind('<ButtonRelease-1>', self.seek_release)
        self.seek.bind('<KeyRelease>', self.seek_release)
        self.label(progress_row, variable=self.time).pack(side='right', padx=(12, 0))
        controls = tk.Frame(footer, bg=CARD)
        controls.pack(fill='x')
        self.button(controls, '上一首', lambda: self.send('step', -1))
        self.toggle_button = self.button(controls, '播放', self.toggle, primary=True)
        self.button(controls, '下一首', lambda: self.send('step', 1))
        ttk.Checkbutton(controls, text='列表循环', style='Music.TCheckbutton', variable=self.repeat,
                        command=lambda: self.send('repeat', self.repeat.get())).pack(side='left', padx=9)
        volume = ttk.Scale(controls, from_=0, to=100, variable=self.volume,
                           style='Music.Horizontal.TScale', length=100)
        volume.pack(side='right')
        volume.bind('<ButtonRelease-1>', self.set_volume)
        volume.bind('<KeyRelease>', self.set_volume)
        self.label(controls, text='音量').pack(side='right', padx=8)
        self.label(self.root, variable=self.notice, bg=BG).pack(side='bottom', before=footer,
                                                              fill='x', padx=18, pady=(5, 8))

    def table(self, parent, title, pady):
        shell = tk.Frame(parent, bg=CARD, highlightbackground=EDGE, highlightthickness=1)
        shell.pack(fill='both', expand=True, pady=pady)
        table = ttk.Treeview(shell, columns=('title', 'author', 'time'), show='headings',
                             height=7, selectmode='extended', style='Music.Treeview')
        for column, label, width in [('title', title, 330), ('author', 'UP 主', 108), ('time', '时长', 62)]:
            table.heading(column, text=label, anchor='w')
            table.column(column, width=width, minwidth=45, stretch=column == 'title')
        scroll = ttk.Scrollbar(shell, orient='vertical', command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        table.pack(fill='both', expand=True)
        return table

    def fill(self, table, songs):
        table.delete(*table.get_children())
        for index, song in enumerate(songs):
            table.insert('', 'end', iid=str(index), values=(song.title, song.author, clock(song.duration) if song.duration else ''))

    def selected(self, table):
        return sorted(map(int, table.selection()))

    def refresh_library(self, playlist_id=None, focus=None):
        self.playlist = self.library.get(playlist_id or self.playlist.id) or self.library.playlists[0]
        self.sidebar.delete(0, tk.END)
        for playlist in self.library.playlists:
            self.sidebar.insert(tk.END, playlist.name)
        index = self.library.playlists.index(self.playlist)
        self.sidebar.selection_set(index)
        self.sidebar.see(index)
        self.refresh_tracks(focus)

    def refresh_tracks(self, focus=None):
        self.playlist = self.library.get(self.playlist.id)
        self.heading.set(self.playlist.name)
        self.count.set(f'{len(self.playlist.songs)} 首')
        self.destination.configure(text=f'添加到「{self.playlist.name}」')
        self.fill(self.tracks, self.playlist.songs)
        if focus is not None and self.tracks.exists(str(focus)):
            self.tracks.selection_set(str(focus))
            self.tracks.see(str(focus))

    def select_playlist(self, _):
        selected = self.sidebar.curselection()
        if selected:
            self.playlist = self.library.playlists[selected[0]]
            self.refresh_tracks()

    def edit_playlist(self, operation):
        try:
            if operation == 'delete':
                if messagebox.askyesno('删除歌单', f'删除「{self.playlist.name}」及其中的歌曲记录？', parent=self.root):
                    self.library.delete(self.playlist)
                    self.refresh_library()
                return
            name = simpledialog.askstring('新建歌单' if operation == 'create' else '重命名',
                                          '歌单名称', initialvalue='' if operation == 'create' else self.playlist.name,
                                          parent=self.root)
            if name is not None:
                if operation == 'create':
                    self.refresh_library(self.library.create(name).id)
                else:
                    self.library.rename(self.playlist, name)
                    self.refresh_library()
        except (OSError, ValueError) as error:
            self.notice.set(str(error))

    def remove(self):
        indices = self.selected(self.tracks)
        if indices:
            try:
                self.library.remove(self.playlist, {self.playlist.songs[index].key for index in indices})
                self.refresh_tracks(indices[0])
            except OSError as error:
                self.notice.set(str(error))

    def move(self, shift):
        indices = self.selected(self.tracks)
        if len(indices) == 1:
            try:
                target = self.library.move(self.playlist, indices[0], shift)
                self.refresh_tracks(target)
            except OSError as error:
                self.notice.set(str(error))
        else:
            self.notice.set('请选择一首歌调整顺序')

    def open_search(self):
        self.tabs.select(self.search_panel)
        self.entry.focus_set()

    def search(self, _=None):
        text = self.query.get().strip()
        if self.searching or not text:
            return
        if self.send('search', text):
            self.searching = True
            self.search_button.state(['disabled'])
            self.results = []
            self.fill(self.search_rows, self.results)
            self.notice.set('正在查找 B 站音源…')

    def add_results(self, _=None):
        indices = self.selected(self.search_rows)
        if not indices:
            self.notice.set('请选择要加入歌单的歌曲')
            return
        try:
            count = self.library.add(self.playlist, (self.results[index] for index in indices))
            self.refresh_tracks()
            self.notice.set(f'已添加 {count} 首到「{self.playlist.name}」' if count else '所选歌曲已在歌单中')
        except OSError as error:
            self.notice.set(str(error))

    def preview(self):
        indices = self.selected(self.search_rows)
        if indices:
            self.send('play', '试听', (self.results[indices[0]],), 0)
        else:
            self.notice.set('请选择要试听的歌曲')

    def play_row(self, event=None):
        if event:
            index = self.tracks.identify_row(event.y)
            if index:
                self.play_song(int(index))
            return
        indices = self.selected(self.tracks)
        if indices:
            self.play_song(indices[0])

    def play_song(self, index):
        if self.playlist.songs:
            self.notice.set('正在准备 B 站音源…')
            self.send('play', self.playlist.name, self.playlist.songs, index)
        else:
            self.open_search()
            self.notice.set('先搜索歌曲，再添加到这个歌单')

    def toggle(self):
        if self.playback.song:
            self.send('toggle')
        else:
            self.play_row() if self.tracks.selection() else self.play_song(0)

    def seek_press(self, _):
        self.seeking = True

    def seek_release(self, _):
        self.seeking = False
        if self.playback.duration > 0:
            self.send('seek', self.progress.get())

    def set_volume(self, _):
        self.send('volume', self.volume.get() / 100)

    def draw_playback(self, state):
        self.playback = state
        self.now.set(state.song.title[:60] if state.song else '当前没有播放')
        status = {'paused': '已暂停', 'ended': '已播完', 'error': '音源中断'}.get(state.state, 'B 站')
        self.context.set(f'{state.playlist} · {status}' if state.song else '')
        self.toggle_button.configure(text='暂停' if state.state == 'playing' else '播放')
        if not self.seeking:
            self.seek.configure(to=max(1, state.duration))
            self.progress.set(state.position)
        self.time.set(f'{clock(state.position)} / {clock(state.duration)}')

    def run(self):
        async def start():
            self.loop = asyncio.get_running_loop()
            self.player = Player(lambda kind, value: self.messages.put((kind, value)))
            await self.player.run()

        try:
            asyncio.run(start())
        except Exception:
            logging.exception('Playback service stopped')
            self.messages.put(('failed', f'播放器已停止，详见 {LOG_DIR / "playlist.log"}'))

    def send(self, name, *args):
        if self.closing and name != 'quit':
            return False
        if self.loop and self.loop.is_running() and self.player:
            asyncio.run_coroutine_threadsafe(self.player.action(name, args), self.loop)
            return True
        return False

    def refresh(self):
        while True:
            try:
                kind, value = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == 'playback':
                self.draw_playback(value)
            elif kind == 'results':
                self.results, index = value
                self.fill(self.search_rows, self.results)
                if self.results:
                    self.search_rows.selection_set(str(index))
                    self.search_rows.see(str(index))
                self.notice.set(f'找到 {len(self.results)} 条结果' if self.results else '没有找到歌曲，可试试其他歌名或粘贴 B 站链接')
            elif kind in {'search-error', 'notice', 'failed'}:
                self.notice.set(value)
            if kind in {'results', 'search-error', 'failed'}:
                self.searching = False
                self.search_button.state(['!disabled'])
        if self.closing and not self.worker.is_alive():
            self.root.destroy()
            return
        if self.closing:
            self.send('quit')
        self.root.after(90, self.refresh)

    def close(self):
        self.closing = True
        self.notice.set('正在关闭播放器…')
        self.send('quit')


async def diagnose():
    biu = Biu()
    try:
        if await biu.call('ping') != 1:
            raise RuntimeError('Biu 没有响应')
        return 'Biu 播放组件可用\n'
    finally:
        await biu.close()


def main():
    parser = argparse.ArgumentParser(description=NAME)
    parser.add_argument('--diagnose', type=Path, metavar='报告文件', help='检查自带的播放组件')
    args = parser.parse_args()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOG_DIR / 'playlist.log', encoding='utf-8', level=logging.WARNING,
                        format='%(asctime)s %(levelname)s %(message)s')
    if args.diagnose:
        try:
            result = asyncio.run(diagnose())
        except Exception as error:
            args.diagnose.write_text(f'诊断失败：{error}\n', encoding='utf-8')
            raise SystemExit(1) from None
        args.diagnose.write_text(result, encoding='utf-8')
        return

    root = tk.Tk()
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateMutexW(None, False, 'Local\\CloudMusicBiuPlaylist')
    duplicate = ctypes.get_last_error() == 183
    install_handle = None
    try:
        if duplicate:
            root.withdraw()
            messagebox.showinfo(NAME, '播放器已经启动。', parent=root)
            return
        if PACKAGED:
            install_handle = kernel.CreateMutexW(None, False, 'Local\\CloudMusicBiuPackaged')
        try:
            library = Library(DATA_DIR / 'playlists.json')
        except (OSError, ValueError) as error:
            root.withdraw()
            messagebox.showerror(NAME, str(error), parent=root)
            return
        App(root, library)
        root.mainloop()
    finally:
        if install_handle:
            kernel.CloseHandle(install_handle)
        if handle:
            kernel.CloseHandle(handle)


if __name__ == '__main__':
    main()
