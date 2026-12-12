# 自选歌单

Windows 桌面歌单播放器。创建自己的歌单，从 B 站搜索歌曲，或把视频链接和 BV 号直接加进歌单。播放器使用 Biu 播放 B 站可公开访问的音频。

## 安装和使用

1. 从 [GitHub Releases](https://github.com/BRXYM/cloudmusic-biu-bridge/releases/latest) 下载 `BiuPlaylist-Setup-x64.exe`。安装后从开始菜单打开「自选歌单」。
2. 在左侧点击「新建」，输入歌单名称。歌单可以重命名、调整歌曲顺序或移除曲目。
3. 切到「搜索 B 站」，输入歌名或歌手，也可以粘贴 B 站视频链接、短链或 BV 号。分集视频链接会列出各分集供选择。
4. 选择一条或多条结果，点击「添加所选」。回到歌单，点击「播放全部」或双击一首歌曲。

播放结束后会接着播当前队列的下一首。播放器支持暂停、上一首、下一首、进度拖动、音量和列表循环。播放队列沿用开始播放时的歌单顺序，下次从歌单开始播放时会使用最新顺序。

软件使用电脑的网络连接访问 B 站公开音源。音源删除、限制访问或站点接口变化时，可在歌单里更换一个 B 站版本。歌单保存在 `%LOCALAPPDATA%\CloudMusicBiu\playlists.json`，可以复制该文件进行备份或迁移。运行日志在同一目录的 `logs` 子目录下。

## 从源码构建

准备 Windows x64、Python 3.12–3.14、Git、Node.js 和 pnpm，在项目目录运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\package-windows.ps1
```

`setup.ps1` 构建固定提交的 Biu 副本，完成后可通过 `start.cmd` 启动源码版。`package-windows.ps1` 使用 PyInstaller 和 NSIS 生成 `dist/BiuPlaylist-Setup-x64.exe`。免安装版在 `dist/CloudMusicBiu`，移动时请保留整个文件夹。Biu 上游指定 Node.js 22.17.1。本机使用 Node.js 24 构建并验证。

B 站搜索、音源解析和播放由 [Biu](https://github.com/wood3n/biu) 提供。Biu 上游采用 [PolyForm Noncommercial 1.0.0](https://github.com/wood3n/biu/blob/7d499206f6b19876c2f2fd2a84580b1cee683101/LICENSE)。Required Notice: Copyright (c) 2022–2025 wood3n
