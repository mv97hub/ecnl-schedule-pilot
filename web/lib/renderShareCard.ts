import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import type { ReactElement, ReactNode } from "react";

type Serialized =
  | string
  | number
  | null
  | Serialized[]
  | { type: string; key: string | null; props: Record<string, unknown> };

/** Plain JSON for the child. Host elements only, so the parent never loads next/og. */
export function serializeElement(node: ReactNode): Serialized {
  if (node == null || typeof node === "boolean") return null;
  if (typeof node === "string" || typeof node === "number") return node;
  if (Array.isArray(node)) return node.map((child) => serializeElement(child));
  if (typeof node === "object" && node !== null && "type" in node) {
    const type = (node as { type: unknown }).type;
    if (typeof type !== "string") throw new Error("Share card has a node the renderer cannot send to the child");
    const element = node as ReactElement<Record<string, unknown>>;
    const props: Record<string, unknown> = { ...element.props };
    if ("children" in props) props.children = serializeElement(props.children as ReactNode);
    const serialized: Serialized = { type, key: element.key == null ? null : String(element.key), props };
    return serialized;
  }
  throw new Error("Share card has a node the renderer cannot send to the child");
}

function scriptPath(): string {
  const candidates = [
    join(process.cwd(), "scripts/render-share-card.mjs"),
    join(process.cwd(), "web/scripts/render-share-card.mjs"),
  ];
  const found = candidates.find((path) => existsSync(path));
  if (!found) throw new Error("Share card renderer is missing");
  return found;
}

function childEnv(): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = { ...process.env };
  delete env.__NEXT_CACHE_COMPONENTS;
  delete env.NEXT_RUNTIME;
  if (env.NODE_OPTIONS) {
    const stripped = env.NODE_OPTIONS.replace(/--inspect(-brk)?(=\S+)?/g, "").replace(/\s+/g, " ").trim();
    if (stripped) env.NODE_OPTIONS = stripped;
    else delete env.NODE_OPTIONS;
  }
  return env;
}

/** Draw one card in a fresh Node process and return the PNG. The child exits. */
export function renderShareCard(element: ReactElement, size: { width: number; height: number }): Promise<Buffer> {
  const payload = JSON.stringify({
    width: size.width,
    height: size.height,
    element: serializeElement(element),
  });
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [scriptPath()], {
      stdio: ["pipe", "pipe", "pipe"],
      env: childEnv(),
    });
    const out: Buffer[] = [];
    const err: Buffer[] = [];
    let settled = false;
    const finish = (error: Error | null, png?: Buffer) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (error) reject(error);
      else resolve(png as Buffer);
    };
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      finish(new Error("Share card renderer timed out"));
    }, 20_000);
    child.stdout.on("data", (chunk: Buffer) => out.push(Buffer.from(chunk)));
    child.stderr.on("data", (chunk: Buffer) => err.push(Buffer.from(chunk)));
    child.on("error", (error) => finish(error));
    child.on("close", (code) => {
      const png = Buffer.concat(out);
      const pngOk = png.length >= 8 && png[0] === 0x89 && png[1] === 0x50 && png[2] === 0x4e && png[3] === 0x47;
      if (code !== 0 || !pngOk) {
        const detail = Buffer.concat(err).toString("utf8").trim().slice(0, 500);
        finish(new Error(detail || `Share card renderer exited ${code}`));
        return;
      }
      finish(null, png);
    });
    child.stdin.on("error", () => undefined);
    child.stdin.write(payload);
    child.stdin.end();
  });
}
