// studio_clipboard.cjs
/* Real static-site UI/codec tests; deterministic Clipboard API boundary doubles.
 * Native Chromium ClipboardItem smoke is separate from the cross-engine matrix.
 * No Android/iOS, OS picker, camera hardware, or native permission evidence.
 */
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { deflateSync } = require("node:zlib");
const pw = require(process.env.IRONMATE_PLAYWRIGHT_MODULE || "playwright");
const root = path.resolve(__dirname, "..");
const output = path.resolve(process.env.IRONMATE_CLIPBOARD_EVIDENCE || "build/studio-clipboard");
const engines = (process.env.IRONMATE_BROWSERS || "chromium,firefox,webkit").split(",");
const site = fs.mkdtempSync(path.join(os.tmpdir(), "ironmate-clipboard-"));
const server = spawn(process.env.PYTHON || "python", ["-u", "-c", `
from image_studio import build_site
from pathlib import Path
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import sys
root = Path(sys.argv[1])
build_site(root / 'Ironmate')
s = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
print(f'http://127.0.0.1:{s.server_port}/Ironmate/', flush=True)
s.serve_forever()
`, site], { cwd: root, stdio: ["ignore", "pipe", "ignore"] });
// Independent PNG fixture encoder. RGBA includes transparent and half-alpha pixels.
function png(width, height, rgba = [255, 0, 0, 255]) {
  const chunk = (tag, data) => {
    const body = Buffer.concat([Buffer.from(tag), data]);
    let crc = 0xffffffff;
    for (const b of body) {
      crc ^= b;
      for (let n = 0; n < 8; n++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
    }
    const result = Buffer.alloc(data.length + 12);
    result.writeUInt32BE(data.length);
    body.copy(result, 4);
    result.writeUInt32BE((crc ^ 0xffffffff) >>> 0, result.length - 4);
    return result;
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width); header.writeUInt32BE(height, 4); header[8] = 8; header[9] = 6;
  const row = Buffer.alloc(1 + width * 4);
  for (let i = 0; i < width * 4; i++) row[i + 1] = rgba[i % rgba.length];
  return Buffer.concat([Buffer.from("89504e470d0a1a0a", "hex"), chunk("IHDR", header),
    chunk("IDAT", deflateSync(Buffer.concat(Array(height).fill(row)))), chunk("IEND", Buffer.alloc(0))]);
}
const pixels = [255, 0, 0, 255, 0, 255, 0, 128, 0, 0, 0, 0];
const image = png(3, 1, pixels).toString("base64");
const green = png(1, 1, [0, 255, 0, 255]).toString("base64");
const uri = "data:image/png;base64," + image;
const binary = (base64 = image, type = "image/png") => ({ formats: [{ type, base64 }] });
let browser;
(async () => {
  fs.mkdirSync(output, { recursive: true });
  const url = await new Promise((resolve, reject) => {
    let data = "";
    const timer = setTimeout(() => reject(new Error("static server startup timeout")), 10000);
    server.stdout.on("data", c => {
      data += c;
      const m = data.match(/http:\/\/127\.0\.0\.1:\d+\/Ironmate\//);
      if (m) { clearTimeout(timer); resolve(m[0]); }
    });
    server.on("error", e => { clearTimeout(timer); reject(e); });
    server.on("exit", code => { clearTimeout(timer); reject(new Error("server exited " + code)); });
  });
  for (const engine of engines) {
    assert(["chromium", "firefox", "webkit"].includes(engine), "known browser");
    browser = await pw[engine].launch({
      headless: true,
      ...(engine === "chromium" && process.env.IRONMATE_CHROME
        ? { executablePath: process.env.IRONMATE_CHROME } : {}),
    });
    const page = await browser.newPage();
    page.setDefaultTimeout(10000);
    const errors = [], remote = [], checks = [];
    page.on("pageerror", e => errors.push(e.message));
    page.on("request", r => { if (!/^(http:\/\/127\.0\.0\.1:|blob:|data:)/.test(r.url())) remote.push(r.url()); });
    page.on("dialog", d => d.accept());
    await page.goto(url);                                                              // 📽️ the one editor (ONE-EDITOR #301)
    await page.waitForFunction(() => !!window.IronmateSlideStudio);
    const layers = () => page.evaluate(() => IronmateSlideStudio.deck.slides[IronmateSlideStudio.active].layers.length);
    const failed = () => page.evaluate(() => document.querySelector("#slides-status").dataset);   // { error, code }
    async function reset() {
      await page.evaluate(() => IronmateSlideStudio.act("new"));                      // 🆕 one blank page, the status cleared
      assert.equal(await layers(), 0);
    }
    async function snapshot() {
      return page.evaluate(() => JSON.stringify(IronmateSlideStudio.deck));
    }
    async function normalized() {
      return page.evaluate(async () => {
        const layer = IronmateSlideStudio.deck.slides[IronmateSlideStudio.active].layers.at(-1);
        const img = new Image(); img.src = layer.src; await img.decode();
        const cv = document.createElement("canvas"); cv.width = img.width; cv.height = img.height;
        const ctx = cv.getContext("2d"); ctx.drawImage(img, 0, 0);
        return { width: img.width, height: img.height, pixels: [...ctx.getImageData(0, 0, cv.width, cv.height).data] };
      });
    }
    async function scenario(name, config, code = null, expectedPixels = pixels) {
      await reset();
      const before = await snapshot();
      await page.evaluate(config => {
        window.clipboardCalls = { read: 0, readText: 0, getType: 0, arrayBuffer: 0 };
        const fail = name => { throw new DOMException("injected clipboard failure", name); };
        const clipboard = {};
        if (!config.noText) clipboard.readText = async () => {
          clipboardCalls.readText++; if (config.textError) fail(config.textError); return config.text || "";
        };
        if (!config.noRead) clipboard.read = async () => {
          clipboardCalls.read++; if (config.readError) fail(config.readError);
          return (config.items || []).map(item => ({
            types: item.formats.map(f => f.type),
            getType: async type => {
              clipboardCalls.getType++;
              const format = item.formats.find(f => f.type === type);
              if (format.error) fail(format.error);
              const blob = new Blob([Uint8Array.from(atob(format.base64 || ""), c => c.charCodeAt(0))], { type });
              if (format.oversized) Object.defineProperty(blob, "size", { value: 32 * 1024 * 1024 + 1 });
              const read = blob.arrayBuffer.bind(blob);
              blob.arrayBuffer = () => { clipboardCalls.arrayBuffer++; return read(); };
              return blob;
            },
          }));
        };
        Object.defineProperty(navigator, "clipboard", { configurable: true, value: config.absent ? undefined : clipboard });
      }, config);
      await page.evaluate(() => IronmateSlideStudio.act("clipboard"));                 // 📥 クリップボード, awaited
      const dialog = page.locator("#slides-paste");
      if (code === "paste-dialog") {
        assert.equal(await dialog.isVisible(), true, name + " opens the manual paste fallback");
        assert.equal(await page.locator("#slides-paste-text").evaluate(el => el === document.activeElement), true, name);
        assert.equal(await snapshot(), before, name + " must preserve the deck");
        assert.deepEqual({ ...(await failed()) }, { error: "false", code: "" }, name);
        await dialog.getByRole("button", { name: "キャンセル" }).click();
        assert.equal(await dialog.isVisible(), false, name);
        assert.equal(await snapshot(), before, name + " cancel must preserve the deck");
      } else if (code) {
        assert.deepEqual({ ...(await failed()) }, { error: "true", code }, name);
        assert.equal(await snapshot(), before, name + " must preserve the deck");
      } else {
        assert.equal((await failed()).code, "", name);
        assert.equal(await layers(), 1, name);
        if (expectedPixels) assert.deepEqual((await normalized()).pixels, expectedPixels, name);
      }
      checks.push(name);
      console.log(engine + ": " + name);
      return page.evaluate(() => clipboardCalls);
    }
    let calls = await scenario("ordinary-text-and-PNG", { text: "これは普通のメモです", items: [binary()] });
    assert.equal(calls.read, 1); assert.equal(calls.readText, 1);
    await scenario("base64-of-nonimage-and-PNG", { text: Buffer.from("ordinary text").toString("base64"), items: [binary()] });
    calls = await scenario("image-Base64-wins-over-binary", { text: uri, items: [binary(green)] });
    assert.equal(calls.read, 0);
    await scenario("raw-image-Base64", { text: image, noRead: true });
    await scenario("BOM-case-parameters-and-wrapping", { text: "\uFEFF DATA:IMAGE/PNG;charset=utf-8;BASE64,\n" + image + "\n" });
    calls = await scenario("invalid-image-data-URI-does-not-import-stale-PNG", { text: "data:image/png;base64,!!!", items: [binary()] }, "clipboard-invalid-image");
    assert.equal(calls.read, 0);
    for (const [name, text] of [
      ["truncated-raw-PNG-signature", "iVBORw0KGg"],
      ["truncated-PNG-URI-payload", "data:image/png;base64,iVBORw0KGg"],
    ]) {
      calls = await scenario(name + "-does-not-import-stale-PNG", { text, items: [binary(green)] }, "clipboard-invalid-image");
      assert.equal(calls.read, 0, name);
    }
    calls = await scenario("near-magic-note-falls-back-to-binary", { text: "iVBORw0KG ordinary note", items: [binary()] });
    assert.equal(calls.read, 1);
    await scenario("invalid-image-URI-header", { text: "data:image/png,abc", items: [binary()] }, "clipboard-invalid-image");
    await scenario("MIME-mismatch-text", { text: uri.replace("image/png", "image/jpeg"), items: [binary()] }, "clipboard-invalid-image");
    await scenario("unsupported-image-URI", { text: "data:image/gif;base64,R0lGODlh", items: [binary()] }, "clipboard-invalid-image");
    await scenario("recognized-raw-image-with-invalid-padding", { text: image + "=", items: [binary()] }, "clipboard-invalid-image");
    await scenario("undecodable-image-text", { text: "data:image/png;base64," + Buffer.from("89504e470d0a1a0a000000000000", "hex").toString("base64"), items: [binary()] }, "clipboard-invalid-image");
    await scenario("text-denied-image-readable", { textError: "NotAllowedError", items: [binary()] });
    await scenario("text-failed-image-readable", { textError: "UnknownError", items: [binary()] });
    await scenario("text-unsupported-image-readable", { textError: "NotSupportedError", items: [binary()] });
    await scenario("binary-only-API", { noText: true, items: [binary()] });
    await scenario("both-APIs-denied", { textError: "NotAllowedError", readError: "NotAllowedError" }, "paste-dialog");
    await scenario("normal-text-image-denied", { text: "memo", readError: "NotAllowedError" }, "paste-dialog");
    await scenario("security-error", { noText: true, readError: "SecurityError" }, "paste-dialog");
    await scenario("API-absent", { absent: true }, "paste-dialog");
    await scenario("read-methods-absent", { noText: true, noRead: true }, "paste-dialog");
    await scenario("API-NotSupportedError", { noText: true, readError: "NotSupportedError" }, "paste-dialog");
    await scenario("API-other-failure", { noText: true, readError: "UnknownError" }, "paste-dialog");
    await scenario("text-only-no-image", { text: "memo", noRead: true }, "clipboard-no-image");
    calls = await scenario("empty-clipboard", {}, "paste-dialog");
    assert.equal(calls.readText, 1, "do not retry readText");
    await scenario("nonimage-items", { items: [{ formats: [{ type: "text/html" }] }] }, "paste-dialog");
    await reset();
    await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined }));
    await page.evaluate(() => IronmateSlideStudio.act("clipboard"));
    const paste = page.locator("#slides-paste");
    // A dialog's close event is delivered later, after it may already have been opened again.
    const draftSurvived = await paste.evaluate(async dialog => {
      const closed = new Promise(resolve => dialog.addEventListener("close", resolve, { once: true }));
      dialog.close();
      dialog.showModal();
      const draft = dialog.querySelector("textarea");
      draft.value = "new paste draft";
      await closed;
      return draft.value === "new paste draft";
    });
    assert.equal(draftSurvived, true, "a queued close event must not clear the reopened dialog");
    // The provider's split_slides contract preserves an intentional empty middle page.
    const markdown = "# 東京 🧪\n\n本文\n\n ---\n\n---\n\n## 2枚目";
    await paste.locator("textarea").fill("data:text/markdown;charset=utf-8;base64," + Buffer.from(markdown).toString("base64"));
    await paste.getByRole("button", { name: "読み込む" }).click();
    await paste.waitFor({ state: "hidden" }).catch(async cause => {
      const diagnostic = await page.evaluate(() => ({
        app: document.querySelector("#slides-status").textContent,
        dialog: document.querySelector("#slides-paste-status").textContent,
        textareaLength: document.querySelector("#slides-paste-text").value.length,
        pages: IronmateSlideStudio.deck.slides.length,
        focused: document.activeElement?.id,
      }));
      throw new Error("Manual Markdown paste did not finish: " + JSON.stringify({ diagnostic, errors }), { cause });
    });
    const imported = await page.evaluate(() => IronmateSlideStudio.deck.slides.map(slide => slide.layers[0]?.text || ""));
    assert.deepEqual(imported, ["東京 🧪", "", "2枚目"]);
    checks.push("manual-clipboard-Markdown-empty-middle-slide");
    await scenario("later-item-after-getType-denial", { items: [{ formats: [{ type: "image/png", error: "NotAllowedError" }] }, binary()] });
    await scenario("later-format-after-corrupt-image", { items: [{ formats: [{ type: "image/jpeg", base64: image }, { type: "image/png", base64: image }] }] });
    await scenario("binary-MIME-mismatch", { items: [binary(image, "image/jpeg")] }, "clipboard-invalid-image");
    calls = await scenario("binary-over-32MiB-before-arrayBuffer", { items: [{ formats: [{ type: "image/png", base64: image, oversized: true }] }] }, "clipboard-invalid-image");
    assert.equal(calls.arrayBuffer, 0);
    // Exercise real decoded-byte ceiling (32MiB and +1), including raw text.
    const atLimit = Buffer.alloc(32 * 1024 * 1024); Buffer.from(image, "base64").copy(atLimit);
    await scenario("binary-exactly-32MiB", { items: [binary(atLimit.toString("base64"))] });
    await scenario("raw-Base64-exactly-32MiB", { text: atLimit.toString("base64") });
    const over = Buffer.concat([atLimit, Buffer.from([0])]).toString("base64");
    await scenario("raw-Base64-over-32MiB", { text: over, items: [binary()] }, "clipboard-invalid-image");
    await scenario("URI-Base64-over-32MiB", { text: "data:image/png;base64," + over }, "clipboard-invalid-image");
    async function dropFile(types) {
      await page.evaluate(({types, image}) => {
        const transfer = new DataTransfer();
        const bytes = Uint8Array.from(atob(image), c => c.charCodeAt(0));
        for (const type of types) transfer.items.add(new File([bytes], "drop.png", {type}));
        const event = new Event("drop", {bubbles: true, cancelable: true});
        Object.defineProperty(event, "dataTransfer", {value: transfer});
        document.querySelector("#slides-stage").dispatchEvent(event);
        if (!event.defaultPrevented) throw Error("file drop was not handled");
      }, {types, image});
    }
    await reset();
    await dropFile(["image/png"]);
    await page.waitForFunction(() => IronmateSlideStudio.deck.slides[0].layers.length === 1);
    assert.deepEqual(await normalized(), {width: 3, height: 1, pixels});
    checks.push("drop-file-RGBA-dimensions");
    let before = await snapshot();
    await dropFile(["image/jpeg"]);                                                       // PNG bytes declared as JPEG
    await page.waitForFunction(() => document.querySelector("#slides-status").dataset.error === "true");
    assert.equal(await snapshot(), before);
    await reset();
    await dropFile(["image/png", "image/png"]);                                           // two files: the first comes in
    await page.waitForFunction(() => IronmateSlideStudio.deck.slides[0].layers.length === 1);
    checks.push("drop-rejects-wrong-MIME-and-takes-the-first-file");
    // File and camera choosers (📥 画像 カメラ, PySaiyanWeBoo's toolbar holds them) still use the same strict import pipeline.
    for (const [act, id] of [["image", "image"], ["camera", "camera-image"]]) {
      const chooser = `#slides-toolbar [data-ui-file="${act}"]`;
      await reset();
      await page.locator(chooser).setInputFiles({ name: "rgba.png", mimeType: "image/png", buffer: Buffer.from(image, "base64") });
      await page.waitForFunction(() => IronmateSlideStudio.deck.slides[0].layers.length === 1);
      assert.deepEqual(await normalized(), { width: 3, height: 1, pixels });
      checks.push(id + "-file-input-RGBA-dimensions");
      const before = await snapshot();
      await page.evaluate(sel => {
        const input = document.querySelector(sel);
        Object.defineProperty(input, "files", { configurable: true, value: [] });
        input.dispatchEvent(new Event("change"));
      }, chooser);
      assert.equal(await snapshot(), before);
      checks.push(id + "-cancel-keeps-deck");
      await page.evaluate(sel => delete document.querySelector(sel).files, chooser);
    }
    // Browser-owned JPEG/WebP encoders -> real decoders, compare dimensions only.
    for (const mime of ["image/jpeg", "image/webp"]) {
      const encoded = await page.evaluate(mime => {
        const cv = document.createElement("canvas"); cv.width = 3; cv.height = 2;
        const ctx = cv.getContext("2d"); ctx.fillStyle = "#20a060"; ctx.fillRect(0, 0, 3, 2);
        return cv.toDataURL(mime);
      }, mime);
      assert(encoded.startsWith("data:" + mime + ";base64,"), "encoder supports " + mime);
      await scenario(mime + "-binary", { items: [binary(encoded.split(",")[1], mime)] }, null, null);
      const result = await normalized(); assert.equal(result.width, 3); assert.equal(result.height, 2);
    }
    // 🖼️ a picture is never refused for its size in pixels: StudioCore's picture() fits it to 4 MP and the editor's 1920 long side
    const sides = () => page.evaluate(async () => {
      const img = new Image(); img.src = IronmateSlideStudio.deck.slides[0].layers.at(-1).src; await img.decode();
      return [img.width, img.height];
    });
    await scenario("1920-long-side-accepted-without-resize", { items: [binary(png(1920, 1080).toString("base64"))] }, null, null);
    assert.deepEqual(await sides(), [1920, 1080]);
    await scenario("over-4MP-shrunk-to-1920", { items: [binary(png(4096, 3072).toString("base64"))] }, null, null);
    const shrunk = await sides();
    assert(shrunk[0] === 1920 && Math.abs(shrunk[0] / shrunk[1] - 4 / 3) < 0.01, "shrunk, aspect kept: " + shrunk);
    // Genuine OS Clipboard API integration, Chromium only; other engines use
    // deterministic boundary doubles above, not claims of native OS success.
    let nativeClipboard = "not exercised";
    if (engine === "chromium") {
      await reset();
      await page.evaluate(() => delete navigator.clipboard);
      await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
      await page.evaluate(async ({ image }) => {
        const bytes = Uint8Array.from(atob(image), c => c.charCodeAt(0));
        await navigator.clipboard.write([new ClipboardItem({
          "text/plain": new Blob(["ordinary memo"], { type: "text/plain" }),
          "image/png": new Blob([bytes], { type: "image/png" }),
        })]);
      }, { image });
      await page.click('#slides-toolbar [data-act="import"]');                        // 📥 どの形式から？ → クリップボード
      await page.click('#slides-candidates button:text-is("クリップボード")');
      await page.waitForFunction(() => IronmateSlideStudio.deck.slides[0].layers.length === 1
        || document.querySelector("#slides-status").dataset.error === "true");
      assert.equal((await failed()).error, "false");
      assert.deepEqual((await normalized()).pixels, pixels);
      checks.push("native-Chromium-mixed-text-PNG");
      nativeClipboard = "ClipboardItem write + button read, mixed text/plain and image/png";
    }
    assert.deepEqual(errors, []); assert.deepEqual(remote, []);
    await page.screenshot({ path: path.join(output, engine + ".png") });
    fs.writeFileSync(path.join(output, engine + ".json"), JSON.stringify({
      engine, version: browser.version(), playwright: require(path.join(path.dirname(require.resolve(process.env.IRONMATE_PLAYWRIGHT_MODULE || "playwright")), "package.json")).version,
      hosting: "static /Ironmate/", clipboardMatrix: "injected API boundary, real UI/codec", nativeClipboard,
      checks, pageErrors: errors, externalRequests: remote, physicalAndroidIOS: "not tested",
    }, null, 2) + "\n");
    console.log(engine + " " + browser.version() + ": " + checks.length + " checks passed");
    await browser.close(); browser = null;
  }
})().catch(e => { console.error(e); process.exitCode = 1; }).finally(async () => {
  if (browser) await browser.close(); server.kill(); fs.rmSync(site, { recursive: true, force: true });
});
