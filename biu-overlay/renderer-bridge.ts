import { getDashUrl } from "./common/utils/audio";
import { stripHtml } from "./common/utils/str";
import { getWebInterfaceView } from "./service/web-interface-view";
import { getWebInterfaceWbiSearchType, type SearchVideoItem } from "./service/web-interface-search-type";
import { audio, type PlayData, usePlayList } from "./store/play-list";

type CommandHandler = (command: string, args: Record<string, unknown>) => Promise<unknown>;
type BridgeWindow = Window & { cloudMusicBridge?: { listen: (handler: CommandHandler) => () => void } };

const resolved = new Map<string, PlayData>();
let ownedId: string | undefined;

function stop() {
  if (!ownedId) return;
  if (usePlayList.getState().playId === ownedId) {
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
  }
  usePlayList.setState(state => ({
    list: state.list.filter(item => item.id !== ownedId),
    playId: state.playId === ownedId ? undefined : state.playId,
  }));
  ownedId = undefined;
}

function status() {
  if (!ownedId || usePlayList.getState().playId !== ownedId) return "idle";
  if (audio.error) return "error";
  if (audio.ended) return "ended";
  return audio.paused ? "paused" : "playing";
}

function start(item: PlayData, offset: number) {
  if (resolved.get(item.id) !== item) throw new Error("B 站音源已过期");
  if (usePlayList.getState().isPlaying && status() === "idle") throw new Error("Biu 正在播放其他音频");
  stop();
  ownedId = item.id;
  return new Promise<void>((resolve, reject) => {
    const onMetadata = () => {
      audio.loop = false;
      if (offset > 0 && Number.isFinite(audio.duration)) {
        audio.currentTime = Math.min(offset, Math.max(0, audio.duration - 0.5));
      }
    };
    const cleanup = () => {
      clearTimeout(timeout);
      audio.removeEventListener("loadedmetadata", onMetadata);
      audio.removeEventListener("playing", onPlaying);
      audio.removeEventListener("error", onError);
    };
    const onPlaying = () => {
      cleanup();
      resolve();
    };
    const onError = () => {
      cleanup();
      stop();
      reject(new Error("Biu 播放音源失败"));
    };
    const timeout = setTimeout(onError, 9000);
    audio.addEventListener("loadedmetadata", onMetadata, { once: true });
    audio.addEventListener("playing", onPlaying, { once: true });
    audio.addEventListener("error", onError, { once: true });
    usePlayList.setState(state => ({ list: [...state.list, item], playId: item.id }));
  });
}

export function connectCloudMusicBridge() {
  return (window as BridgeWindow).cloudMusicBridge?.listen(async (command, args) => {
    switch (command) {
      case "ping": return 1;
      case "status": return { state: status(), position: audio.currentTime || 0,
        duration: Number.isFinite(audio.duration) ? audio.duration : 0 };
      case "stop": return stop();
      case "seek": {
        const position = Number(args.position);
        if (ownedId && Number.isFinite(position) && Number.isFinite(audio.duration)) {
          usePlayList.getState().seek(Math.max(0, Math.min(position, audio.duration)));
        }
        return;
      }
      case "volume": {
        const volume = Number(args.volume);
        if (Number.isFinite(volume)) usePlayList.getState().setVolume(Math.max(0, Math.min(volume, 1)));
        return;
      }
      case "toggle":
        if (ownedId && usePlayList.getState().playId === ownedId && !audio.ended) {
          usePlayList.getState().togglePlay();
        }
        return;
      case "search": {
        const keyword = String(args.keyword).slice(0, 150);
        const response = await getWebInterfaceWbiSearchType<SearchVideoItem>({
          keyword, search_type: "video", order: "totalrank", page: 1,
        });
        if (response.code !== 0) throw new Error(`B 站搜索返回 ${response.code ?? "未知状态"}：${response.message ?? "无数据"}`);
        return (response.data?.result ?? []).filter(item => /^BV[a-zA-Z0-9]{10}$/.test(item.bvid))
          .map(item => ({ bvid: item.bvid, title: stripHtml(item.title), author: item.author, duration: item.duration }));
      }
      case "inspect":
      case "resolve": {
        const bvid = String(args.bvid);
        if (!/^BV[a-zA-Z0-9]{10}$/.test(bvid)) throw new Error("B 站视频编号无效");
        const response = await getWebInterfaceView({ bvid });
        if (response.code !== 0 || !response.data?.pages?.length) throw new Error("B 站视频不可用");
        const video = response.data;
        const tracks = video.pages.map(page => ({
          bvid, page: page.page, author: video.owner?.name ?? "", duration: page.duration,
          title: stripHtml(video.pages.length > 1 ? `${video.title} · ${page.part}` : video.title),
        }));
        if (command === "inspect") return tracks;
        const page = video.pages.find(item => item.page === Number(args.page ?? 1));
        if (!page) throw new Error("B 站分集已失效");
        const track = tracks.find(item => item.page === page.page)!;
        const cid = String(page.cid);
        const stream = await getDashUrl(bvid, cid, "medium");
        if (!stream.audioUrl) throw new Error("B 站未返回可播放音频");
        const id = `cloudmusic-bridge:${bvid}:${cid}`;
        const item: PlayData = {
          id, type: "mv", bvid, cid, aid: String(video.aid), title: track.title,
          cover: video.pic, pageCover: video.pic, ownerName: video.owner?.name, ownerMid: video.owner?.mid,
          duration: page.duration, audioUrl: stream.audioUrl, videoUrl: stream.videoUrl,
        };
        if (resolved.size >= 40) resolved.clear();
        resolved.set(id, item);
        return { id, ...track, audioUrl: item.audioUrl };
      }
      case "play": {
        const item = resolved.get(String(args.id));
        if (!item) throw new Error("请重新获取 B 站音源");
        const offset = Number(args.offset);
        await start(item, Number.isFinite(offset) ? Math.max(0, offset) : 0);
        return status();
      }
      default: throw new Error("未知操作");
    }
  });
}
