import { type BrowserWindow, ipcMain } from "electron";
import { readdir, readFile, rename, unlink, writeFile } from "node:fs/promises";
import { join } from "node:path";

export function installCloudMusicBridge(window: BrowserWindow, directory: string) {
  const commands = new Set(["ping", "search", "resolve", "play", "status", "stop", "toggle"]);
  let busy = false;
  let reply: ((value: unknown) => void) | undefined;
  let activeId: string | undefined;

  const onReply = (event: Electron.IpcMainEvent, id: string, value: unknown) => {
    if (event.sender === window.webContents && id === activeId) reply?.(value);
  };
  ipcMain.on("cloudmusic-bridge:reply", onReply);

  const timer = setInterval(async () => {
    if (busy || window.isDestroyed()) return;
    busy = true;
    try {
      for (const file of await readdir(directory)) {
        const id = /^request-([a-f0-9]{32})\.json$/.exec(file)?.[1];
        if (!id) continue;
        const requestPath = join(directory, file);
        let result: unknown;
        try {
          const request = JSON.parse(await readFile(requestPath, "utf8")) as {
            command?: unknown; deadline?: unknown; args?: unknown;
          };
          if (typeof request.command !== "string" || typeof request.deadline !== "number") {
            throw new Error("Invalid bridge request");
          }
          const { command, deadline, args } = request;
          if (Date.now() > deadline) continue;
          if (command === "show") {
            window.show();
            result = { ok: true, data: null };
          } else if (commands.has(command)) {
            activeId = id;
            result = await new Promise(resolve => {
              const timeout = setTimeout(() => {
                resolve({ ok: false, error: "Biu 操作超时" });
              }, Math.max(1, deadline - Date.now()));
              reply = value => {
                clearTimeout(timeout);
                resolve(value);
              };
              window.webContents.send("cloudmusic-bridge:command", id, command, args);
            });
          } else {
            result = { ok: false, error: "未知 Biu 操作" };
          }
        } catch {
          result = { ok: false, error: "Biu 无法处理请求" };
        } finally {
          activeId = undefined;
          reply = undefined;
          await unlink(requestPath).catch(() => undefined);
        }
        const responsePath = join(directory, `response-${id}.json`);
        await writeFile(`${responsePath}.tmp`, JSON.stringify(result), "utf8");
        await rename(`${responsePath}.tmp`, responsePath);
      }
    } catch {
      // The owner may already have closed and removed the temporary directory.
    } finally {
      busy = false;
    }
  }, 80);
  window.once("closed", () => {
    clearInterval(timer);
    ipcMain.removeListener("cloudmusic-bridge:reply", onReply);
  });
}
