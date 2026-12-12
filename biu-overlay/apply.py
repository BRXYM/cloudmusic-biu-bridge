from pathlib import Path


OVERLAY = Path(__file__).resolve().parent
BIU = OVERLAY.parent / '.runtime' / 'biu'


def edit(relative, before, after):
    target = BIU / relative
    contents = target.read_text(encoding='utf-8')
    if after in contents:
        return
    if contents.count(before) != 1:
        raise RuntimeError(f'Biu source differs from the supported revision: {relative}')
    target.write_text(contents.replace(before, after), encoding='utf-8', newline='\n')


def main():
    for source, target in [('main-bridge.ts', 'electron/cloudmusic-bridge.ts'),
                           ('renderer-bridge.ts', 'src/cloudmusic-bridge.ts')]:
        (BIU / target).write_bytes((OVERLAY / source).read_bytes())

    edit('electron/main.ts', 'import { applyProxySettings }',
         'import { installCloudMusicBridge } from "./cloudmusic-bridge";\nimport { applyProxySettings }')
    edit('electron/main.ts', 'if (isDev) {\n  //',
         'const bridgeDirectory = process.env.CLOUDMUSIC_BRIDGE_DIR;\n'
         'if (bridgeDirectory) {\n'
         '  app.setPath("userData", path.join(bridgeDirectory, "profile"));\n'
         '  app.commandLine.appendSwitch("autoplay-policy", "no-user-gesture-required");\n'
         '} else if (isDev) {\n  //')
    edit('electron/main.ts', '    show: true,', '    show: !bridgeDirectory,')
    edit('electron/main.ts', '      webSecurity: true,',
         '      backgroundThrottling: !bridgeDirectory,\n      webSecurity: true,')
    edit('electron/main.ts', '  mainWindow.loadFile(indexPath);',
         '  mainWindow.loadFile(indexPath);\n'
         '  if (bridgeDirectory) installCloudMusicBridge(mainWindow, bridgeDirectory);')
    edit('electron/main.ts', '    setupAutoUpdater({', '    if (bridgeDirectory) return;\n\n    setupAutoUpdater({')
    edit('electron/utils.ts', 'export const getUserDataPath = () => {',
         'export const getUserDataPath = () => {\n'
         '  if (process.env.CLOUDMUSIC_BRIDGE_DIR) return path.join(process.env.CLOUDMUSIC_BRIDGE_DIR, "profile");')
    edit('electron/preload.ts', 'contextBridge.exposeInMainWorld("electron", api);',
         '''contextBridge.exposeInMainWorld("electron", api);
contextBridge.exposeInMainWorld("cloudMusicBridge", {
  listen: (callback: (command: string, args: Record<string, unknown>) => Promise<unknown>) => {
    const handler = async (_: Electron.IpcRendererEvent, id: string, command: string, args: Record<string, unknown>) => {
      let result: unknown;
      try {
        result = { ok: true, data: (await callback(command, args)) ?? null };
      } catch (error) {
        result = { ok: false, error: error instanceof Error ? error.message : "Biu 操作失败" };
      }
      ipcRenderer.send("cloudmusic-bridge:reply", id, result);
    };
    ipcRenderer.on("cloudmusic-bridge:command", handler);
    return () => ipcRenderer.removeListener("cloudmusic-bridge:command", handler);
  },
});''')
    edit('src/app.tsx', 'import { useEffect } from "react";',
         'import { useEffect } from "react";\nimport { connectCloudMusicBridge } from "./cloudmusic-bridge";')
    edit('src/app.tsx', '  const routeElement = useRoutes(routes);',
         '  useEffect(connectCloudMusicBridge, []);\n  const routeElement = useRoutes(routes);')
    edit('src/store/play-list.ts', '            audio.onended = () => {',
         '            audio.onended = () => {\n'
         '              if (get().playId?.startsWith("cloudmusic-bridge:")) return;')
    edit('src/store/play-list.ts', '      if (isUrlValid(playItem?.audioUrl) && audio.paused) {',
         '      if (playItem?.id.startsWith("cloudmusic-bridge:") && playItem.audioUrl) {\n'
         '        resetAudioAndPlay(playItem.audioUrl);\n'
         '        updateMediaSession({ title: playItem.title, artist: playItem.ownerName, cover: playItem.cover });\n'
         '        return;\n'
         '      }\n'
         '      if (isUrlValid(playItem?.audioUrl) && audio.paused) {')
    edit('plugins/rsbuild-plugin-electron.ts', '      await buildElectron();',
         '      if (!process.env.CLOUDMUSIC_BRIDGE_BUILD) await buildElectron();')


if __name__ == '__main__':
    main()
