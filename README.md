# 自选歌单

自选歌单是一款独立的 Windows 播放器，也可以**跟随网易云当前正在播放的歌曲**。开启跟随后，程序识别需要会员的曲目，搜索 B 站公开音源，并用试听片段核对音频指纹。匹配成功后自动暂停网易云、用 Biu 播放，结束后回到网易云队列继续下一首。

平时可以直接搜索 B 站、创建自己的歌单并连续播放。其他应用也可以通过本机 HTTP 接口搜索和获取音源。桌面界面使用 Qt 6（PySide6）。

## 安装和使用

1. 从 [GitHub Releases](https://github.com/BRXYM/cloudmusic-biu-bridge/releases/latest) 下载 `BiuPlaylist-Setup-x64.exe`。安装后从开始菜单打开「自选歌单」。
2. 在左侧点击「新建」，输入歌单名称。歌单可以重命名、调整歌曲顺序或移除曲目。
3. 切到「搜索 B 站」，输入歌名或歌手，也可以粘贴 B 站视频链接、短链或 BV 号。分集视频链接会列出各分集供选择。
4. 选择一条或多条结果，点击「添加所选」。回到歌单，点击「播放全部」或双击一首歌曲。

播放结束后会接着播当前队列的下一首。播放器支持暂停、上一首、下一首、进度拖动、音量和列表循环。播放队列沿用开始播放时的歌单顺序，下次从歌单开始播放时会使用最新顺序。

软件使用电脑的网络连接访问 B 站公开音源。音源删除、限制访问或站点接口变化时，可在歌单里更换一个 B 站版本。歌单保存在 `%LOCALAPPDATA%\CloudMusicBiu\playlists.json`，可以复制该文件进行备份或迁移。运行日志在同一目录的 `logs` 子目录下。

## 自动跟随网易云

1. 在网易云音乐的「设置 → 系统」开启 SMTC。
2. 在自选歌单左侧打开「跟随网易云」，点击「开启自动跟随」。在网易云里照常使用喜欢列表、推荐或播放队列。
3. 指纹通过时会自动接管。试听片段不可用或无法确认时，可以手选候选。点击「交回网易云」可结束本次接管，点击「停止跟随」可回到自选歌单模式。

会员状态根据访客的标准音质权限判断。指纹可来自公开试听，或来自 Windows 对网易云播放进程的短暂采样。按进程采样需要支持 Process Loopback 的 Windows 版本，例如 Windows 11。

## 本机音频接口

在「本机音频接口」页点击「启用接口」，然后复制服务地址和访问令牌。默认地址为 `http://127.0.0.1:17864`。也可以使用 `CloudMusicBiu.exe --api` 启动播放器时开启接口，并用 `--api-port` 指定端口。服务只监听本机，退出播放器即关闭。

| 路径 | 用法 |
| --- | --- |
| `GET /v1/search?q=...` | 传入歌名、歌手、BV 号或 B 站链接，获取候选音源。 |
| `POST /v1/resolve` | 提交 JSON，例如 `{"bvid":"BV1BZbSzZEGT","page":1}`，获取曲目信息、临时播放 `url` 和过期时间 `expires_at`（Unix 秒）。 |
| `GET /v1/audio/…` | 从返回的临时 URL 读取音频，支持单段 HTTP `Range`，可用于进度拖动。过期后重新调用 `resolve`。 |

搜索和解析请求使用 `Authorization: Bearer <令牌>`。临时播放链接自身即可访问对应音频。其他应用需要调用这些接口，并把返回的链接交给自己的播放器。PowerShell 示例：

```powershell
$base = 'http://127.0.0.1:17864'
$token = (Get-Content "$env:LOCALAPPDATA\CloudMusicBiu\local-api.token" -Raw).Trim()
$headers = @{ Authorization = "Bearer $token" }
$query = [uri]::EscapeDataString('晴天 周杰伦')
$tracks = (Invoke-RestMethod "$base/v1/search?q=$query" -Headers $headers).tracks
$tracks | Select-Object bvid, page, title, author
# 从候选中选定版本后，传入该版本的 BV 号和分集。
$body = @{ bvid = 'BV1BZbSzZEGT'; page = 1 } | ConvertTo-Json
$audio = Invoke-RestMethod "$base/v1/resolve" -Method Post -Headers $headers -ContentType 'application/json' -Body $body
$audio.url
```

QQ 音乐、酷狗音乐的歌单导入是后续计划。导入时可读取歌名和歌手，再通过同一套搜索和解析流程匹配 B 站版本。

## 从源码构建

准备 Windows x64、Python 3.12–3.14、Git、Node.js 和 pnpm，在项目目录运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\package-windows.ps1
```

`setup.ps1` 构建固定提交的 Biu 副本，准备 Chromaprint 和进程采样组件。完成后可通过 `start.cmd` 启动源码版。`package-windows.ps1` 使用 PyInstaller 和 NSIS 生成 `dist/<版本>/BiuPlaylist-Setup-x64.exe`。免安装版在 `dist/<版本>/CloudMusicBiu`，移动时请保留整个文件夹。Biu 上游指定 Node.js 22.17.1。本机使用 Node.js 24 构建并验证。

B 站搜索、音源解析和播放由 [Biu](https://github.com/wood3n/biu) 提供。Biu 上游采用 [PolyForm Noncommercial 1.0.0](https://github.com/wood3n/biu/blob/7d499206f6b19876c2f2fd2a84580b1cee683101/LICENSE)。Required Notice: Copyright (c) 2022–2025 wood3n

桌面界面使用 [PySide6](https://doc.qt.io/qtforpython-6/)。音频指纹使用 [Chromaprint](https://acoustid.org/chromaprint)，进程采样使用 [Windows Application Loopback](https://learn.microsoft.com/en-us/windows/win32/api/audioclientactivationparams/ne-audioclientactivationparams-process_loopback_mode)。
