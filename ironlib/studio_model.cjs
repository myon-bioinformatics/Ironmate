/* Several scenes as one deck (checked, kept as JSON, pages added, copied, deleted and moved) and measured for the PPTX that
   page_ooxml.deck_file writes into the PptxGenJS-generated package shell. The scenes themselves are PySaiyanWeBoo's: its page gives
   globalThis.StudioCore (validate, textLayout, arrowGeometry, layerSVG, …), read when a function here is called. */
const IronmateSlideShell = typeof module === "object" && module.exports
  ? require("./slide_shell.json") : JSON.parse(document.getElementById("workbench-shell").textContent);

const IronmateSlides = (function (shell) {
  "use strict";
  const SCHEMA = "ironmate-slide-deck/1",
    LIMIT = 32 * 1024 * 1024;
  const encoder = new TextEncoder();
  function validate(deck) {
    if (
      !deck ||
      deck.schema !== SCHEMA ||
      !Array.isArray(deck.slides) ||
      deck.slides.length < 1 ||
      deck.slides.length > 20
    )
      throw Error("スライドは1〜20枚です。");
    let bytes = 0;
    const slides = deck.slides.map((scene) => {
      bytes += encoder.encode(JSON.stringify(scene)).length;
      if (bytes > LIMIT) throw Error("全スライドは32MiB以下にしてください。");
      const checked = StudioCore.validate(scene);
      for (const layer of checked.layers)
        if (layer.kind === "text" && !layer.mono && layer.wrap === undefined)
          layer.wrap = true;
      return checked;
    });
    if (
      slides.some(
        (s) => s.width !== slides[0].width || s.height !== slides[0].height,
      )
    )
      throw Error("全スライドを同じ幅・高さにしてください。");
    const title = typeof deck.title === "string" ? deck.title : "Ironmate";
    if (title.length > 200) throw Error("資料名は200文字以下です。");
    return { schema: SCHEMA, title, slides };
  }
  function deckText(deck) {
    const text = JSON.stringify(validate(deck));
    if (encoder.encode(text).length > LIMIT)
      throw Error("全スライドは32MiB以下にしてください。");
    return text;
  }
  function edit(input, action, active = 0) {
    // One page operation on a deck: "add" (a blank page after this one), "duplicate", "delete", "up", "down".
    // Returns the checked deck and the page to show next; the last page is never deleted and the ends do not wrap.
    const deck = validate(input),
      slides = deck.slides;
    if (!Number.isInteger(active) || active < 0 || active >= slides.length)
      throw Error("スライドの位置が不正です。");
    if (action === "add" || action === "duplicate") {
      if (slides.length >= 20) throw Error("スライドは最大20枚です。");
      slides.splice(
        active + 1,
        0,
        action === "add"
          ? { schema: StudioCore.SCHEMA, width: slides[0].width, height: slides[0].height, background: "#FFFFFF", layers: [] }
          : structuredClone(slides[active]),
      );
      return { deck, active: active + 1 };
    }
    if (action === "delete") {
      if (slides.length > 1) slides.splice(active, 1);
      return { deck, active: Math.min(active, slides.length - 1) };
    }
    if (action !== "up" && action !== "down") throw Error("スライドの操作が不正です。");
    const index = active + (action === "up" ? -1 : 1);
    if (index < 0 || index >= slides.length) return { deck, active };
    [slides[active], slides[index]] = [slides[index], slides[active]];
    return { deck, active: index };
  }
  function isNative(layer) {
    return (
      ["rect", "ellipse", "triangle"].includes(layer.kind) ||
      (layer.kind === "text" && !layer.mono) ||
      (layer.kind === "arrow" && layer.headStyle !== "beginner")
    );
  }
  /* 📽 What Ironmate's deck writer (page_ooxml.deck_file, Python) needs for the PPTX this page shows: the checked deck with each
     text box's measured ``lines`` (one list a paragraph, the installed font's metrics in a browser), each arrow head's ``points``
     and, for a layer that goes in as a picture, its ``png`` (base64, from imageForLayer), and the package ``shell``. */
  async function pptxRequest(input, imageForLayer) {
    const deck = validate(input);
    for (const scene of deck.slides)
      for (const l of scene.layers) {
        if (l.kind === "text" && !l.mono) l.lines = StudioCore.textLayout(l);
        else if (l.kind === "arrow" && l.headStyle !== "beginner")
          l.points = StudioCore.arrowGeometry(l.w, l.h, l.headSize, l.headPlacement).points;
        else if (!isNative(l)) {
          if (typeof imageForLayer !== "function")
            throw Error("画像化が必要なレイヤーがあります。ブラウザから書き出してください。");
          const bytes = await imageForLayer(structuredClone(l), scene);
          if (!(bytes instanceof Uint8Array) || ![137, 80, 78, 71, 13, 10, 26, 10].every((b, i) => bytes[i] === b))
            throw Error("埋め込み画像はPNGが必要です。");
          l.png = bytes.toBase64();
        }
      }
    return { deck, shell };
  }
  const bytesFromData = (uri) =>
    Uint8Array.from(atob(uri.split(",")[1]), (c) => c.charCodeAt(0));
  async function layerPng(layer, imageSource = (x) => x.src) {
    // Browser only: PNG bytes for a layer PPTX keeps as a picture (images, clocks, heatmaps, 🔰 arrows).
    // ✂️ 🌫️ A cropped or blurred image is drawn first (layerSVG), so the PPTX gets the picture the page shows.
    if (layer.kind === "image" && !layer.mono && !StudioCore.imageEffects(layer).crop && !StudioCore.imageEffects(layer).blur)
      return bytesFromData(imageSource(layer));
    const l = { ...layer, x: 0, y: 0, rotation: 0, opacity: 1 },
      scale = Math.min(2, Math.sqrt(4194304 / (l.w * l.h))),
      canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(l.w * scale));
    canvas.height = Math.max(1, Math.round(l.h * scale));
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${canvas.width}" height="${canvas.height}" viewBox="0 0 ${l.w} ${l.h}">${StudioCore.layerSVG(l, imageSource)}</svg>`;
    const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" })),
      image = new Image();
    try {
      image.src = url;
      await image.decode();
      canvas.getContext("2d").drawImage(image, 0, 0);
      const blob = await new Promise((resolve) =>
        canvas.toBlob(resolve, "image/png"),
      );
      if (!blob) throw Error("画像レイヤーを出力できませんでした。");
      return new Uint8Array(await blob.arrayBuffer());
    } finally {
      URL.revokeObjectURL(url);
    }
  }
  return { SCHEMA, LIMIT, validate, deckText, edit, isNative, pptxRequest, layerPng };
})(IronmateSlideShell);

// markdown.split_slides is the syntax contract; markdown/fixtures/contracts/slide-split.json supplies its canonical cases.
// Input limits and layout remain in openMarkdown, after this browser-independent split.
function splitMarkdownSlides(source) {
  let lines = source.split(/\r\n|[\n\v\f\r\x1c-\x1e\x85\u2028\u2029]/);
  if (lines[0]?.trimEnd() === "---") {
    const closing = lines.findIndex((line, i) => i > 0 && ["---", "..."].includes(line.trimEnd()));
    if (closing >= 0 && lines.slice(1, closing).some(line => /^[A-Za-z_][\p{L}\p{N}_ -]*:(\s|$)/u.test(line)))
      lines = lines.slice(closing + 1);
  }
  const pages = [[]], hr = /^(?:\s*[-*_]){3,}\s*$/, fencePattern = /^(\x60{3,}|~{3,})(.*)$/;
  let fence = "";
  for (const [i, line] of lines.entries()) {
    const marker = fencePattern.exec(line), code = Boolean(fence || marker), above = lines[i - 1] || "";
    if (fence) {
      if (marker && line.startsWith(fence)) fence = "";
    } else if (marker) fence = marker[1];
    const underline = line.trim().startsWith("-") && above.trim() && !hr.test(above) && !fencePattern.test(above);
    if (hr.test(line) && !code && !underline) pages.push([]);
    else pages.at(-1).push(line);
  }
  const trimLines = text => text.replace(/^\n+|\n+$/g, "");
  const texts = pages.map(page => trimLines(page.join("\n")));
  while (texts.length && !texts[0].trim()) texts.shift();
  while (texts.length && !texts.at(-1).trim()) texts.pop();
  return texts.map(content => {
    const [first, ...rest] = content.split("\n"), heading = /^(#{1,6})\s+(.*)$/.exec(first);
    return {level: heading ? heading[1].length : 0, title: heading ? heading[2].trim() : "",
      body: heading ? trimLines(rest.join("\n")) : content, content};
  });
}

/* Node: require("./ironlib/studio_model.cjs") gives .slides, .slideShell and .splitMarkdownSlides. Browser: the same as globals. */
if (typeof module === "object" && module.exports)
  module.exports = {slides: IronmateSlides, slideShell: IronmateSlideShell, splitMarkdownSlides};
else Object.assign(globalThis, {IronmateSlides, IronmateSlideShell});
