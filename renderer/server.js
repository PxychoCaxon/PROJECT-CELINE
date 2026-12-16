import { createHash } from "node:crypto";
import { readFile, access } from "node:fs/promises";
import { createServer } from "node:http";
import { resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { layout } from "./layout.js";
import { RenderError, validate } from "./spec.js";

const origin = "http://renderer.invalid";
const fontRoot = new URL("./node_modules/@excalidraw/excalidraw/dist/prod/fonts/", import.meta.url);
const bundle = new URL("./dist/browser.js", import.meta.url);
const maxInput = 524288;
const maxOutput = 4 * 1024 * 1024;
const timeout = 14000;
const browserPath = process.env.CHROMIUM_PATH || undefined;

export async function render(raw, executablePath = browserPath) {
  const spec = validate(raw);
  const { chromium } = await import("playwright-core");
  const browser = await chromium.launch({ executablePath, timeout: 7000 });
  let timer;
  try {
    const task = async () => {
      const page = await browser.newPage({ serviceWorkers: "block" });
      await page.addInitScript((base) => { globalThis.EXCALIDRAW_ASSET_PATH = base; }, origin + "/");
      await page.route("**/*", async (route) => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) return route.abort();
        if (url.pathname === "/") return route.fulfill({ contentType: "text/html",
          body: '<!doctype html><meta charset="utf-8"><script src="/browser.js"></script>' });
        if (url.pathname === "/browser.js") return route.fulfill({ path: fileURLToPath(bundle),
          contentType: "text/javascript" });
        const font = /^\/fonts\/([\w-]+\/[\w.-]+\.woff2)$/.exec(url.pathname);
        if (font) {
          try {
            return await route.fulfill({ body: await readFile(new URL(font[1], fontRoot)),
              contentType: "font/woff2" });
          } catch {
            return route.abort();
          }
        }
        return route.abort();
      });
      await page.goto(origin, { timeout });
      return page.evaluate((data) => globalThis.renderDrawing(data), {
        source: layout(spec), editable: spec.type === "editable", formats: spec.formats,
        theme: spec.style?.theme ?? "light",
        background: spec.style?.background ?? spec.scene?.appState?.viewBackgroundColor ?? "#ffffff",
      });
    };
    const { output, dimensions } = await Promise.race([
      task(),
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new RenderError("render_timeout", "Render deadline passed", 504)), timeout);
      }),
    ]);
    const artifacts = {};
    for (const format of spec.formats) {
      const value = output[format];
      if (typeof value !== "string" || !value.length) throw Error("missing_export");
      const bytes = Buffer.from(value, format === "png" ? "base64" : "utf8");
      if (bytes.length > maxOutput) throw new RenderError("resource_limit", "Output too large", 413);
      if (format === "png" && (bytes.subarray(0, 8).toString("hex") !== "89504e470d0a1a0a" ||
        bytes.readUInt32BE(16) !== dimensions.width || bytes.readUInt32BE(20) !== dimensions.height)) {
        throw Error("invalid_png");
      }
      if (format === "svg" && !value.startsWith("<svg")) throw Error("invalid_svg");
      if (format === "excalidraw" && !JSON.parse(value).elements?.length) throw Error("invalid_scene");
      artifacts[format] = { data: value, encoding: format === "png" ? "base64" : "utf8",
        sha256: createHash("sha256").update(bytes).digest("hex"), bytes: bytes.length };
    }
    return { request_id: spec.request_id, status: "ok", schema_version: 1,
      engine: "excalidraw-0.18.1", dimensions, artifacts };
  } catch (error) {
    if (error.message.includes("resource_limit")) {
      throw new RenderError("resource_limit", "Export dimensions exceed limits", 413);
    }
    if (error.name === "TimeoutError") throw new RenderError("render_timeout", "Browser timed out", 504);
    throw error;
  } finally {
    clearTimeout(timer);
    await browser.close();
  }
}

export function server({ enabled = true } = {}) {
  let active = 0;
  return createServer({ requestTimeout: 22000, headersTimeout: 5000 }, async (req, res) => {
    let id = null;
    let rendering = false;
    const reply = (status, body) => {
      res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
      res.end(JSON.stringify(body));
    };
    try {
      if (req.method === "GET" && req.url === "/health") {
        if (!enabled) return reply(200, { ok: true, enabled: false, schema_version: 1 });
        await access(bundle);
        if (browserPath) await access(browserPath);
        return reply(200, { ok: true, enabled: true, active, schema_version: 1 });
      }
      if (req.method !== "POST" || req.url !== "/render") return reply(404, { status: "not_found" });
      if (!enabled) throw new RenderError("renderer_disabled", "Drawing is disabled", 503);
      if (!/^application\/json(?:;|$)/i.test(req.headers["content-type"] ?? "")) {
        throw new RenderError("invalid_specification", "Expected application/json", 415);
      }
      if (active >= 2) throw new RenderError("resource_limit", "Renderer busy", 429);
      active++;
      rendering = true;
      let length = 0;
      const chunks = [];
      for await (const chunk of req) {
        length += chunk.length;
        if (length > maxInput) {
          reply(413, { status: "error", request_id: null, error: { code: "resource_limit", message: "Request too large" } });
          return;
        }
        chunks.push(chunk);
      }
      let raw;
      try {
        raw = JSON.parse(Buffer.concat(chunks).toString("utf8"));
      } catch {
        throw new RenderError("invalid_specification", "Malformed JSON");
      }
      id = typeof raw?.request_id === "string" ? raw.request_id.slice(0, 64) : null;
      return reply(200, await render(raw));
    } catch (error) {
      const timeoutError = error.name === "TimeoutError";
      const known = error instanceof RenderError;
      return reply(known ? error.status : timeoutError ? 504 : 500, {
        status: "error", request_id: id,
        error: { code: known ? error.code : timeoutError ? "render_timeout" : "internal_failure",
          message: known ? error.message : timeoutError ? "Browser timed out" : "Rendering failed" },
      });
    } finally {
      if (rendering) active--;
    }
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const enabled = (process.env.CELINE_VISUAL_ENABLED ?? "true").toLowerCase() === "true";
  server({ enabled }).listen(Number(process.env.PORT ?? 8080), "0.0.0.0");
}
