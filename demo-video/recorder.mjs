import fs from "node:fs";
import { execFileSync } from "node:child_process";
// Records a page via CDP screencast frames, writes an MP4 of exactly `duration` seconds (CFR 30).
export class Recorder {
  constructor(page) { this.page = page; }
  async start(dir) {
    this.dir = dir; fs.rmSync(dir, { recursive: true, force: true }); fs.mkdirSync(dir, { recursive: true });
    this.frames = []; this.cdp = await this.page.createCDPSession();
    this.cdp.on("Page.screencastFrame", async (f) => {
      const n = this.frames.length; const file = `${dir}/f${String(n).padStart(6, "0")}.jpg`;
      fs.writeFileSync(file, Buffer.from(f.data, "base64"));
      this.frames.push({ file, t: f.metadata.timestamp });
      try { await this.cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }); } catch {}
    });
    await this.cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: 1920, maxHeight: 1080, everyNthFrame: 1 });
    this.t0 = Date.now() / 1000;
  }
  async stop(out, duration) {
    await this.cdp.send("Page.stopScreencast");
    await new Promise(r => setTimeout(r, 200));
    const fr = this.frames; if (!fr.length) throw new Error("no frames");
    // concat demuxer list: each frame held until the next one; first frame starts at recording start.
    let list = ""; const start = Math.min(this.t0, fr[0].t);
    for (let i = 0; i < fr.length; i++) {
      const from = i === 0 ? start : fr[i].t; const to = i + 1 < fr.length ? fr[i + 1].t : start + duration;
      list += `file '${fr[i].file}'\nduration ${Math.max(to - from, 0.001).toFixed(4)}\n`;
    }
    list += `file '${fr[fr.length - 1].file}'\n`;
    fs.writeFileSync(`${this.dir}/list.txt`, list);
    execFileSync("ffmpeg", ["-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", `${this.dir}/list.txt`,
      "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p",
      "-t", String(duration), "-c:v", "libx264", "-preset", "medium", "-crf", "18", out]);
  }
}
