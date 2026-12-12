# 网易云 × Biu

Windows 桌面桥接程序。继续在网易云音乐里使用「我喜欢的音乐」、推荐、漫游或普通歌单。当前曲目满足会员条件且音频指纹匹配时，桥接程序暂停网易云，由 Biu 播放 B 站音源。播完后，桥接程序让网易云原队列继续。

## 启动

从 [GitHub Releases](https://github.com/BRXYM/cloudmusic-biu-bridge/releases/latest) 下载 `CloudMusicBiu-Setup-x64.exe`。安装后可从开始菜单打开「网易云 × Biu」。软件自带所需运行组件，使用已有的网易云 Windows 客户端。

1. 在网易云音乐打开「设置 → 系统 → 开启 SMTC」。
2. 打开「网易云 × Biu」。在网易云里照常播放，桥接程序会显示当前曲目和匹配状态。
3. 有 B 站候选但无法确认音频时，可选中一行并点击「播放所选」。在 Biu 播放期间，可以暂停、跳到网易云下一首或把播放交回网易云。

安装版和免安装版的日志在 `%LOCALAPPDATA%\CloudMusicBiu\logs`。运行中的旧窗口关闭后，可以启动打包版。

## 从源码构建

准备 Windows x64、Python 3.12–3.14、Git、Node.js 及 pnpm，在项目目录运行以下命令。Biu 上游指定 Node.js 22.17.1，本机已用 Node.js 24 构建和启动。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\package-windows.ps1
```

`setup.ps1` 构建固定提交的 Biu 副本，校验并解压 Chromaprint，使用 Windows 自带的 .NET Framework 编译器编译采样工具。源码版通过 `start.cmd` 启动。运行依赖和日志位于 `.runtime`，Python 依赖位于 `.venv`。`package-windows.ps1` 使用 PyInstaller 和 NSIS 生成 Windows 桌面程序及安装包。现有网易云客户端与 Biu 副本分别使用自己的设置。Biu 桥接副本随程序启动和退出。

构建完成后，安装程序位于 `dist/CloudMusicBiu-Setup-x64.exe`。也可以从 `dist/CloudMusicBiu` 直接运行免安装版，移动时请保留整个文件夹。

## 工作方式

- Windows SMTC 提供当前歌曲、歌手和播放状态。网易云的喜欢列表、推荐和播放顺序仍由网易云客户端管理。
- 程序使用歌名、歌手以及可用的专辑或时长定位网易云曲目。会员判断基于标准音质的访客权益。若曲目收费类型或曲目版本不明确，自动接管会跳过。查询不会读取网易云登录凭据。单曲付费和地区下架不会触发自动接管。
- Biu 按 B 站综合排序搜索。访客搜索为空时，程序会尝试 B 站的另一搜索入口，再结合歌名、歌手和时长挑选候选。音频指纹可容许片段从不同时间开始。多分 P 的视频暂时跳过。可用试听链接优先用于比对，否则从网易云进程正在播放的声音取约 14 秒。采样排除系统其他进程和麦克风，短片段在计算指纹后清理。
- 网易云已暂停、音源无法访问、短片段不足或比对未达阈值时，界面保留可用候选供手动选择。监控期间手动切换或恢复网易云播放时，Biu 会停止这次接管。Biu 启动播放失败时，程序尝试恢复刚才由它暂停的网易云曲目。

Windows 应用进程采样需要支持 Process Loopback 的系统版本，例如 Windows 11。纯 SMTC 控制仍可用于能提供系统媒体会话的 Windows 10。两个站点的公共接口可能会变化，B 站搜索或音源接口失败时界面会显示结果。

```powershell
.\.venv\Scripts\python.exe main.py --list-sessions
```

旧版本或商店版客户端如使用不同的应用 ID，可用上述命令查看系统报告的媒体会话，再通过 `main.py --source-id <ID>` 指定。

## 依赖来源

- B 站搜索、音源解析和播放使用 [Biu](https://github.com/wood3n/biu) 的原有实现。Biu 上游采用 [PolyForm Noncommercial 1.0.0](https://github.com/wood3n/biu/blob/7d499206f6b19876c2f2fd2a84580b1cee683101/LICENSE)。Required Notice: Copyright (c) 2022–2025 wood3n
- 音频指纹使用 [Chromaprint](https://acoustid.org/chromaprint)。进程采样使用 [Windows Application Loopback](https://learn.microsoft.com/en-us/windows/win32/api/audioclientactivationparams/ne-audioclientactivationparams-process_loopback_mode)。
