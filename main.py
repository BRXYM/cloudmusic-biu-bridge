import argparse
import asyncio
import ctypes
from ctypes import wintypes
import logging
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from desktop import Desktop, NAME, make_application
from library import Library
from local_api import DEFAULT_PORT
from sources import Biu, DATA_DIR, LOG_DIR, PACKAGED


async def diagnose():
    biu = Biu()
    try:
        if await biu.call('ping') != 1:
            raise RuntimeError('Biu 没有响应')
        return 'Qt 桌面界面和 Biu 播放组件可用\n'
    finally:
        await biu.close()


def main():
    parser = argparse.ArgumentParser(description=NAME)
    parser.add_argument('--diagnose', type=Path, metavar='报告文件', help='检查桌面界面和播放组件')
    parser.add_argument('--api', action='store_true', help='启动时启用本机音频接口')
    parser.add_argument('--api-port', type=int, default=DEFAULT_PORT, help='本机音频接口的端口')
    parser.add_argument('--source-id', help='指定网易云的 Windows 媒体会话 ID')
    args = parser.parse_args()
    if not 1024 <= args.api_port <= 65535:
        parser.error('--api-port 必须在 1024 至 65535 之间')

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOG_DIR / 'playlist.log', encoding='utf-8', level=logging.WARNING,
                        format='%(asctime)s %(levelname)s %(message)s')
    app = make_application()
    if args.diagnose:
        try:
            result = asyncio.run(diagnose())
        except Exception as error:
            args.diagnose.write_text(f'诊断失败：{error}\n', encoding='utf-8')
            return 1
        args.diagnose.write_text(result, encoding='utf-8')
        return 0

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateMutexW(None, False, 'Local\\CloudMusicBiuPlaylist')
    duplicate = ctypes.get_last_error() == 183
    install_handle = None
    try:
        if duplicate:
            QMessageBox.information(None, NAME, '播放器已经启动。')
            return 0
        if PACKAGED:
            install_handle = kernel.CreateMutexW(None, False, 'Local\\CloudMusicBiuPackaged')
        try:
            library = Library(DATA_DIR / 'playlists.json')
        except (OSError, ValueError) as error:
            QMessageBox.critical(None, NAME, str(error))
            return 1
        window = Desktop(library, args.api_port, args.api, args.source_id)
        window.show()
        return app.exec()
    finally:
        if install_handle:
            kernel.CloseHandle(install_handle)
        if handle:
            kernel.CloseHandle(handle)


if __name__ == '__main__':
    raise SystemExit(main())
