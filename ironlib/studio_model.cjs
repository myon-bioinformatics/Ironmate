/* Composition model. Optional browser canvas metrics; no network/framework dependency. */
const StudioCore = (function (root) {
  "use strict";
  const SCHEMA = "ironmate-image-studio/1";
  // Layer originals keep the existing sans/mono tokens. Each value maps to
  // the Latin and East Asian drawing faces used in native PPTX output.
  const TEXT_FONTS = new Map([
    ["sans", ["Meiryo", "Meiryo"]],
    ["mono", ["MS Gothic", "MS Gothic"]],
    ["sans-serif", ["Arial", "MS Gothic"]],
    ["serif", ["Times New Roman", "MS Mincho"]],
    ["Times New Roman", ["Times New Roman", "MS Mincho"]],
  ]);
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const escape = (x) =>
    String(x).replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&apos;",
        })[c],
    );
  const num = (v, lo, hi) =>
    typeof v === "number" && Number.isFinite(v) && v >= lo && v <= hi;
  const color = (c) =>
    typeof c === "string" && /^(#[0-9a-f]{6}|none)$/i.test(c);
  const fail = (message) => {
    throw new Error(message);
  };
  /* PSWB heatmap-color.js @ 576cd8cb84d6522422b721e56344b6287c8d0970. */
  const heatmapDefaultPalette=["#440154", "#3B528B", "#21918C", "#5EC962", "#FDE725"];
  function heatmapColor(v,lo,hi,levels=0,palette=heatmapDefaultPalette){
   if(!Array.isArray(palette)||palette.length<2||palette.length>256||
      [...palette].some(stop=>typeof stop!=="string"||stop.length!==7||!/^#[0-9a-f]{6}$/i.test(stop)))throw new TypeError("配色には2〜256個の #RRGGBB が必要です");
   if(v===null)return"none";
   if(![v,lo,hi].every(Number.isFinite)||lo>hi||!Number.isInteger(levels)||(levels!==0&&(levels<2||levels>256)))throw new TypeError("色の範囲または段階数が不正です");
   let t=hi===lo?0.5:Math.max(0,Math.min(1,(v-lo)/(hi-lo)));if(levels)t=Math.round(t*(levels-1))/(levels-1);
   const p=t*(palette.length-1),i=Math.min(palette.length-2,Math.floor(p)),a=palette[i].match(/\w\w/g).map(x=>parseInt(x,16)),b=palette[i+1].match(/\w\w/g).map(x=>parseInt(x,16));
   return"#"+a.map((x,j)=>Math.round(x+(b[j]-x)*(p-i)).toString(16).padStart(2,"0")).join("").toUpperCase()}
  /* End PSWB heatmap-color.js */
  function matrix(source) {
    let t;
    if (Array.isArray(source)) t = { z: source };
    else if (Array.isArray(source?.data)) {
      const traces = source.data.filter((t) => t?.type === "heatmap");
      if (traces.length !== 1) fail("heatmapトレースは1つにしてください");
      t = traces[0];
    } else t = source;
    const z = t?.z,
      cols = z?.[0]?.length;
    if (
      !Array.isArray(z) ||
      !cols ||
      z.length * cols > 4096 ||
      z.some((r) => !Array.isArray(r) || r.length !== cols)
    )
      fail("1〜4096セルの長方形の数値行列が必要です");
    const values = z.flat().filter((v) => v !== null);
    if (
      values.some(
        (v) =>
          !Number.isFinite(v) ||
          (Number.isInteger(v) && !Number.isSafeInteger(v)),
      )
    )
      fail("有限の数値またはnullを指定してください（巨大な整数は非対応）");
    const low = t.zmin ?? (values.length ? Math.min(...values) : 0),
      high = t.zmax ?? (values.length ? Math.max(...values) : 1);
    if (
      [low, high].some(
        (v) =>
          !Number.isFinite(v) ||
          (Number.isInteger(v) && !Number.isSafeInteger(v)),
      )
    )
      fail("色の範囲には有限の安全な数値を指定してください");
    heatmapColor(low, low, high);
    const xlabels = t.x ?? Array.from({ length: cols }, (_, i) => i),
      ylabels = t.y ?? Array.from({ length: z.length }, (_, i) => i);
    if (
      !Array.isArray(xlabels) ||
      !Array.isArray(ylabels) ||
      xlabels.length !== cols ||
      ylabels.length !== z.length
    )
      fail("軸ラベルの数が一致しません");
    return {
      z: clone(z),
      xlabels: clone(xlabels),
      ylabels: clone(ylabels),
      low,
      high,
      levels: 0,
      labels: true,
    };
  }
  function validate(scene) {
    if (
      scene?.schema !== SCHEMA ||
      !Number.isInteger(scene.width) ||
      !Number.isInteger(scene.height) ||
      !num(scene.width, 64, 4096) ||
      !num(scene.height, 64, 4096) ||
      scene.width * scene.height > 4194304 ||
      !color(scene.background) ||
      !Array.isArray(scene.layers) ||
      scene.layers.length > 100
    )
      fail("シーンの形式・サイズが不正です（最大100レイヤー、4MP）");
    const ids = new Set();
    let imageBytes = 0;
    for (const l of scene.layers) {
      if (
        !l ||
        typeof l.id !== "string" ||
        l.id.length > 100 ||
        ids.has(l.id) ||
        ![
          "rect",
          "ellipse",
          "triangle",
          "text",
          "image",
          "heatmap",
          "arrow",
          "clock",
        ].includes(l.kind)
      )
        fail("レイヤーのIDまたは種類が不正です");
      ids.add(l.id);
      for (const f of ["x", "y"])
        if (!num(l[f], -8192, 8192)) fail("位置が不正です");
      for (const f of ["w", "h"])
        if (!num(l[f], 1, 8192)) fail("サイズが不正です");
      if (!num(l.rotation, -360, 360) || !num(l.opacity, 0, 1))
        fail("角度または不透明度が不正です");
      if (l.mono !== undefined && typeof l.mono !== "boolean")
        fail("単色設定が不正です");
      if (l.mono && !color(l.fill)) fail("単色の色が不正です");
      if (l.kind === "text") {
        if (l.wrap !== undefined && typeof l.wrap !== "boolean") fail("折り返しの指定が不正です");
        if (l.bold !== undefined && typeof l.bold !== "boolean") fail("太字の指定が不正です");
        if (l.italic !== undefined && typeof l.italic !== "boolean") fail("斜体の指定が不正です");
        if (l.font !== undefined && !TEXT_FONTS.has(l.font))
          fail("フォント設定が不正です");
        if (
          typeof l.text !== "string" ||
          l.text.length > 2000 ||
          !num(l.fontSize, 4, 512) ||
          !color(l.fill)
        )
          fail("テキストが不正です");
      } else if (l.kind === "image") {
        if (
          typeof l.src !== "string" ||
          l.src.length > 12000000 ||
          !/^data:image\/png;base64,[A-Za-z0-9+/]+={0,2}$/.test(l.src)
        )
          fail("画像は埋め込みPNGが必要です");
        imageBytes += l.src.length;
        if (imageBytes > 20000000)
          fail("シーンの画像合計は20MB以下にしてください");
        if (
          !Number.isInteger(l.cell) ||
          !num(l.cell, 1, 512) ||
          !Number.isInteger(l.levels) ||
          !num(l.levels, 2, 256)
        )
          fail("モザイク設定が不正です");
        if (
          l.sampling !== undefined &&
          !["pixelated", "smooth"].includes(l.sampling)
        )
          fail("補間方式が不正です");
        imageEffects(l);
      } else if (l.kind === "heatmap") {
        matrix({
          z: l.z,
          x: l.xlabels,
          y: l.ylabels,
          zmin: l.low,
          zmax: l.high,
        });
        heatmapColor(l.low, l.low, l.high, l.levels, l.palette);
      } else if (
        !color(l.fill) ||
        !color(l.stroke) ||
        !num(l.strokeWidth, 0, 64)
      )
        fail("図形の色または線幅が不正です");
      if (l.kind === "arrow") {
        arrowGeometry(l.w, l.h, l.headSize, l.headPlacement);
        if (
          l.headStyle !== undefined &&
          !["triangle", "beginner"].includes(l.headStyle)
        )
          fail("矢羽根の形が不正です");
      }
      if (
        l.kind === "clock" &&
        (!Number.isInteger(l.hour) ||
          !num(l.hour, 0, 23) ||
          !Number.isInteger(l.minute) ||
          !num(l.minute, 0, 59))
      )
        fail("時計の時刻が不正です");
    }
    return clone(scene);
  }
  /* ✂️ 🌫️ An image layer's crop and blur, checked: {crop: {x, y, w, h} or null, blur}. `crop` is the part of the ORIGINAL the box
     shows, as fractions of it (0 ≤ x, y; 0 < w, h; x + w ≤ 1 and y + h ≤ 1, with 1e-9 of slack; absent or the whole picture: null);
     `blur` is a Gaussian standard deviation in scene px, 0 to 64 (absent or 0: none). Neither changes `src`. The order is
     crop → mosaic → blur. PySaiyanWeBoo's pswlib.studio (studio_image_effects, studio_image_svg, studio_crop_rect) gives the same answers. */
  function imageEffects(l) {
    const c = l.crop,
      b = l.blur;
    if (
      c !== undefined &&
      (c === null ||
        typeof c !== "object" ||
        Array.isArray(c) ||
        !["x", "y", "w", "h"].every((k) => num(c[k], 0, 1)) ||
        !(c.w > 0) ||
        !(c.h > 0) ||
        c.x + c.w > 1 + 1e-9 ||
        c.y + c.h > 1 + 1e-9)
    )
      fail("切り抜きの指定が不正です");
    if (b !== undefined && !num(b, 0, 64)) fail("ぼかしの指定が不正です");
    return {
      crop: c === undefined || (c.x === 0 && c.y === 0 && c.w === 1 && c.h === 1) ? null : c,
      blur: b === undefined ? 0 : b,
    };
  }
  // The crop in whole pixels of a width × height original, [x, y, w, h]: every pixel the crop touches, at least one.
  function imageCropRect(l, width, height) {
    const { crop } = imageEffects(l);
    if (!crop) return [0, 0, width, height];
    const x = Math.min(width - 1, Math.floor(crop.x * width)),
      y = Math.min(height - 1, Math.floor(crop.y * height));
    return [
      x,
      y,
      Math.max(1, Math.min(width, Math.ceil((crop.x + crop.w) * width)) - x),
      Math.max(1, Math.min(height, Math.ceil((crop.y + crop.h) * height)) - y),
    ];
  }
  function mosaicRGBA(data, width, height, cell, levels = 256) {
    if (
      !Number.isInteger(width) ||
      !Number.isInteger(height) ||
      width < 1 ||
      height < 1 ||
      width * height > 4194304 ||
      data.length !== width * height * 4 ||
      !Number.isInteger(cell) ||
      cell < 1 ||
      cell > 512 ||
      !Number.isInteger(levels) ||
      levels < 2 ||
      levels > 256
    )
      fail("モザイク入力が不正です");
    const out = new Uint8ClampedArray(data.length);
    for (let y = 0; y < height; y += cell)
      for (let x = 0; x < width; x += cell) {
        const endX = Math.min(width, x + cell),
          endY = Math.min(height, y + cell),
          sums = [0, 0, 0];
        let alpha = 0,
          count = 0;
        for (let j = y; j < endY; j++)
          for (let i = x; i < endX; i++) {
            const n = (j * width + i) * 4,
              a = data[n + 3];
            alpha += a;
            count++;
            for (let c = 0; c < 3; c++) sums[c] += data[n + c] * a;
          }
        const rgba = sums.map((s) =>
          Math.round(
            (Math.round(
              ((alpha ? Math.round(s / alpha) : 0) / 255) * (levels - 1),
            ) /
              (levels - 1)) *
              255,
          ),
        );
        rgba.push(Math.round(alpha / count));
        for (let j = y; j < endY; j++)
          for (let i = x; i < endX; i++) out.set(rgba, (j * width + i) * 4);
      }
    return out;
  }
  function arrowGeometry(w, h, head = 28, placement = "tip") {
    if (
      !num(w, 1, 8192) ||
      !num(h, 1, 8192) ||
      !num(head, 1, 512) ||
      !["tip", "middle"].includes(placement)
    )
      fail("矢印の寸法が不正です");
    const size = Math.min(head, w, h),
      cx = placement === "middle" ? w / 2 : w - size / 2;
    return {
      line: [0, h / 2, w, h / 2],
      points: [
        [cx + size / 2, h / 2],
        [cx - size / 2, h / 2 + size / 2],
        [cx - size / 2, h / 2 - size / 2],
      ],
    };
  }
  function outputSize(scene, scale = 1) {
    if (!num(scale, 0.25, 8)) fail("出力倍率は0.25〜8です");
    const width = Math.round(scene.width * scale),
      height = Math.round(scene.height * scale);
    if (width > 8192 || height > 8192 || width * height > 16777216)
      fail("出力は各辺8192px・合計16MP以下にしてください");
    return { width, height };
  }
  function pngPayload(bytes) {
    const a = Uint8Array.from(bytes),
      signature = [137, 80, 78, 71, 13, 10, 26, 10];
    if (
      a.length < 8 ||
      a.length > 32 * 1024 * 1024 ||
      signature.some((v, i) => a[i] !== v)
    )
      fail("32MiB以下のPNGが必要です");
    let base64;
    if (typeof Buffer !== "undefined")
      base64 = Buffer.from(a).toString("base64");
    else {
      let binary = "";
      for (let i = 0; i < a.length; i += 8192)
        binary += String.fromCharCode(...a.subarray(i, i + 8192));
      base64 = btoa(binary);
    }
    return {
      base64,
      dataUri: "data:image/png;base64," + base64,
      mimeType: "image/png",
      bytes: a.length,
    };
  }
  function textFont(l) {
    const font = l.font;
    if (font === "mono")
      return `${l.wrap ? "'MS Gothic', " : ""}ui-monospace, 'Noto Sans Mono', monospace`;
    if (font === "sans-serif") return "'Noto Sans JP', 'Noto Sans CJK JP', 'Hiragino Sans', sans-serif";
    if (font === "serif") return "'Noto Serif JP', 'Noto Serif CJK JP', 'Hiragino Mincho ProN', 'MS Mincho', serif";
    if (font === "Times New Roman") return "'Times New Roman', Times, 'Noto Serif CJK JP', 'Hiragino Mincho ProN', 'MS Mincho', serif";
    return "Meiryo, 'Noto Sans', 'Noto Color Emoji', sans-serif";
  }
  let textContext;
  function measureText(text, l) {
    // Node exports use conservative em estimates. Browser SVG and PPTX share
    // the actual installed font's metrics, including bold and kerning.
    if (textContext === undefined) {
      const canvas = root.document?.createElement("canvas");
      textContext = canvas?.getContext("2d") || null;
    }
    if (textContext) {
      textContext.font = `${l.italic ? "italic " : ""}${l.bold ? 700 : 400} ${l.fontSize}px ${textFont(l)}`;
      return textContext.measureText(text).width;
    }
    return Array.from(text).reduce((n, c) => n + (/^[\x20-\x7e]$/.test(c) ? 0.65 : 1), 0) * l.fontSize;
  }
  const words = new Intl.Segmenter("ja", { granularity: "word" }),
    graphemes = new Intl.Segmenter("ja", { granularity: "grapheme" });
  function textLayout(l, measure = (text) => measureText(text, l)) {
    const paragraphs = l.text.replace(/\r\n?/g, "\n").split("\n");
    return paragraphs.map((paragraph) => {
      if (!l.wrap || !paragraph) return [paragraph];
      const lines = [];
      let line = "";
      const flush = () => { lines.push(line.replace(/[ \t]+$/, "")); line = ""; };
      for (const { segment: token } of words.segment(paragraph)) {
        if (!line && lines.length && /^[ \t]+$/.test(token)) continue;
        if (measure(line + token) <= l.w) { line += token; continue; }
        // Keep ordinary words intact; split a long word/URL at grapheme
        // boundaries. A single glyph wider than the box is never compressed.
        if (line) flush();
        if (lines.length && /^[ \t]+$/.test(token)) continue;
        if (measure(token) <= l.w) { line = token; continue; }
        for (const { segment: glyph } of graphemes.segment(token)) {
          if (line && measure(line + glyph) > l.w) flush();
          line += glyph;
        }
      }
      if (line || !lines.length) lines.push(line);
      return lines;
    });
  }
  function layerSVG(l, imageSource = (x) => x.src) {
    let body = "";
    if (["rect", "ellipse", "triangle"].includes(l.kind)) {
      const attrs = `fill="${l.fill}" stroke="${l.stroke}" stroke-width="${l.strokeWidth}"`;
      if (l.kind === "rect")
        body = `<rect width="${l.w}" height="${l.h}" ${attrs}/>`;
      if (l.kind === "ellipse")
        body = `<ellipse cx="${l.w / 2}" cy="${l.h / 2}" rx="${l.w / 2}" ry="${l.h / 2}" ${attrs}/>`;
      if (l.kind === "triangle")
        body = `<polygon points="${l.w / 2},0 ${l.w},${l.h} 0,${l.h}" ${attrs}/>`;
    } else if (l.kind === "text") {
      body =
        `<text xml:space="preserve" fill="${l.fill}" font-family="${textFont(l)}" font-size="${l.fontSize}" font-weight="${l.bold ? "700" : "400"}"${l.italic ? ' font-style="italic"' : ""} dominant-baseline="text-before-edge">` +
        textLayout(l).flat()
          .map(
            (line, i) =>
              `<tspan x="0" y="${i * l.fontSize * 1.3}">${escape(line)}</tspan>`,
          )
          .join("") +
        "</text>";
    } else if (l.kind === "image") {
      // ✂️ a crop is a nested <svg viewBox> over the original drawn 1 × 1 (no pixels are rewritten); 🌫️ a blur is feGaussianBlur
      // (sRGB, its region 3 σ beyond the box) clipped to the box. A layer with neither is the plain <image> it always was.
      const { crop, blur } = imageEffects(l),
        href = escape(imageSource(l)),
        rendering = l.sampling === "smooth" ? "auto" : "pixelated";
      body = crop
        ? `<svg width="${l.w}" height="${l.h}" viewBox="${crop.x} ${crop.y} ${crop.w} ${crop.h}" preserveAspectRatio="none"><image href="${href}" width="1" height="1" preserveAspectRatio="none" image-rendering="${rendering}"/></svg>`
        : `<image href="${href}" width="${l.w}" height="${l.h}" preserveAspectRatio="none" image-rendering="${rendering}"/>`;
      if (blur) {
        const id = Array.from(l.id)
          .map((c) => c.codePointAt(0).toString(16))
          .join("-");
        body = `<defs><clipPath id="box-${id}"><rect width="${l.w}" height="${l.h}"/></clipPath><filter id="blur-${id}" filterUnits="userSpaceOnUse" x="${-3 * blur}" y="${-3 * blur}" width="${l.w + 6 * blur}" height="${l.h + 6 * blur}" color-interpolation-filters="sRGB"><feGaussianBlur stdDeviation="${blur}"/></filter></defs><g clip-path="url(#box-${id})"><g filter="url(#blur-${id})">${body}</g></g>`;
      }
    } else if (l.kind === "arrow") {
      const g = arrowGeometry(l.w, l.h, l.headSize, l.headPlacement);
      body = `<line x1="${g.line[0]}" y1="${g.line[1]}" x2="${g.line[2]}" y2="${g.line[3]}" stroke="${l.stroke}" stroke-width="${l.strokeWidth}"/>`;
      if (l.headStyle === "beginner") {
        const size = Math.min(l.headSize ?? 28, l.w, l.h),
          x = g.points[0][0] - size,
          y = l.h / 2 - size / 2;
        // The emoji points down; rotate -90 degrees to point along +x.
        // Alpha masking removes the font's embedded yellow/green colors.
        const id =
          "head-" +
          Array.from(l.id)
            .map((c) => c.codePointAt(0).toString(16))
            .join("-");
        body += `<svg x="${x}" y="${y}" width="${size}" height="${size}" viewBox="0 0 100 100"><defs><mask id="${id}" mask-type="alpha" maskUnits="userSpaceOnUse" x="0" y="0" width="100" height="100"><text x="50" y="50" text-anchor="middle" dominant-baseline="central" font-family="'Noto Color Emoji', 'Segoe UI Emoji', 'Apple Color Emoji', sans-serif" font-size="90" transform="rotate(-90 50 50)">🔰</text></mask></defs><rect width="100" height="100" fill="#000000" mask="url(#${id})"/></svg>`;
      } else
        body += `<polygon points="${g.points.map((p) => p.join(",")).join(" ")}" fill="${l.stroke}"/>`;
    } else if (l.kind === "clock") {
      const cx = l.w / 2,
        cy = l.h / 2,
        r = Math.max(0.1, Math.min(l.w, l.h) / 2 - l.strokeWidth),
        ink = l.stroke;
      const point = (a, k) => [
        cx + Math.sin(a) * r * k,
        cy - Math.cos(a) * r * k,
      ];
      const line = (p, q, width) =>
        `<line x1="${p[0]}" y1="${p[1]}" x2="${q[0]}" y2="${q[1]}" stroke="${ink}" stroke-width="${width}"/>`;
      body = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${l.fill}" stroke="${ink}" stroke-width="${l.strokeWidth}"/>`;
      for (let i = 0; i < 12; i++)
        body += line(
          point((i * Math.PI) / 6, 0.85),
          point((i * Math.PI) / 6, 0.96),
          l.strokeWidth,
        );
      body +=
        line(
          [cx, cy],
          point((((l.hour % 12) + l.minute / 60) * Math.PI) / 6, 0.52),
          l.strokeWidth * 1.5,
        ) +
        line([cx, cy], point((l.minute * Math.PI) / 30, 0.76), l.strokeWidth);
    } else if (l.kind === "heatmap") {
      const left = 90,
        top = 28,
        right = 24,
        bottom = 56,
        cw = Math.max(1, l.w - left - right) / l.z[0].length,
        ch = Math.max(1, l.h - top - bottom) / l.z.length,
        xl = l.xlabels ?? null,
        yl = l.ylabels ?? null;
      for (let y = 0; y < l.z.length; y++) {
        for (let x = 0; x < l.z[y].length; x++) {
          // A heatmap without xlabels or ylabels draws no label on that axis; a cell's title names only the labels there are.
          const v = l.z[y][x],
            where = [...(yl ? [String(yl[y])] : []), ...(xl ? [String(xl[x])] : [])],
            title = (where.length ? where.join(" / ") + ": " : "") + (v === null ? "欠測" : v);
          body += `<rect x="${left + x * cw}" y="${top + y * ch}" width="${cw}" height="${ch}" fill="${heatmapColor(v, l.low, l.high, l.levels, l.palette)}"><title>${escape(title)}</title></rect>`;
          if (l.labels && cw >= 35 && ch >= 24 && v !== null)
            body += `<text x="${left + (x + 0.5) * cw}" y="${top + (y + 0.5) * ch}" text-anchor="middle" dominant-baseline="central" font-family="Meiryo,sans-serif" font-size="12" fill="#111827" stroke="#FFFFFF" stroke-width="2" paint-order="stroke">${escape(v)}</text>`;
        }
        if (yl)
          body += `<text x="${left - 10}" y="${top + (y + 0.5) * ch}" text-anchor="end" dominant-baseline="central" font-family="Meiryo,sans-serif" font-size="12">${escape(yl[y])}</text>`;
      }
      for (let x = 0; xl && x < l.z[0].length; x++)
        body += `<text x="${left + (x + 0.5) * cw}" y="${l.h - bottom + 20}" text-anchor="middle" font-family="Meiryo,sans-serif" font-size="12">${escape(xl[x])}</text>`;
      body += `<text x="${left}" y="${l.h - 5}" font-family="Meiryo,sans-serif" font-size="12">${escape(l.low)} → ${escape(l.high)} ・ ${l.levels ? l.levels + "段階" : "連続色"} ・ 欠測は透明</text>`;
    }
    if (l.mono && ["text", "image"].includes(l.kind)) {
      const id =
        "ink-" +
        Array.from(l.id)
          .map((c) => c.codePointAt(0).toString(16))
          .join("-");
      body = `<defs><mask id="${id}" mask-type="alpha" maskUnits="userSpaceOnUse" x="0" y="0" width="${l.w}" height="${l.h}">${body}</mask></defs><rect width="${l.w}" height="${l.h}" fill="${l.fill}" mask="url(#${id})"/>`;
    }
    return `<g data-layer="${escape(l.id)}" transform="translate(${l.x} ${l.y}) rotate(${l.rotation} ${l.w / 2} ${l.h / 2})" opacity="${l.opacity}">${body}</g>`;
  }
  function svg(scene, imageSource, scale = 1) {
    validate(scene);
    const size = outputSize(scene, scale);
    return `<svg xmlns="http://www.w3.org/2000/svg" width="${size.width}" height="${size.height}" viewBox="0 0 ${scene.width} ${scene.height}"><rect width="${scene.width}" height="${scene.height}" fill="${scene.background}"/>${scene.layers.map((l) => layerSVG(l, imageSource)).join("")}</svg>`;
  }
  // 🖼️ PNG / JPEG / WebP by their first bytes (what a file says it is does not decide)
  function imageType(bytes) {
    if ([137, 80, 78, 71, 13, 10, 26, 10].every((v, i) => bytes[i] === v)) return "image/png";
    if (bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255) return "image/jpeg";
    if (bytes.length >= 12 && [82, 73, 70, 70].every((v, i) => bytes[i] === v) && [87, 69, 66, 80].every((v, i) => bytes[i + 8] === v))
      return "image/webp";
    return null;
  }
  // 🖼️ The one way an image comes in, on every studio page (📥 画像 カメラ クリップボード, a drop, the shelf, the Tools page): a
  // PNG / JPEG / WebP of at most 32 MiB whose bytes match its declared type, as a PNG shrunk to 4 MP and to `longest` px on its long
  // side (a phone's photo fits; nothing is refused for its size in pixels).
  async function picture(file, longest = Infinity, signal) {
    signal?.throwIfAborted();
    if (!file.size || file.size > 33554432) fail("画像は32MiB以下にしてください");
    const type = imageType(new Uint8Array(await file.slice(0, 12).arrayBuffer()));
    if (!type || (file.type && file.type.toLowerCase() !== type)) fail("画像形式またはMIME宣言が実データと一致しません");
    const url = URL.createObjectURL(file),
      img = new Image();
    const abort = () => {
      img.removeAttribute("src");
      URL.revokeObjectURL(url);
    };
    try {
      signal?.addEventListener("abort", abort, {once: true});
      img.src = url;
      await img.decode();
      signal?.throwIfAborted();
    } finally {
      signal?.removeEventListener("abort", abort);
      if (!signal?.aborted) URL.revokeObjectURL(url);
    }
    const w = img.naturalWidth,
      h = img.naturalHeight;
    const k = Math.min(1, longest / Math.max(w, h), Math.sqrt(4194304 / (w * h))),
      canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.floor(w * k)); // floor: rounding never takes it past 4 MP
    canvas.height = Math.max(1, Math.floor(h * k));
    canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
    return { canvas, type, src: canvas.toDataURL("image/png"), w: canvas.width, h: canvas.height };
  }
  // 📋 Image text: a data URI or raw Base64 of a PNG / JPEG / WebP of at most `maxBytes`, as { bytes, mime } (the clipboard, the shelf)
  function imageText(text, maxBytes = 32 * 1024 * 1024) {
    let value = text.replace(/^\uFEFF/, "").trim();
    const header = /^data:([a-z0-9.+-]+\/[a-z0-9.+-]+)?(?:;[a-z0-9.+-]+=[a-z0-9.+-]+)*;base64,/i.exec(value);
    let mime = null;
    if (header) {
      mime = header[1]?.toLowerCase() || null;
      if (mime === "image/jpg") mime = "image/jpeg";
      value = value.slice(header[0].length);
    } else if (/^data:/i.test(value)) throw new Error("data URIが不正です");
    if (mime && !["image/png", "image/jpeg", "image/webp"].includes(mime))
      throw new Error("対応していない画像MIMEです");
    const compact = value.replace(/\s+/g, "");
    if (!compact || compact.length > 4 * Math.ceil(maxBytes / 3)
        || compact.length % 4 || !/^[A-Za-z0-9+/]*={0,2}$/.test(compact))
      throw new Error("Base64形式または容量が不正です");
    const size = compact.length / 4 * 3 - (compact.endsWith("==") ? 2 : compact.endsWith("=") ? 1 : 0);
    if (size > maxBytes) throw new Error("画像は残り容量以下にしてください");
    const binary = atob(compact);
    const bytes = Uint8Array.from(binary, c => c.charCodeAt(0));
    if (btoa(binary) !== compact)
      throw new Error("Base64のパディングまたは容量が不正です");
    const actual = imageType(bytes);
    if (!actual || (mime && mime !== actual))
      throw new Error("画像形式またはMIME宣言が実データと一致しません");
    return { bytes, mime: actual };
  }
  function rawImageText(text) {
    // Bound the amount decoded regardless of the original clipboard size.
    let prefix = "";
    for (const char of text) {
      if (!/\s/.test(char)) prefix += char;
      if (prefix.length === 16) break;
    }
    if (prefix.startsWith("iVBORw0KGg") || prefix.startsWith("/9j/")) return true;
    try { return !!imageType(Uint8Array.from(atob(prefix), c => c.charCodeAt(0))); }
    catch { return false; }
  }
  function clipboardError(code, message, cause) {
    return Object.assign(new Error(message), { code, cause });
  }
  function clipboardImageText(text) {
    const value = text.replace(/^\uFEFF/, "").trim();
    const explicit = /^data:image(?:\/|[;,]|$)/i.test(value);
    // Once text has an image signature, a malformed decode must not fall back
    // to a different binary clipboard image.
    const rawImage = rawImageText(value);
    try {
      const payload = imageText(value);
      if (imageType(payload.bytes)) return payload;
      if (explicit) throw new Error("PNG・JPEG・WebP画像ではありません");
    } catch (e) {
      if (explicit || rawImage)
        throw clipboardError("clipboard-invalid-image", "クリップボードの画像テキストが不正です: " + e.message, e);
    }
    return null; // Ordinary text, even if it happens to be valid Base64.
  }
  // 📥 クリップボード: image text (Base64 / data URI) first, then an image; take(bytes, mime, name) brings it in, and when it fails
  // on one image the clipboard's next one is tried. Errors carry a code: clipboard-unsupported / -denied / -invalid-image /
  // -read-failed / -no-image.
  async function clipboardImage(take, clipboard = root.navigator?.clipboard) {
    if (!clipboard || (typeof clipboard.readText !== "function" && typeof clipboard.read !== "function"))
      throw clipboardError("clipboard-unsupported", "このブラウザにはクリップボード読取APIがありません。ファイル選択またはBase64入力を利用してください");
    const failures = [];
    if (typeof clipboard.readText === "function") {
      let text = "";
      try { text = await clipboard.readText(); }
      catch (e) { failures.push(e); }
      const payload = clipboardImageText(text);
      if (payload) {
        // Explicit/recognized image text wins over a possibly stale binary image.
        // Validation/decode failures must not silently import different content.
        try { return await take(payload.bytes, payload.mime, "クリップボードBase64"); }
        catch (e) { throw clipboardError("clipboard-invalid-image", e.message, e); }
      }
    }
    if (typeof clipboard.read === "function") {
      let items = [];
      try { items = await clipboard.read(); }
      catch (e) { failures.push(e); }
      for (const item of items) {
        for (const type of item.types.filter(t => ["image/png", "image/jpeg", "image/webp"].includes(t))) {
          try {
            const blob = await item.getType(type);
            if (blob.size > 32 * 1024 * 1024) throw new Error("画像は32MiB以下にしてください");
            return await take(new Uint8Array(await blob.arrayBuffer()), type, "クリップボード画像");
          } catch (e) {
            // Other representations/items may still contain a usable image.
            failures.push(e.name === "NotAllowedError" || e.name === "SecurityError" || e.name === "NotSupportedError"
              ? e : clipboardError("clipboard-invalid-image", e.message, e));
          }
        }
      }
    }
    const denied = failures.find(e => ["NotAllowedError", "SecurityError"].includes(e.name));
    if (denied)
      throw clipboardError("clipboard-denied", "クリップボードの読み取りが許可されていません。権限を確認するか、ファイル選択またはBase64入力を利用してください", denied);
    const invalid = failures.find(e => e.code === "clipboard-invalid-image");
    if (invalid) throw invalid;
    if (failures.length) {
      const unsupported = failures.every(e => e.name === "NotSupportedError");
      throw clipboardError(unsupported ? "clipboard-unsupported" : "clipboard-read-failed",
        unsupported ? "このブラウザではクリップボードの読み取りに対応していません" : "クリップボードの取得に失敗しました。再試行するかファイル選択を利用してください", failures[0]);
    }
    throw clipboardError("clipboard-no-image", "クリップボードにPNG・JPEG・WebP画像または画像Base64テキストがありません");
  }
  // ✂️ With `crop`, the mosaic is made inside the crop's pixels: its blocks start at the crop's corner, the rest is left as it is, unseen.
  function mosaicSource(img, cell, levels, crop) {
    const canvas = Object.assign(document.createElement("canvas"), { width: img.naturalWidth, height: img.naturalHeight });
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(img, 0, 0);
    const [x, y, w, h] = imageCropRect({ crop: crop ?? undefined }, canvas.width, canvas.height),
      data = ctx.getImageData(x, y, w, h);
    data.data.set(mosaicRGBA(data.data, w, h, cell, levels));
    ctx.putImageData(data, x, y);
    return canvas.toDataURL("image/png");
  }
  async function scenePng(doc, imageSource, scale = 1) {
    const size = outputSize(doc, scale);
    const source = svg(doc, imageSource, scale),
      url = URL.createObjectURL(new Blob([source], { type: "image/svg+xml" }));
    try {
      const img = new Image();
      await new Promise((resolve, reject) => {
        img.onload = resolve;
        img.onerror = () => reject(new Error("SVGの画像化に失敗しました"));
        img.src = url;
      });
      const canvas = document.createElement("canvas");
      canvas.width = size.width;
      canvas.height = size.height;
      canvas.getContext("2d").drawImage(img, 0, 0);
      return await new Promise((resolve, reject) =>
        canvas.toBlob(
          (b) => (b ? resolve(b) : reject(new Error("PNG出力に失敗しました"))),
          "image/png",
        ),
      );
    } finally {
      URL.revokeObjectURL(url);
    }
  }
  const api = {
    scenePng,
    mosaicSource,
    SCHEMA,
    clone,
    escape,
    heatmapColor,
    matrix, // 🌡️ the heatmap parity test (Python ⇄ JS) reads it
    validate,
    mosaicRGBA,
    imageEffects,
    imageCropRect,
    arrowGeometry,
    pngPayload,
    textTypefaces: (l) => TEXT_FONTS.get(l.font) ?? TEXT_FONTS.get("sans"),
    textLayout,
    layerSVG,
    svg,
    picture,
    imageType,
    imageText,
    rawImageText,
    clipboardImage,
  };
  return api;
})(typeof globalThis !== "undefined" ? globalThis : this);

const IronmateSlideShell = typeof module === "object" && module.exports
  ? require("./slide_shell.json") : JSON.parse(document.getElementById("workbench-shell").textContent);


/* The deck (check, JSON, template, page operations) and what the page measures for its PPTX (pptxRequest); the PPTX itself is
   written in Python by page_ooxml.deck_file into the PptxGenJS-generated package shell Ironmate supplies. */
const IronmateSlides = (function (root) {
  "use strict";
  const C = StudioCore;
  const shell = IronmateSlideShell;
  /* PSWB slide-deck.js @ 576cd8cb84d6522422b721e56344b6287c8d0970. */
  /* web-ui slide-deck: several scenes of the image studio as one deck (checked, kept as JSON, pages added, copied, deleted and moved) and measured for a PPTX that page_ooxml.deck_file writes: text, rectangles, ellipses, triangles and arrows stay editable, anything else is a picture. slideDeck(core, shell): core is js/imagestudio.js (or the same functions), shell the empty package the slides go into (part name to text). pysaiyanweboo.py (slide_deck_*) is the reference; this must agree. */
  function slideDeck(C, shell) {
    const SCHEMA = "ironmate-slide-deck/1",
      LIMIT = 32 * 1024 * 1024;
    const encoder = new TextEncoder(),
      clone = C.clone;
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
        const checked = C.validate(scene);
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
    function parse(text) {
      if (typeof text !== "string" || encoder.encode(text).length > LIMIT)
        throw Error("全スライドJSONは32MiB以下です。");
      return validate(JSON.parse(text));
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
            ? { schema: C.SCHEMA, width: slides[0].width, height: slides[0].height, background: "#FFFFFF", layers: [] }
            : clone(slides[active]),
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
    function template(
      width = 1280,
      height = 720,
      title = "スライドのタイトル",
      body = "ここに本文を入力します。",
    ) {
      const text = (id, value, x, y, w, h, size, bold) => ({
        id,
        kind: "text",
        name: id,
        x,
        y,
        w,
        h,
        rotation: 0,
        opacity: 1,
        text: value,
        fill: "#000000",
        fontSize: Math.max(4, size),
        font: "sans",
        mono: false,
        bold,
        wrap: true,
      });
      return C.validate({
        schema: C.SCHEMA,
        width,
        height,
        background: "#FFFFFF",
        layers: [
          text(
            "title",
            title,
            width * 0.075,
            height * 0.08,
            width * 0.85,
            height * 0.16,
            width * 0.045,
            true,
          ),
          text(
            "body",
            body,
            width * 0.075,
            height * 0.3,
            width * 0.85,
            height * 0.55,
            width * 0.027,
            false,
          ),
        ],
      });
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
          if (l.kind === "text" && !l.mono) l.lines = C.textLayout(l);
          else if (l.kind === "arrow" && l.headStyle !== "beginner")
            l.points = C.arrowGeometry(l.w, l.h, l.headSize, l.headPlacement).points;
          else if (!isNative(l)) {
            if (typeof imageForLayer !== "function")
              throw Error("画像化が必要なレイヤーがあります。ブラウザから書き出してください。");
            const bytes = await imageForLayer(clone(l), scene);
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
      if (layer.kind === "image" && !layer.mono && !C.imageEffects(layer).crop && !C.imageEffects(layer).blur)
        return bytesFromData(imageSource(layer));
      const l = { ...layer, x: 0, y: 0, rotation: 0, opacity: 1 },
        scale = Math.min(2, Math.sqrt(4194304 / (l.w * l.h))),
        canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(l.w * scale));
      canvas.height = Math.max(1, Math.round(l.h * scale));
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${canvas.width}" height="${canvas.height}" viewBox="0 0 ${l.w} ${l.h}">${C.layerSVG(l, imageSource)}</svg>`;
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
    return { SCHEMA, LIMIT, validate, deckText, parse, template, edit, isNative, pptxRequest, layerPng };
  }
  /* End PSWB slide-deck.js */
  const api = slideDeck(C, shell); // 📽️ the writer too: the same bytes this file used to write itself
  return api;
})(globalThis);

// markdown.split_slides is the syntax contract; tests/fixtures/markdown-slide-split.json supplies shared cases.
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

/* Node: require("./ironlib/studio_model.cjs") is the scene model, with .slides and .slideShell beside it.
   Browser: the same objects as globals, then each page's UI below runs only on the page that names it in data-page. */
if (typeof module === "object" && module.exports)
  module.exports = Object.assign({}, StudioCore, {slides: IronmateSlides, slideShell: IronmateSlideShell, splitMarkdownSlides});
else Object.assign(globalThis, {StudioCore, IronmateSlides, IronmateSlideShell});
