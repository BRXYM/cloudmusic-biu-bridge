import argparse
import asyncio
import ctypes
from ctypes import wintypes
import logging
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox

from controller import Controller
from fingerprint import Fingerprinter, run_process
from sources import Biu, CloudMusic, LOG_DIR, PACKAGED, RUNTIME


BG = '#f4f2f7'
CARD = '#ffffff'
INK = '#1e1829'
MUTED = '#665e72'
ACCENT = '#653cc4'
LINE = '#e7e1ef'
FONT = 'Microsoft YaHei UI'


class App:
    def __init__(self, root, source_id):
        self.root = root
        root.title('网易云 × Biu')
        root.geometry('750x540')
        root.minsize(630, 460)
        root.configure(bg=BG)
        icon = RUNTIME / 'app.ico'
        if icon.is_file():
            root.iconbitmap(str(icon))
        self.messages = queue.SimpleQueue()
        self.controller = None
        self.loop = None
        self.owned = False
        self.closing = False
        self.rows = []
        self.enabled = tk.BooleanVar(value=True)
        self.track = tk.StringVar(value='等待网易云播放')
        self.artist = tk.StringVar()
        self.status = tk.StringVar(value='正在连接 Windows 媒体会话…')

        style = ttk.Style()
        style.theme_use('clam')
        style.configure('Bridge.TButton', font=(FONT, 10), padding=(11, 7), foreground=INK,
                        background=CARD, bordercolor=LINE, relief='flat')
        style.map('Bridge.TButton', background=[('active', '#eee8fa')], foreground=[('disabled', '#a39aa9')])
        style.configure('Primary.TButton', font=(FONT, 10, 'bold'), padding=(13, 7),
                        foreground='white', background=ACCENT, bordercolor=ACCENT, relief='flat')
        style.map('Primary.TButton', background=[('disabled', '#dfd8eb'), ('active', '#532cae')],
                  foreground=[('disabled', '#776988')])
        style.configure('Bridge.TCheckbutton', font=(FONT, 10), background=BG, foreground=INK, padding=4)
        style.map('Bridge.TCheckbutton', background=[('active', BG)])
        style.configure('Bridge.Treeview', font=(FONT, 10), rowheight=34, background=CARD,
                        foreground=INK, fieldbackground=CARD, borderwidth=0)
        style.map('Bridge.Treeview', background=[('selected', '#ede5fc')], foreground=[('selected', INK)])
        style.configure('Bridge.Treeview.Heading', font=(FONT, 9, 'bold'), background='#eeeaf4',
                        foreground=MUTED, relief='flat', padding=(5, 7))

        content = tk.Frame(root, bg=BG)
        content.pack(fill='both', expand=True, padx=24, pady=19)
        header = tk.Frame(content, bg=BG)
        header.pack(fill='x', pady=(0, 13))
        tk.Label(header, text='网易云 × Biu', font=(FONT, 21, 'bold'), fg=INK, bg=BG).pack(side='left')
        ttk.Checkbutton(header, text='启用桥接', style='Bridge.TCheckbutton', variable=self.enabled,
                        command=lambda: self.send('enable', self.enabled.get())).pack(side='right')

        now = tk.Frame(content, bg=CARD, highlightthickness=1, highlightbackground=LINE, padx=17, pady=11)
        now.pack(fill='x', pady=(0, 13))
        tk.Label(now, text='网易云当前曲目', font=(FONT, 9, 'bold'), fg=ACCENT, bg=CARD).pack(anchor='w')
        tk.Label(now, textvariable=self.track, font=(FONT, 17, 'bold'), fg=INK, bg=CARD).pack(anchor='w')
        tk.Label(now, textvariable=self.artist, font=(FONT, 10), fg=MUTED, bg=CARD).pack(anchor='w')

        title = tk.Frame(content, bg=BG)
        title.pack(fill='x', pady=(0, 6))
        tk.Label(title, text='B 站候选', font=(FONT, 12, 'bold'), fg=INK, bg=BG).pack(side='left')
        self.button(title, '重试', 'retry').pack(side='right')

        table = tk.Frame(content, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        table.pack(fill='both', expand=True)
        self.list = ttk.Treeview(table, columns=('title', 'author', 'time'), show='headings',
                                 height=5, selectmode='browse', style='Bridge.Treeview')
        for name, label, size in [('title', '视频标题', 360), ('author', 'UP 主', 125), ('time', '时长', 65)]:
            self.list.heading(name, text=label, anchor='w')
            self.list.column(name, width=size, minwidth=55, stretch=name == 'title')
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.list.yview)
        self.list.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.list.pack(side='left', fill='both', expand=True)
        self.list.bind('<<TreeviewSelect>>', lambda _: self.refresh_buttons())

        controls = tk.Frame(content, bg=BG)
        controls.pack(fill='x', pady=(9, 8))
        self.select_button = ttk.Button(controls, text='播放所选', style='Primary.TButton', command=self.select)
        self.select_button.pack(side='left', padx=(0, 6))
        self.button(controls, '打开 Biu', 'show').pack(side='left')
        self.owned_buttons = []
        for text, action in [('交回网易云', 'return'), ('下一首', 'next'), ('暂停 / 继续', 'toggle')]:
            button = self.button(controls, text, action)
            button.pack(side='right', padx=(6, 0))
            self.owned_buttons.append(button)
        tk.Label(content, textvariable=self.status, font=(FONT, 9), fg=MUTED, bg=BG,
                 anchor='w', justify='left', wraplength=580).pack(fill='x')
        self.refresh_buttons()
        self.runner = threading.Thread(target=self.run, args=(source_id,), daemon=True)
        self.runner.start()
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(70, self.update)

    def button(self, parent, text, action):
        return ttk.Button(parent, text=text, style='Bridge.TButton', command=lambda: self.send(action))

    def refresh_buttons(self):
        self.select_button.state(['!disabled'] if self.list.selection() and not self.owned else ['disabled'])
        for button in self.owned_buttons:
            button.state(['!disabled'] if self.owned else ['disabled'])

    def run(self, source_id):
        async def start():
            self.loop = asyncio.get_running_loop()
            self.controller = Controller(lambda kind, data: self.messages.put((kind, data)), source_id)
            await self.controller.run()

        try:
            asyncio.run(start())
        except Exception:
            logging.exception('Controller failed')
            self.messages.put(('status', f'桥接程序已停止。诊断信息在 {LOG_DIR / "bridge.log"}。'))

    def send(self, name, value=None):
        if self.closing and name != 'quit':
            return
        if self.loop and self.loop.is_running() and self.controller:
            future = asyncio.run_coroutine_threadsafe(self.controller.action(name, value), self.loop)
            def report_error(done):
                if not done.cancelled() and done.exception():
                    logging.error('Action %s failed: %s', name, type(done.exception()).__name__)
                    self.messages.put(('status', f'操作未完成，诊断信息在 {LOG_DIR / "bridge.log"}。'))
            future.add_done_callback(report_error)

    def select(self):
        selection = self.list.selection()
        if selection:
            self.send('select', self.rows[int(selection[0])])

    def update(self):
        while True:
            try:
                kind, data = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == 'track':
                self.track.set(data.title if data else '等待网易云播放')
                self.artist.set(data.artist if data else '')
            elif kind == 'status' and not self.closing:
                self.status.set(data)
            elif kind == 'owned':
                self.owned = data
            elif kind == 'candidates':
                self.rows = data
                self.list.delete(*self.list.get_children())
                for index, row in enumerate(data):
                    seconds = row.duration
                    self.list.insert('', 'end', iid=str(index), values=(row.title, row.author,
                                     f'{seconds // 60}:{seconds % 60:02}' if seconds else ''))
            self.refresh_buttons()
        if self.closing:
            if not self.runner.is_alive():
                self.root.destroy()
                return
            self.send('quit')
        self.root.after(70, self.update)

    def close(self):
        self.closing = True
        self.status.set('正在交回播放并关闭…')
        self.send('quit')


async def list_sessions():
    cloud = CloudMusic()
    for session in await cloud.sessions():
        print(session.source_app_user_model_id)


async def diagnose(source_id):
    import httpx

    track = await CloudMusic(source_id).current()
    biu = Biu()
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            tool = Fingerprinter(client).fpcalc
            if not tool or (await run_process([tool, '-version'], 5))[0] != 0:
                raise RuntimeError('Chromaprint 无法启动')
        if not (RUNTIME / 'capture.exe').is_file():
            raise RuntimeError('网易云音频采样组件缺失')
        if await biu.call('ping') != 1:
            raise RuntimeError('Biu 没有响应')
        session_status = '已读取网易云的媒体会话' if track else 'Windows 媒体接口可用，当前无网易云会话'
        return f'{session_status}\nChromaprint 可用\nBiu 可用\n'
    finally:
        await biu.close()


def main():
    parser = argparse.ArgumentParser(description='网易云 × Biu')
    parser.add_argument('--list-sessions', action='store_true')
    parser.add_argument('--source-id', help='指定网易云的 Windows 媒体会话 ID')
    parser.add_argument('--diagnose', type=Path, metavar='报告文件', help='检查运行组件并输出文本报告')
    args = parser.parse_args()
    if args.list_sessions:
        asyncio.run(list_sessions())
        return
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOG_DIR / 'bridge.log', encoding='utf-8', level=logging.WARNING,
                        format='%(asctime)s %(levelname)s %(message)s')
    if args.diagnose:
        try:
            result = asyncio.run(diagnose(args.source_id))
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
    handle = kernel.CreateMutexW(None, False, 'Local\\CloudMusicBiuBridge')
    duplicate = ctypes.get_last_error() == 183
    install_handle = None
    try:
        if duplicate:
            root.withdraw()
            messagebox.showinfo('网易云 × Biu', '桥接程序已经启动。', parent=root)
            return
        if PACKAGED:
            install_handle = kernel.CreateMutexW(None, False, 'Local\\CloudMusicBiuPackaged')
        App(root, args.source_id)
        root.mainloop()
    finally:
        if install_handle:
            kernel.CloseHandle(install_handle)
        if handle:
            kernel.CloseHandle(handle)


if __name__ == '__main__':
    main()
