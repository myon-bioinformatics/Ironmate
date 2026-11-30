function bindPixelEditor({ root, catalog, gridTools: C, save, pngPayload, status }) {
  const $ = id => root.querySelector("#" + id);
  let grid, previous = null;
  const action = (id, fn) => $(id).addEventListener("click", () =>
    Promise.resolve().then(fn).catch(error => status(error.message, true))
  );
  const choose = (id, items) => {
    $(id).replaceChildren(
      ...items.map(([value, text]) => new Option(text, value)),
    );
  };
  choose(
    "mask",
    catalog.masks.map((x) => [
      x,
      {
        triangle: "三角",
        diamond: "ひし形",
        cloud: "雲",
        circle: "丸",
        rock: "岩",
      }[x],
    ]),
  );
  $("mask").value = "cloud";
  choose(
    "size",
    catalog.sizes.map((x) => [x, `${x} × ${x}`]),
  );
  $("size").value = 32;
  choose(
    "effect",
    catalog.effects.map((x) => [
      x,
      {
        normal: "通常",
        shadow: "影",
        highlight: "ハイライト",
        outline: "輪郭",
      }[x],
    ]),
  );
  choose(
    "palette",
    Object.keys(catalog.palettes).map((x) => [
      x,
      `${x} / ${catalog.labels[x]}`,
    ]),
  );
  function draw() {
    const canvas = $("grid");
    canvas.width = grid.width;
    canvas.height = grid.height;
    const ctx = canvas.getContext("2d"),
      data = ctx.createImageData(grid.width, grid.height);
    grid.pixels.forEach((row, y) =>
      row.forEach((i, x) => {
        const color = grid.colors[i];
        for (let k = 0; k < 4; k++)
          data.data[(y * grid.width + x) * 4 + k] = parseInt(
            color.slice(1 + k * 2, 3 + k * 2),
            16,
          );
      }),
    );
    ctx.putImageData(data, 0, 0);
    // CSS scales the canvas; the backing pixels remain the original grid.
    $("width").value = grid.width;
    $("height").value = grid.height;
    $("grid-info").textContent =
      `${grid.width} × ${grid.height} cells · ${grid.colors.length} colors`;
    choose(
      "ink",
      grid.colors.map((c, i) => [i, `${i} / ${c}`]),
    );
    $("ink").value = Math.min(1, grid.colors.length - 1);
    $("base64-output").value = "";
  }
  function update(value) {
    const next = C.canonical(value);
    previous = grid;
    grid = next;
    draw();
  }
  function generate() {
    const mask = $("mask").value,
      effect = $("effect").value,
      size = Number($("size").value),
      palette = $("palette").value;
    const rows = catalog.grids[`${mask}/${effect}/${size}`];
    update({
      schema: "ironmate-pixel-grid/1",
      mask,
      effect,
      palette,
      width: size,
      height: size,
      colors: catalog.palettes[palette],
      pixels: rows.map((r) => Array.from(r, Number)),
      resampling: "procedural_mask",
    });
    status(
      "Python版のプリセットから生成しました。クリックで色番号を編集できます。",
    );
  }
  async function png() {
    const scale = Number($("scale").value),
      g = C.canonical(grid),
      width = g.width * scale,
      height = g.height * scale;
    // Direct RGBA encoding preserves hidden RGB in transparent cells, unlike Canvas exports.
    if (!globalThis.CompressionStream)
      throw Error(
        "PNG出力にはCompressionStream対応ブラウザが必要です。JSON / SVG保存を利用できます。",
      );
    const bytes = new Uint8Array(height * (1 + 4 * width));
    for (let y = 0; y < height; y++)
      for (let x = 0; x < width; x++) {
        const color =
          g.colors[g.pixels[Math.floor(y / scale)][Math.floor(x / scale)]];
        for (let k = 0; k < 4; k++)
          bytes[y * (width * 4 + 1) + 1 + x * 4 + k] = parseInt(
            color.slice(1 + 2 * k, 3 + 2 * k),
            16,
          );
      }
    const compressed = await new Response(
      new Blob([bytes]).stream().pipeThrough(new CompressionStream("deflate")),
    ).arrayBuffer();
    const ihdr = new Uint8Array(13),
      view = new DataView(ihdr.buffer);
    view.setUint32(0, width);
    view.setUint32(4, height);
    ihdr[8] = 8;
    ihdr[9] = 6;
    const metadata =
      "ironmate\0" +
      JSON.stringify(C.pngHeader(g)).replace(
        /[\u007f-\uffff]/g,
        (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"),
      );
    return new Blob(
      [
        new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]),
        C.pngChunk("IHDR", ihdr),
        C.pngChunk("tEXt", new TextEncoder().encode(metadata)),
        C.pngChunk("IDAT", new Uint8Array(compressed)),
        C.pngChunk("IEND", new Uint8Array()),
      ],
      { type: "image/png" },
    );
  }
  action("generate", generate);
  action("resize", () => {
    update(C.resize(grid, Number($("width").value), Number($("height").value)));
    status("最近傍でサイズ変更しました。縮小は不可逆です。");
  });
  action("recolor", () => {
    if (grid.colors.length > 5)
      throw Error("配色IDの置換は5役割までのグリッドに対応します。");
    update({
      ...grid,
      palette: $("palette").value,
      colors: catalog.palettes[$("palette").value],
    });
    status("色番号を保持して配色を変更しました。");
  });
  action("undo-grid", () => {
    if (previous) {
      [grid, previous] = [previous, grid];
      draw();
      status("ひとつ前の状態に戻しました。");
    }
  });
  action("grid-json", () =>
    save("ironmate-grid.json", JSON.stringify(grid, null, 2), "application/json"),
  );
  action("grid-svg", () =>
    save("ironmate-grid.svg", C.svg(grid, Number($("scale").value)), "image/svg+xml"),
  );
  action("grid-png", async () =>
    save("ironmate-grid.png", await png(), "image/png"),
  );
  action("grid-base64", async () => {
    const blob = await png(),
      bytes = new Uint8Array(await blob.arrayBuffer());
    $("base64-output").value = pngPayload(bytes).dataUri;
    status(
      `PNG ${blob.size.toLocaleString()} bytes / data URI ${C.base64Length(blob.size, true).toLocaleString()}文字。選択してコピーできます。`,
    );
  });
  $("grid").addEventListener("click", (e) => {
    const bounds = e.currentTarget.getBoundingClientRect(),
      x = Math.min(
        grid.width - 1,
        Math.floor(((e.clientX - bounds.left) * grid.width) / bounds.width),
      ),
      y = Math.min(
        grid.height - 1,
        Math.floor(((e.clientY - bounds.top) * grid.height) / bounds.height),
      ),
      ink = $("ink").value;
    const next = C.canonical(grid);
    next.pixels[y][x] = Number(ink);
    next.resampling = "edited";
    update(next);
    $("ink").value = ink;
    status("セルを編集しました。");
  });
  $("grid-file").addEventListener("change", async (e) => {
    try {
      const file = e.target.files[0];
      if (!file) return;
      if (file.size > 4 * 1024 * 1024) throw Error("JSONは4MiB以下です。");
      update(JSON.parse(await file.text()));
      status("グリッドJSONを読み込みました。");
    } catch (err) {
      status(err.message, true);
    } finally {
      e.target.value = "";
    }
  });
  generate();
  return { get grid() { return C.canonical(grid); }, png };
}

function buildIronmateCatalog() {
  const [rows, catalog] = JSON.parse(document.getElementById("workbench-presets").textContent);
  for (const key of Object.keys(catalog.grids)) {
    catalog.grids[key] = catalog.grids[key].map(index => rows[index]);
  }
  return catalog;
}
function save(name, data, type) {
  const url = URL.createObjectURL(data instanceof Blob ? data : new Blob([data], { type })),
    a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
/* ▦ the dot-art editor (the editor's page) and the Tools page (data-page~="tools"): browser only. */
if (typeof document !== "undefined" && (document.getElementById("pixel-editor") || document.getElementById("digest"))) (function () {
"use strict";
  const $ = (id) => document.getElementById(id);
  const C = IronmateTools;
  const status = (text, error = false) => {
    const output = $("pixel-status") || $("message");
    output.textContent = text;
    output.dataset.error = error;
  };
  const action = (id, fn) =>
    $(id).addEventListener("click", () =>
      Promise.resolve()
        .then(fn)
        .catch((e) => status(e.message, true)),
    );
  const { picture } = StudioCore;
  const editor = $("pixel-editor");
  if (editor) {
    editor.addEventListener("toggle", function start() {
      if (!editor.open) return;
      editor.removeEventListener("toggle", start);
      const workbench = bindPixelEditor({
        root: $("pixels"), catalog: buildIronmateCatalog(), gridTools: C, save,
        pngPayload: StudioCore.pngPayload, status,
      });
      window.IronmateWorkbench = workbench;
      action("place-grid", async () => {
        const art = new File([await workbench.png()], "ドット絵.png", { type: "image/png" });
        if (await window.IronmateSlideStudio.act("pixels", art)) editor.open = false; // ▦ → this page, crisp
      });
    });
    return;
  }
  let images = [];
  let imageGeneration = 0;
  let imageLoad;
  $("images-cancel").onclick = () => imageLoad?.cancel();
  window.addEventListener("pagehide", () => imageLoad?.cancel());
  $("images").addEventListener("change", async (e) => {
    const files = Array.from(e.target.files);
    if (!files.length) return;
    e.target.value = "";
    const generation = ++imageGeneration;
    imageLoad?.cancel();
    $("images-cancel").hidden = true;
    $("digest-png").disabled = true;
    $("digest-html").disabled = true;
    try {
      if (
        files.length > 20 ||
        files.some((f) => f.size > 8 * 1024 * 1024) ||
        files.reduce((s, f) => s + f.size, 0) > 32 * 1024 * 1024
      )
        throw Error("画像は20枚、1枚8MiB、合計32MiB以下です。");
      const {startTask} = await import(new URL("./async-task.js", document.baseURI));
      if (generation !== imageGeneration) return;
      imageLoad = startTask(async signal => {
        const thumbnails = [];
        for (const file of files) {
          signal.throwIfAborted();
          const {src, canvas} = await picture(file, 512, signal); // checks the type from the bytes
          thumbnails.push({name: file.name, src, canvas});
        }
        return thumbnails;
      }, {timeoutMs: 30000});
      $("images-cancel").hidden = false;
      const next = await imageLoad.promise;
      if (generation !== imageGeneration) return;
      images = next;
      $("image-list").replaceChildren(
        ...images.map((item) => {
          const figure = document.createElement("figure"),
            image = new Image(),
            caption = document.createElement("figcaption");
          image.src = item.src;
          image.alt = item.name;
          caption.textContent = item.name;
          figure.append(image, caption);
          return figure;
        }),
      );
      status(
        `${images.length}枚を読み込みました。表示用サムネイルに縮小しています。`,
      );
    } catch (err) {
      if (generation === imageGeneration) {
        if (err.name === "AbortError") status("画像の読み込みを中止しました。");
        else if (err.name === "TimeoutError") status("画像の読み込みがタイムアウトしました。", true);
        else status(err.message, true);
      }
    } finally {
      if (generation === imageGeneration) {
        imageLoad = undefined;
        $("images-cancel").hidden = true;
        $("digest-png").disabled = !images.length;
        $("digest-html").disabled = !images.length;
      }
    }
  });
  action("digest-png", async () => {
    const columns = Number($("columns").value),
      canvas = document.createElement("canvas");
    canvas.width = columns * 288;
    canvas.height = Math.ceil(images.length / columns) * 260;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#f2f6f3";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.font = "14px sans-serif";
    images.forEach((item, i) => {
      const x = (i % columns) * 288,
        y = Math.floor(i / columns) * 260,
        ratio = Math.min(256 / item.canvas.width, 210 / item.canvas.height);
      ctx.drawImage(
        item.canvas,
        x + 16 + (256 - item.canvas.width * ratio) / 2,
        y + 12 + (210 - item.canvas.height * ratio) / 2,
        item.canvas.width * ratio,
        item.canvas.height * ratio,
      );
      ctx.fillStyle = "#183d42";
      ctx.fillText(item.name, x + 16, y + 244, 256);
    });
    const blob = await new Promise((resolve) =>
      canvas.toBlob(resolve, "image/png"),
    );
    if (!blob) throw Error("一覧PNGを生成できませんでした。");
    save("ironmate-digest.png", blob, "image/png");
  });
  action("digest-html", () => {
    const columns = Number($("columns").value),
      html = `<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'"><title>Ironmate Image Digest</title><style>body{font:14px system-ui;background:#f2f6f3;color:#183d42;margin:24px}.grid{display:grid;grid-template-columns:repeat(${columns},minmax(0,1fr));gap:16px}figure{margin:0;padding:16px;background:white;overflow-wrap:anywhere}img{width:100%;height:210px;object-fit:contain}@media(max-width:600px){.grid{grid-template-columns:1fr}}</style><h1>Ironmate Image Digest</h1><div class="grid">${images.map((i) => `<figure><img src="${i.src}" alt="${C.esc(i.name)}"><figcaption>${C.esc(i.name)}</figcaption></figure>`).join("")}</div></html>`;
    save("ironmate-digest.html", html, "text/html");
  });
})();


/* ⬇️ pysaiyanweboo */
(() => {
/* A rotary dial over a range input (dial_html): drag around its centre, turn the wheel, or use the range's own keys. Value and events stay the input's. */
function dialAngle(value,min,max){const span=max-min;const t=span>0?(Number(value)-min)/span:0;return -135+270*Math.min(1,Math.max(0,t))}
function dialValue(angle,min,max,step){const t=(Math.min(135,Math.max(-135,angle))+135)/270,raw=min+t*(max-min),s=step>0?step:1;
 const v=min+Math.round((raw-min)/s)*s;return Math.min(max,Math.max(min,Number(v.toFixed(6))))}
function bindDial(root=document){
 for(const dial of root.querySelectorAll("[data-ui-dial]")){const input=dial.querySelector('input[type="range"]');if(!input||dial.dataset.uiDialBound)continue;dial.dataset.uiDialBound="";
  const num=k=>Number(input[k])||0,paint=()=>dial.style.setProperty("--ui-dial-angle",dialAngle(input.value,num("min"),num("max"))+"deg");
  const turn=(x,y)=>{const r=dial.getBoundingClientRect(),a=Math.atan2(x-(r.left+r.width/2),(r.top+r.height/2)-y)*180/Math.PI;
   const v=dialValue(a,num("min"),num("max"),Number(input.step)||0);if(String(v)===input.value)return;input.value=v;input.dispatchEvent(new Event("input",{bubbles:true}));input.dispatchEvent(new Event("change",{bubbles:true}))};
  dial.addEventListener("pointerdown",e=>{if(e.button)return;e.preventDefault();dial.setPointerCapture(e.pointerId);dial.dataset.uiDialDrag="";input.focus({preventScroll:true});turn(e.clientX,e.clientY)});
  dial.addEventListener("pointermove",e=>{if("uiDialDrag"in dial.dataset)turn(e.clientX,e.clientY)});
  for(const t of["pointerup","pointercancel","lostpointercapture"])dial.addEventListener(t,()=>{delete dial.dataset.uiDialDrag});
  dial.addEventListener("wheel",e=>{e.preventDefault();e.deltaY<0?input.stepUp():input.stepDown();input.dispatchEvent(new Event("input",{bubbles:true}));input.dispatchEvent(new Event("change",{bubbles:true}))},{passive:false});
  input.addEventListener("input",paint);paint()}}
if(typeof document!=="undefined")bindDial();
/* 🧭 Page controls (pager_html): every variant is in the markup and the stylesheet shows one, so data-ui-pager switches it with no reload.
 pagerIndex takes pager_index's steps; a change sends ui-pager {index, count}; pagerSet(el, index, count) follows a change the page made itself. */
function pagerIndex(index,count,action,wrap=false){const last=Math.max(0,count-1);
 if(typeof action==="number")return Math.min(last,Math.max(0,Math.trunc(action)));
 if(action==="first"||action==="last")return action==="first"?0:last;
 if(action!=="prev"&&action!=="next")throw Error("unknown pager action: "+action);
 const target=index+(action==="next"?1:-1);return wrap&&count>0?((target%count)+count)%count:Math.min(last,Math.max(0,target))}
function pagerSet(el,index=Number(el.dataset.uiPagerIndex)||0,count=Number(el.dataset.uiPagerCount)||1){
 count=Math.max(1,Math.trunc(count));index=pagerIndex(0,count,index);const wrap="uiPagerWrap"in el.dataset;el.dataset.uiPagerIndex=index;el.dataset.uiPagerCount=count;
 for(const b of el.querySelectorAll("[data-ui-pager-go]"))b.disabled=pagerIndex(index,count,b.dataset.uiPagerGo,wrap)===index;
 for(const o of el.querySelectorAll('output[data-ui-pager-part="page"]'))o.textContent=`${index+1}/${count}`;
 for(const dots of el.querySelectorAll('[data-ui-pager-part="dots"]')){const word=dots.dataset.uiPagerWord||"Page";
  while(dots.children.length<count)dots.append(Object.assign(document.createElement("button"),{type:"button"}));
  while(dots.children.length>count)dots.lastElementChild.remove();
  [...dots.children].forEach((d,i)=>{d.dataset.uiPagerTo=i;d.textContent=i===index?"●":"○";d.title=`${word} ${i+1}`;d.setAttribute("aria-label",d.title);
   i===index?d.setAttribute("aria-current","page"):d.removeAttribute("aria-current")})}
 for(const r of el.querySelectorAll('input[type="range"]')){r.max=Math.max(2,count);r.disabled=count<2;
  if(r.value!==String(index+1)){r.value=index+1;r.dispatchEvent(new Event("input"))}}}
function bindPager(root=document){
 for(const el of root.querySelectorAll("[data-ui-pager]")){if("uiPagerBound"in el.dataset)continue;el.dataset.uiPagerBound="";
  const go=action=>{const index=Number(el.dataset.uiPagerIndex)||0,count=Number(el.dataset.uiPagerCount)||1,next=pagerIndex(index,count,action,"uiPagerWrap"in el.dataset);
   pagerSet(el,next,count);if(next!==index)el.dispatchEvent(new CustomEvent("ui-pager",{bubbles:true,detail:{index:next,count}}))};
  el.addEventListener("pointerdown",e=>{if(e.target.closest("button"))e.preventDefault()});
  el.addEventListener("click",e=>{const b=e.target.closest("[data-ui-pager-go],[data-ui-pager-to]");if(b&&!b.disabled)go(b.dataset.uiPagerGo??Number(b.dataset.uiPagerTo))});
  el.addEventListener("input",e=>{if(e.target.type==="range")go(Number(e.target.value)-1)});
  if("uiPagerKeys"in el.dataset)document.addEventListener("keydown",e=>{const action={ArrowLeft:"prev",ArrowRight:"next",Home:"first",End:"last"}[e.key];
   if(!action||e.defaultPrevented||e.altKey||e.ctrlKey||e.metaKey||!el.isConnected||e.target.closest?.("input,textarea,select,[contenteditable]"))return;e.preventDefault();go(action)});
  pagerSet(el)}}
if(typeof document!=="undefined")bindPager();
/** Set text-only content. User-controlled values are never interpreted as HTML. */
function setText(target,value){const node=typeof target==="string"?document.querySelector(target):target;if(node)node.textContent=String(value)}
/** Serialize a value for human-readable text output. */
function prettyJson(value){return JSON.stringify(value,null,2)}
/** Copy a value as text; falls back to a hidden textarea where the async clipboard is missing (plain http, old WebViews). */
async function copyText(value){const text=String(value);try{await navigator.clipboard.writeText(text)}catch(error){const box=document.createElement("textarea");box.value=text;box.setAttribute("readonly","");box.style.cssText="position:fixed;opacity:0";try{document.body.append(box);box.select();if(typeof document.execCommand!=="function"||!document.execCommand("copy"))throw error}finally{box.remove()}}}
/** 💾 One value this page keeps in this browser, best effort: storage that is off, full or private keeps nothing and throws nothing.
 keeper(key) is [read, write]: read() is the text kept (null when none), write(text) keeps it (null lets it go) and says whether it held. */
function keeper(key){
 const box=()=>{try{return globalThis.localStorage??null}catch{return null}};
 return[()=>{try{return box()?.getItem(key)??null}catch{return null}},
  text=>{try{const b=box();if(!b)return false;if(text==null)b.removeItem(key);else b.setItem(key,String(text));return true}catch{return false}}]}
/** 🔗 Whether a part binds el for the first time on this page: once("sheet", dialog). One registry per page, so every copy of a module
 (a view's inline one and the file) binds an element once. */
function once(kind,el){
 const seen=(globalThis[Symbol.for("pysaiyanweboo.once")]??={})[kind]??=new WeakSet();
 return!seen.has(el)&&!!seen.add(el)}
/** [data-ui-copy] copies the <pre> of its .ui-code box with copyText; the button shows data-ui-copied (or data-ui-copy-failed) for a moment. Returns the buttons. */
function bindCopy(root=document){
 const buttons=[...root.querySelectorAll("[data-ui-copy]")];
 const source=button=>button.closest(".ui-code")?.querySelector("pre");
 for(const button of buttons){
  if(!source(button)||!once("copy",button))continue;
  const label=button.textContent;
  button.addEventListener("click",async()=>{
   const pre=source(button);if(!pre)return;
   let ok=true;try{await copyText(pre.textContent)}catch{ok=false}
   button.textContent=(ok?button.dataset.uiCopied:button.dataset.uiCopyFailed)||label;
   setTimeout(()=>{button.textContent=label},1600);
  });
 }
 return buttons;
}
/** Buttons with data-ui-toggle flip aria-pressed on click (memory only: nothing is saved); data-label-on / data-label-off, when present, rename the button. */
function bindToggles(root=document){return[...root.querySelectorAll("[data-ui-toggle]")].map(b=>{const sync=()=>{const label=b.getAttribute("aria-pressed")==="true"?b.dataset.labelOn:b.dataset.labelOff;if(label){b.setAttribute("aria-label",label);b.title=label}};b.addEventListener("click",()=>{b.setAttribute("aria-pressed",String(b.getAttribute("aria-pressed")!=="true"));sync()});sync();return b})}
/** Switch data-ui-theme on <body> with no reload: controls are <select data-ui-theme-switch> or radios named ui-theme. The choice is remembered (keeper: this browser, best effort) and marked on <body> as data-ui-theme-chosen. An empty-valued option means "the page's own theme" (data-ui-theme-page, by default the theme at bind time; see pageTheme): choosing it forgets the choice. Returns the theme in effect. */
function bindTheme(root=document,{key="pswb-theme"}={}){const body=document.body,controls=[...root.querySelectorAll("[data-ui-theme-switch],input[name=ui-theme]")];const known=name=>controls.some(c=>c.tagName==="SELECT"?[...c.options].some(o=>o.value===name):c.value===name);if(body.dataset.uiThemePage===undefined)body.dataset.uiThemePage=body.dataset.uiTheme||"";const sync=()=>{const chosen=body.dataset.uiThemeChosen;for(const c of controls){if(c.tagName==="SELECT")c.value=chosen===undefined&&[...c.options].some(o=>o.value==="")?"":body.dataset.uiTheme;else c.checked=c.value===body.dataset.uiTheme}};const choose=name=>{if(name){body.dataset.uiThemeChosen=name;body.dataset.uiTheme=name}else{delete body.dataset.uiThemeChosen;body.dataset.uiTheme=body.dataset.uiThemePage}};const[read,write]=keeper(key),saved=read();if(saved&&known(saved))choose(saved);sync();for(const c of controls)c.addEventListener("change",()=>{if(!known(c.value))return;choose(c.value);sync();write(c.value||null)});return body.dataset.uiTheme}
/** Switch data-ui-labels on <body> with no reload: "emoji" (the default: icon faces) or "words" (as on a PC: every [data-ui-word] shows its short word instead of its face; CSS in components.css). Buttons with data-ui-labels-switch flip it (aria-pressed is true while words show), and so does a header row whose key is "labels" (the ui-chrome-action event). A flip is remembered (keeper). Returns the labels in effect. */
function bindLabels(root=document,{key="pswb-labels"}={}){const body=document.body,buttons=[...root.querySelectorAll("[data-ui-labels-switch]")];const show=v=>{body.dataset.uiLabels=v==="words"?"words":"emoji";for(const b of buttons)b.setAttribute("aria-pressed",String(body.dataset.uiLabels==="words"));return body.dataset.uiLabels};const[read,write]=keeper(key);show(read()||body.dataset.uiLabels);const flip=()=>write(show(body.dataset.uiLabels==="words"?"emoji":"words"));for(const b of buttons)b.addEventListener("click",flip);document.addEventListener("ui-chrome-action",e=>{if(e.detail&&e.detail.key==="labels")flip()});return body.dataset.uiLabels}
/** A toolbar from toolbar_html(): a click on a [data-act] control calls run(act), a button with candidates too (a mode such as 🔷 on a canvas becomes the tool as its row opens; a page with nothing to do for it ignores the name). A button with data-candidates opens its candidates in the toolbar's one candidate row ([data-ui-candidates]), right under its own row; pressing it again closes them. A candidate calls run(its data-acts entry) or, when it names no action, run(the button's act, the candidate's face), and data-close hides the row after the pick. Each candidate's words (data-words, "|"-separated) are its title, aria-label and, up to "（", its data-ui-word. Pressing a control keeps the focus where it was, so a text being typed stays open. A candidate whose act has a chooser ([data-ui-file], from a candidate with accept) opens it instead, and the chosen File runs run(act, file). Returns {offer(button), close(), choose(act)}: choose opens an act's chooser from the page (a host's key). */
function bindToolbar(root,run){const row=root.querySelector("[data-ui-candidates]"),files={};for(const f of root.querySelectorAll("[data-ui-file]")){files[f.dataset.uiFile]=f;f.addEventListener("change",()=>{const x=f.files&&f.files[0];f.value="";if(x)run(f.dataset.uiFile,x)})}const close=()=>{if(!row)return;row.hidden=true;row.dataset.tool="";row.replaceChildren()};const offer=b=>{if(!row)return;if(row.dataset.tool===b.dataset.act&&!row.hidden)return close();const faces=b.dataset.candidates.split(" "),acts=(b.dataset.acts||"").split(" "),words=(b.dataset.words||"").split("|");row.dataset.tool=b.dataset.act;b.closest(".ui-toolbar-row").after(row);row.hidden=false;row.replaceChildren(...faces.map((face,i)=>{const c=document.createElement("button");c.type="button";c.textContent=face;const said=words[i]||face;c.title=said;c.setAttribute("aria-label",said);if(words[i])c.dataset.uiWord=said.split("（")[0];c.addEventListener("click",()=>{if(files[acts[i]])files[acts[i]].click();else if(acts[i])run(acts[i]);else run(b.dataset.act,face);if("close"in b.dataset)close()});return c}))};root.addEventListener("pointerdown",e=>{if(e.target.closest("button,a"))e.preventDefault()});root.addEventListener("click",e=>{const b=e.target.closest("[data-act]");if(!b||!root.contains(b)||b.disabled)return;if(b.dataset.candidates)offer(b);run(b.dataset.act)});return{offer,close,choose:a=>files[a]&&files[a].click()}}
/** Tell bindTheme which theme is the page's own (a page whose own look changes, such as display modes): it shows unless the visitor chose one. Returns the theme in effect. */
function pageTheme(name){const body=document.body;body.dataset.uiThemePage=name;if(body.dataset.uiThemeChosen===undefined)body.dataset.uiTheme=name;return body.dataset.uiTheme}
/** Mark on-screen elements with data-lit (IntersectionObserver); CSS decides what lit looks like. Without IntersectionObserver every element counts as lit. Returns a stop function. */
function observeLit(targets,{threshold=0.4,root=null}={}){const nodes=typeof targets==="string"?[...document.querySelectorAll(targets)]:[...targets];if(typeof IntersectionObserver==="undefined"){for(const n of nodes)n.dataset.lit="";return()=>{}}const io=new IntersectionObserver(entries=>{for(const e of entries){if(e.isIntersecting)e.target.dataset.lit="";else delete e.target.dataset.lit}},{threshold,root});for(const n of nodes)io.observe(n);return()=>io.disconnect()}
/** Click-to-enlarge for <a href="full.png"><img alt="..."></a> items inside [data-ui-lightbox]: one <dialog>; Esc, the backdrop and the close button shut it, arrows, buttons and a 48px swipe step through. Returns {open, close, dialog}, or null without items or <dialog>. */
function bindLightbox(root=document){const items=[...root.querySelectorAll("[data-ui-lightbox] a[href]")];if(!items.length||typeof HTMLDialogElement==="undefined")return null;const dialog=document.createElement("dialog");dialog.className="ui-lightbox";dialog.setAttribute("aria-label","Image viewer");dialog.innerHTML='<img alt=""><p class="ui-muted"></p><div class="ui-lightbox-bar"><button class="ui-button" type="button" data-step="-1" aria-label="Previous">\u2190</button><button class="ui-button" type="button" data-step="1" aria-label="Next">\u2192</button><button class="ui-button" type="button" data-step="0" aria-label="Close">\u00d7</button></div>';const img=dialog.querySelector("img"),note=dialog.querySelector("p");let at=0,x=null;const show=i=>{at=(i+items.length)%items.length;const a=items[at],t=a.querySelector("img");img.src=a.href;img.alt=note.textContent=t?t.alt:""};const open=i=>{show(i);if(!dialog.open)dialog.showModal()};items.forEach((a,i)=>a.addEventListener("click",e=>{e.preventDefault();open(i)}));dialog.addEventListener("click",e=>{const b=e.target.closest("[data-step]");if(b){const s=Number(b.dataset.step);if(s)show(at+s);else dialog.close()}else if(e.target===dialog){const r=dialog.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close()}});dialog.addEventListener("keydown",e=>{if(e.key==="ArrowLeft")show(at-1);if(e.key==="ArrowRight")show(at+1)});dialog.addEventListener("pointerdown",e=>{x=e.clientX});dialog.addEventListener("pointerup",e=>{if(x!==null&&Math.abs(e.clientX-x)>=48)show(at+(e.clientX<x?1:-1));x=null});document.body.append(dialog);return{open,close:()=>dialog.close(),dialog}}
globalThis.PySaiyanWeBoo = { pagerSet, pagerIndex, bindLabels, bindToolbar };
})();
/* ⬆️ pysaiyanweboo */

/* Slides UI (data-page~="slides"): browser only. The slide stays pinned on top (PySaiyanWeBoo's 🖼️ stage), every control is
   an emoji (its words are in aria-label/title), PySaiyanWeBoo's pager (⬅️ 1/N ➡️) turns pages, and the deck is the same
   JSON / PPTX as Slide Studio. */
if (typeof document !== "undefined" && document.body && (document.body.dataset.page || "").split(" ").includes("slides")) (function () {
"use strict";
const C = window.StudioCore,
  D = window.IronmateSlides,
  $ = (id) => document.getElementById(id),
  stage = $("slides-stage"),
  edit = $("slides-edit"),
  pages = $("slides-pager"), // PySaiyanWeBoo's pager, as ⬅️ 1/N ➡️ (🗂️ shows every page)
  STORE = "ironmate-slides-deck",
  textSize = Number(document.body.dataset.textSize),
  scales = document.body.dataset.textScale.split(" ").map(Number),
  plain = scales.indexOf(1);
const blank = (w = 1280, h = 720) => ({ schema: C.SCHEMA, width: w, height: h, background: "#FFFFFF", layers: [] });
let deck = { schema: D.SCHEMA, title: "Ironmate", slides: [blank()] },
  active = 0,
  level = plain,
  textFactor = 1,
  selected = null,
  editing = null,
  editBefore = null,
  drag = null,
  frame = 0,
  serial = 0,
  past = [],
  future = [];
const slide = () => deck.slides[active],
  picked = () => slide().layers.find((l) => l.id === selected),
  uid = (kind) => `${kind}-${Date.now().toString(36)}-${++serial}`,
  pct = (v, of) => `${(v / of) * 100}%`,
  state = () => JSON.stringify({ deck, active, level, textFactor });
let status = { text: "", error: false, code: "" }, saveFailed = false;
function note(text, error = false, code = "") {
  // 💬 one line under the slide: a new text replaces the last (not an error unless said so; an error keeps its code, e.g.
  // clipboard-denied), note() alone redraws it with ⚠️ 💾 when the device could not keep the deck
  if (text !== undefined) status = { text, error, code: error ? code || "" : "" };
  const s = $("slides-status");
  s.textContent = [status.text, saveFailed && "⚠️ 💾"].filter(Boolean).join(" ");
  s.dataset.error = status.error || saveFailed;
  s.dataset.code = status.code;
}
function restore(text) {
  const saved = JSON.parse(text);
  deck = D.validate(saved.deck);
  active = Math.min(Math.max(0, saved.active | 0), deck.slides.length - 1);
  level = scales[saved.level] ? saved.level : plain;
  textFactor = Number.isFinite(saved.textFactor) && saved.textFactor >= Math.min(...scales)
    && saved.textFactor <= Math.max(...scales) ? saved.textFactor : scales[level];
}
function keep() {
  try {
    localStorage.setItem(STORE, state());
    saveFailed = false;
  } catch {
    saveFailed = true; // 端末の自動保存がいっぱい（画像が大きいとき）。📤 で JSON に保存できる
  }
  saves += 1;
  note();
}
function record(before) {
  if (before === state()) return;
  past.push(before);
  if (past.length > 64) past.shift();
  future = [];
  keep();
}
function validatedEdit(fn) {
  const before = state(), previousSelection = selected;
  try {
    fn();
    D.validate(deck);
  } catch (e) {
    restore(before);
    selected = previousSelection;
    throw e;
  }
  return before;
}
function change(fn) {
  record(validatedEdit(fn));
  render();
}
function fit(l, least = 0) {
  // 📏 文字は箱の幅で折り返し、高さは行数に合わせて伸ばす（書き出しと同じ 1.3 行送り）
  if (l.kind === "text") l.h = Math.max(least, Math.ceil(C.textLayout(l).flat().length * l.fontSize * 1.3));
}
const mosaics = new Map(),
  mosaicKey = (l) => l.src + ":" + l.cell + ":" + l.levels,
  needsMosaic = (l) => l.kind === "image" && (l.cell !== 1 || l.levels !== 256);
function mosaic(l) {
  const key = mosaicKey(l);
  if (mosaics.has(key)) return mosaics.get(key);
  const img = new Image(), { cell, levels } = l;
  img.src = l.src;
  const entry = { src: l.src };
  entry.ready = img.decode().then(() => { entry.src = C.mosaicSource(img, cell, levels); });
  mosaics.set(key, entry);
  if (mosaics.size > 16) mosaics.delete(mosaics.keys().next().value);
  return entry;
}
function slideImages(s) {
  const entries = new Map();
  for (const l of s.layers) if (needsMosaic(l)) {
    const key = mosaicKey(l);
    if (!entries.has(key)) entries.set(key, mosaic(l));
  }
  return { source: (l) => needsMosaic(l) ? entries.get(mosaicKey(l)).src : l.src, pending: [...entries.values()] };
}
async function slideSource(s) {
  const { source, pending } = slideImages(s);
  await Promise.all(pending.map((e) => e.ready));
  return source;
}
const pagePng = async (s = slide()) => C.scenePng(s, await slideSource(s)); // 🖼️ このページ（📤 PNG・Base64）
const paintVersions = new WeakMap();
function paint(node, s, format = () => {}) {
  const token = {};
  paintVersions.set(node, token);
  const draw = (source) => {
    if (paintVersions.get(node) !== token) return;
    node.innerHTML = C.svg(s, source);
    format(node.firstElementChild);
  };
  const { source, pending } = slideImages(s);
  draw(source);
  if (pending.length) Promise.all(pending.map((e) => e.ready)).then(() => draw(source)).catch((e) => {
    if (paintVersions.get(node) === token && (node.isConnected || node.host?.isConnected)) note(e.message, true);
  });
}
function render() {
  const s = slide();
  stage.style.setProperty("--ui-stage-w", s.width); // 🖼️ PySaiyanWeBoo's stage takes the page's own shape
  stage.style.setProperty("--ui-stage-h", s.height);
  $("slides-svg").style.background = s.background === "none" ? "repeating-conic-gradient(#e4e9e2 0 25%,#f7f9f4 0 50%) 0 0/16px 16px" : "";
  paint($("slides-svg"), s); // 👀 打っている文字もそのままスライドに出る
  renderGrid();
  renderInspector();
  PySaiyanWeBoo.pagerSet(pages, active, deck.slides.length);
  const box = $("slides-pick"),
    l = picked();
  box.hidden = !l;
  if (l)
    Object.assign(box.style, { left: pct(l.x, s.width), top: pct(l.y, s.height), width: pct(l.w, s.width), height: pct(l.h, s.height),
      transform: `rotate(${l.rotation}deg)` });
  layerList(s);
  pageList();
  const top = !l || s.layers.at(-1) === l, bottom = !l || s.layers[0] === l,
    off = { edit: !["text", "clock"].includes(l?.kind), look: !l, turn: !l, duplicate: !l || s.layers.length >= 100,
    forward: top, front: top, backward: bottom, back: bottom,
    delete: !l, undo: !past.length, "undo-2": !past.length, redo: !future.length, "redo-2": !future.length,
    "slide-delete": deck.slides.length < 2, smaller: level === 0, bigger: level === scales.length - 1, reset: level === plain };
  for (const [act, disabled] of Object.entries(off)) document.querySelector(`[data-act="${act}"]`).disabled = disabled;
}
let pagesOpen = false,
  saves = 0; // 🗂️ 一覧の絵は保存のたびに描き直す（ドラッグ中は描かない）
function pageList() {
  const row = $("slides-pages"),
    key = pagesOpen && `${saves} ${active} ${deck.slides.length}`;
  if (row.dataset.key === String(key)) return;
  row.dataset.key = key;
  row.hidden = !pagesOpen;
  row.replaceChildren(...(pagesOpen ? deck.slides : []).map((s, i) => {
    const b = document.createElement("button");
    b.type = "button";
    const label = document.createElement("span");
    paint(label, s, (picture) => {
      picture.setAttribute("width", 80);
      picture.setAttribute("height", Math.round((80 * s.height) / s.width));
      picture.setAttribute("aria-hidden", "true");
    });
    b.append(label);
    b.append(String(i + 1)); // 番号に今のページの下線が付く
    b.setAttribute("aria-label", `${i + 1}/${deck.slides.length}`);
    if (i === active) b.setAttribute("aria-current", "step");
    b.addEventListener("pointerdown", (e) => e.preventDefault());
    b.addEventListener("click", () => {
      finishEdit();
      active = i;
      selected = null;
      keep();
      render();
    });
    return b;
  }));
}
let gridOpen = false, inspectorOpen = false;
const grid = $("slides-grid"), inspector = $("slides-inspector");
stage.tabIndex = -1;
function renderGrid() {
  const first = active - active % 4, key = gridOpen ? `${saves} ${active} ${deck.slides.length}` : "";
  if (grid.dataset.key === key) return;
  grid.dataset.key = key;
  grid.hidden = !gridOpen;
  document.querySelector('[data-act="grid"]').setAttribute("aria-pressed", String(gridOpen));
  if (!gridOpen) {
    grid.before(stage);
    grid.replaceChildren();
    return;
  }
  const slots = deck.slides.slice(first, first + 4).map((s, i) => {
    const index = first + i, slot = document.createElement("div");
    if (index === active) return slot;
    const button = document.createElement("button");
    button.type = "button";
    button.setAttribute("aria-label", `${index + 1} 枚目を編集`);
    const drawing = document.createElement("span").attachShadow({mode: "open"});
    paint(drawing, s, (svg) => {
      svg.setAttribute("width", "100%");
      svg.removeAttribute("height");
      svg.setAttribute("aria-hidden", "true");
    });
    button.append(drawing.host);
    button.addEventListener("click", () => {
      finishEdit();
      active = index;
      selected = null;
      keep();
      render();
      stage.focus({ preventScroll: true });
    });
    slot.append(button);
    return slot;
  });
  const editorSlot = slots[active - first];
  // During a save keep the focused stage in place, including an open text editor.
  if (stage.parentElement?.parentElement === grid && grid.children[active - first] === stage.parentElement) {
    slots[active - first] = stage.parentElement;
    for (const [i, slot] of slots.entries()) if (i !== active - first) {
      if (grid.children[i]) grid.children[i].replaceWith(slot);
      else grid.append(slot);
    }
    while (grid.children.length > slots.length) grid.lastElementChild.remove();
  } else {
    editorSlot.append(stage);
    grid.replaceChildren(...slots);
  }
}
// 🎛️ a field belongs to a kind of layer (data-kinds; none: every layer) or to the page ("page": nothing is selected)
const fieldFor = (input, l) => (input.dataset.kinds ? input.dataset.kinds.split(" ").includes(l ? l.kind : "page") : !!l);
function renderInspector() {
  const l = picked(), s = slide();
  inspector.hidden = !inspectorOpen;
  document.querySelector('[data-act="inspect"]').setAttribute("aria-expanded", String(!inspector.hidden));
  for (const input of inspector.querySelectorAll("[data-property]")) {
    const key = input.dataset.property;
    input.closest("label").hidden = !fieldFor(input, l);
    if (input.closest("label").hidden || document.activeElement === input) continue;
    if (!l) {
      if (key === "transparent") input.checked = s.background === "none";
      else input.value = key === "background" ? (s.background === "none" ? "#ffffff" : s.background.toLowerCase()) : s[key];
    } else if (input.type === "checkbox") input.checked = Boolean(l[key]);
    else input.value = l[key] ?? (input.tagName === "SELECT" ? input.options[0].value : "");
  }
}
function setPage(key, input) {
  // 🖼️ 幅・高さはすべてのページ（PNG・PPTX もこの大きさ。置いたものはそのまま）、背景・透明はこのページ
  const s = slide();
  if (key === "width" || key === "height") for (const x of deck.slides) x[key] = input.valueAsNumber;
  else if (key === "transparent")
    s.background = input.checked ? "none" : inspector.querySelector('[data-property="background"]').value.toUpperCase();
  else s.background = input.value.toUpperCase();
}
inspector.addEventListener("change", (e) => {
  const input = e.target, key = input.dataset.property, l = picked();
  if (!key || !fieldFor(input, l)) return;
  if (input.type === "number" && (!input.value || !input.checkValidity())) {
    input.value = (l || slide())[key];
    return;
  }
  run(() => change(() => {
    if (!l) return setPage(key, input);
    l[key] = input.type === "number" ? input.valueAsNumber : input.type === "checkbox" ? input.checked : input.value;
    if (key === "mono" && l.mono && !/^#/.test(l.fill ?? "")) l.fill = "#000000"; // 単色は 🎨 の塗りで（画像はまず黒）
    if (l.kind === "text" && ["italic", "w", "fontSize"].includes(key)) fit(l);
  }));
});
function layerList(s) {
  // 📚 奥 → 手前。2 つ以上あるときだけ出し、重なって触れないものもここから選べる（文字は先頭 3 字、ほかは形の記号）
  const row = $("slides-layers"),
    faces = s.layers.map((l) => (l.kind === "text" && [...new Intl.Segmenter().segment(l.text.trim())].slice(0, 3).map((g) => g.segment).join(""))
      || { text: "🔤", rect: "▭", ellipse: "◯", triangle: "△", arrow: "→", clock: "🕒", image: "🖼️" }[l.kind] || "▫️"),
    key = JSON.stringify([faces, s.layers.map((l) => l.id), selected]);
  if (row.dataset.key === key) return;
  row.dataset.key = key;
  row.hidden = s.layers.length < 2;
  row.replaceChildren(...(row.hidden ? [] : s.layers).map((l, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = faces[i];
    b.setAttribute("aria-label", `${i + 1} ${faces[i]}`);
    if (l.id === selected) b.setAttribute("aria-current", "step");
    b.addEventListener("pointerdown", (e) => e.preventDefault());
    b.addEventListener("click", () => {
      finishEdit();
      selected = l.id;
      render();
    });
    return b;
  }));
}
function later() {
  if (!frame) frame = requestAnimationFrame(() => ((frame = 0), render()));
}
const clockText = (l) => `${String(l.hour).padStart(2, "0")}:${String(l.minute).padStart(2, "0")}`;
function clockSet(l, text) {
  // 🕒 14:30 / 9:05（時 0–23、分 0–59）。読めないうちは前の時刻のまま
  const m = /^\s*(\d{1,2})\s*[:：]\s*(\d{2})\s*$/.exec(text);
  if (m && +m[1] < 24 && +m[2] < 60) [l.hour, l.minute] = [+m[1], +m[2]];
}
function startEdit(before = state()) {
  const l = picked();
  if (!l || !["text", "clock"].includes(l.kind)) return;
  editing = l.id;
  editBefore = before;
  edit.value = l.kind === "clock" ? clockText(l) : l.text;
  edit.hidden = false; // ⌨️ 固定したスライドのすぐ下で打つ（16 px なのでスマホが拡大しない）
  edit.dataset.least = l.h;
  render();
  edit.focus();
}
function finishEdit() {
  if (!editing) return;
  const s = slide(),
    l = s.layers.find((x) => x.id === editing);
  editing = null;
  edit.hidden = true;
  if (l?.kind === "clock") clockSet(l, edit.value);
  else if (l) {
    l.text = edit.value.slice(0, 2000);
    if (l.text.trim()) fit(l, Number(edit.dataset.least));
    else {
      s.layers = s.layers.filter((x) => x !== l); // 空のまま閉じた箱は残さない
      selected = null;
    }
  }
  record(editBefore);
  render();
}
edit.addEventListener("input", () => {
  const l = slide().layers.find((x) => x.id === editing);
  if (!l) return;
  if (l.kind === "clock") clockSet(l, edit.value);
  else {
    l.text = edit.value.slice(0, 2000);
    fit(l, Number(edit.dataset.least));
  }
  later();
});
edit.addEventListener("blur", finishEdit);
new ResizeObserver(() => stage.style.setProperty("--k", stage.clientWidth / slide().width)).observe(stage);

/* 👆 選ぶ・動かす・↘ で大きさ。選んだ文字をもう一度タップすると編集（後からいつでも直せる） */
function point(e) {
  const r = stage.getBoundingClientRect(),
    s = slide();
  return { x: ((e.clientX - r.left) / r.width) * s.width, y: ((e.clientY - r.top) / r.height) * s.height };
}
function hit(p) {
  const layers = slide().layers;
  for (let i = layers.length - 1; i >= 0; i--) {
    const l = layers[i];
    if (p.x >= l.x && p.x <= l.x + l.w && p.y >= l.y && p.y <= l.y + l.h) return l;
  }
  return null;
}
stage.addEventListener("pointerdown", (e) => {
  if (drag || !e.isPrimary || e.button !== 0 || e.target === edit) return;
  const p = point(e),
    grip = !!e.target.closest("[data-grip]"),
    l = grip ? picked() : hit(p),
    before = state(),
    again = !!l && l.id === selected;
  finishEdit();
  selected = l ? l.id : null;
  if (l) {
    drag = { pointerId: e.pointerId, id: l.id, grip, again, before, start: p, x: l.x, y: l.y, w: l.w, h: l.h, moved: false };
    stage.setPointerCapture(e.pointerId);
    e.preventDefault();
  }
  render();
});
stage.addEventListener("pointermove", (e) => {
  if (drag?.pointerId !== e.pointerId) return;
  const l = picked();
  if (l?.id !== drag.id) return;
  const p = point(e),
    dx = p.x - drag.start.x,
    dy = p.y - drag.start.y;
  if (!drag.moved && Math.hypot(dx, dy) < slide().width / 160) return; // 指のぶれ（1280 なら 8）は動かさない
  drag.moved = true;
  if (drag.grip) {
    l.w = Math.max(16, drag.w + dx);
    l.h = Math.max(16, drag.h + dy);
    fit(l, l.h);
  } else {
    l.x = drag.x + dx;
    l.y = drag.y + dy;
  }
  later();
});
stage.addEventListener("pointerup", (e) => {
  if (drag?.pointerId !== e.pointerId) return;
  const d = drag;
  drag = null;
  if (d.moved) record(d.before);
  else if (d.again && ["text", "clock"].includes(picked()?.kind)) startEdit();
  render();
});
stage.addEventListener("pointercancel", (e) => {
  if (drag?.pointerId !== e.pointerId) return;
  if (drag.moved) record(drag.before);
  drag = null;
});

/* ➕ 置くもの（白紙に足すだけ。図形・矢印・画像は Slide Studio と同じ形） */
function place(make) {
  return validatedEdit(() => {
    const s = slide();
    if (s.layers.length >= 100) throw Error("⚠️ 100");
    const l = make(s);
    s.layers.push(l);
    selected = l.id;
  });
}
function shape(kind) {
  return (s) => ({ id: uid(kind), kind, name: kind, x: s.width * 0.375, y: s.height * 0.375, w: s.width * 0.25, h: s.height * 0.25,
    rotation: 0, opacity: 1, fill: "#18A7A1", stroke: "#183C42", strokeWidth: 4 });
}
  /* 🔷 😊 (^^) 候補から置く（Image Studio と同じ候補）。🕒 はいまの時刻。選んだものは 🅱️ 太字・🎨 色・⏫ 手前へ */
function stamp(text) {
  const size = textSize * textFactor * 2;
  return place((s) => {
    const l = { id: uid("text"), kind: "text", name: "text", x: 0, y: 0, w: Math.min(s.width * 0.9, ([...text].length + 1) * size),
      h: Math.ceil(size * 1.3), rotation: 0, opacity: 1, text, fill: "#000000", fontSize: size, font: "sans", mono: false, bold: false,
      wrap: true };
    fit(l);
    l.x = (s.width - l.w) / 2;
    l.y = (s.height - l.h) / 2;
    return l;
  });
}
const COLORS = ["#000000", "#18A7A1", "#D7263D", "#1B6EF3", "#F5B700", "#FFFFFF"], // 🎨 🖌 黒・青緑・赤・青・黄・白
  nextColor = (c) => COLORS[(COLORS.indexOf(String(c).toUpperCase()) + 1) % COLORS.length];
function restyle(fn) {
  const l = picked();
  if (l) change(() => fn(l));
}
function order(to) {
  // ⬆️ ⬇️ ひとつ、⏫ ⏬ いちばん端まで: 選んだものを 📚 の to(今の位置, 手前の端) へ（奥が 0）
  const l = picked();
  if (l) change(() => {
    const s = slide(), rest = s.layers.filter((x) => x !== l), i = s.layers.indexOf(l);
    rest.splice(Math.max(0, Math.min(rest.length, to(i, rest.length))), 0, l);
    s.layers = rest;
  });
}
function travel(from, to, steps) {
  // ↩️ ↪️ ひとつ、⏪ ⏩ ふたつ（端で止まる）
  if (!from.length) return;
  for (let n = 0; n < steps && from.length; n++) {
    to.push(state());
    restore(from.pop());
  }
  selected = null;
  keep();
}
function scaleText(next) {
  // 🔽 🔄 🔼 すべてのページの文字を同じ倍率で（タイトルと本文の比は保つ）
  if (!scales[next] || next === level) return;
  change(() => {
    const layers = deck.slides.flatMap((s) => s.layers.filter((l) => l.kind === "text"));
    // Restrict the shared multiplier, not individual sizes, so reset can reverse it.
    let r = scales[next] / textFactor;
    for (const l of layers)
      r = r > 1 ? Math.min(r, 512 / l.fontSize) : Math.max(r, 4 / l.fontSize);
    for (const l of layers) {
      l.fontSize = Math.min(512, Math.max(4, l.fontSize * r)); // absorb float error at the bounds
      fit(l);
    }
    textFactor = Math.min(Math.max(...scales), Math.max(Math.min(...scales), textFactor * r));
    level = next;
  });
}
pages.addEventListener("ui-pager", (e) => {
  finishEdit();
  active = e.detail.index;
  selected = null;
  keep();
  render();
});
// Standard Markdown arrives as a .md file or a typed clipboard data URL. Do not guess from arbitrary raw Base64.
const markdownData = /^data:text\/markdown(?:;charset=utf-8)?;base64,/i;
function readMarkdownData(value) {
  const encoded = value.trim().replace(markdownData, "");
  if (!encoded || encoded.length > 350000 || !/^[A-Za-z0-9+/]+={0,2}$/.test(encoded)) throw Error("MarkdownのBase64が不正です。");
  try {
    const data = atob(encoded);
    if (btoa(data) !== encoded) throw Error();
    return new TextDecoder("utf-8", { fatal: true }).decode(Uint8Array.from(data, c => c.charCodeAt(0)));
  } catch {
    throw Error("MarkdownのBase64またはUTF-8が不正です。");
  }
}
function replaceDeck(next) {
  const before = state();
  deck = D.validate(next);
  active = 0;
  level = plain;
  textFactor = 1;
  selected = null;
  record(before);
}
function openMarkdown(text) {
  const pages = splitMarkdownSlides(text.replace(/^\uFEFF/, ""));
  if (!pages.length || pages.length > 20 || pages.some(page => page.content.length > 2000))
    throw Error("Markdownは1〜20ページ、1ページ2000文字までです。");
  const slides = pages.map(({title, body}) => {
    const scene = blank();
    let top = 48;
    for (const [headingLayer, value] of [[true, title], [false, body]]) {
      if (!value) continue;
      const layer = { id: uid("text"), kind: "text", name: headingLayer ? "md-title" : "text", x: 64, y: top,
        w: 1152, h: 1, rotation: 0, opacity: 1, text: value, fill: "#000000", fontSize: headingLayer ? 48 : 32,
        font: "sans", bold: headingLayer, wrap: true };
      fit(layer);
      while (top + layer.h > 674 && layer.fontSize > 12) { layer.fontSize--; fit(layer); }
      if (top + layer.h > 674) throw Error("1ページに収まりません。空行で囲んだ --- で分けてください。");
      scene.layers.push(layer);
      top += layer.h + 18;
    }
    return scene;
  });
  replaceDeck({ schema: D.SCHEMA, title: "Markdown", slides });
}
async function importClipboard(clipboard = navigator.clipboard) {
  let text;
  try { text = await clipboard?.readText?.(); } catch { /* keep existing image clipboard fallback */ }
  if (typeof text === "string" && markdownData.test(text.trim())) { openMarkdown(readMarkdownData(text)); return; }
  const input = typeof text === "string" ? { readText: async () => text, read: clipboard.read?.bind(clipboard) } : clipboard;
  try {
    return await C.clipboardImage((bytes, mime) => files.image(new Blob([bytes], { type: mime })), input);
  } catch (error) {
    if (typeof text === "string" && text.trim() && !["clipboard-denied", "clipboard-read-failed"].includes(error.code)) throw error;
    if (!["clipboard-denied", "clipboard-unsupported", "clipboard-read-failed", "clipboard-no-image"].includes(error.code)) throw error;
    const box = $("slides-paste-text");
    box.value = "";
    $("slides-paste-status").textContent = "";
    $("slides-paste").showModal();
    box.focus();
  }
}
const acts = {
  text() {
    const size = textSize * textFactor,
      before = place((s) => ({ id: uid("text"), kind: "text", name: "text", x: s.width * 0.1,
        y: Math.min(s.height - size * 1.3, s.height * 0.08 + s.layers.filter((l) => l.kind === "text").length * size * 2),
        w: s.width * 0.8, h: Math.ceil(size * 1.3), rotation: 0, opacity: 1, text: "", fill: "#000000",
        fontSize: size, font: "sans", mono: false, bold: false, wrap: true }));
    startEdit(before); // ⌨️ そのまま打てる
  },
  rect: () => record(place(shape("rect"))),
  ellipse: () => record(place(shape("ellipse"))),
  triangle: () => record(place(shape("triangle"))),
  arrow: () => record(place((s) => ({ id: uid("arrow"), kind: "arrow", name: "arrow", x: s.width * 0.25, y: s.height * 0.45,
    w: s.width * 0.5, h: s.height * 0.1, rotation: 0, opacity: 1, fill: "#000000", stroke: "#000000", strokeWidth: 4,
    headSize: 28, headPlacement: "tip", headStyle: "triangle" }))),
  clock() {
    const now = new Date();
    record(place((s) => ({ id: uid("clock"), kind: "clock", name: "clock", x: s.width * 0.5 - s.height * 0.15, y: s.height * 0.35,
      w: s.height * 0.3, h: s.height * 0.3, rotation: 0, opacity: 1, hour: now.getHours(), minute: now.getMinutes(),
      fill: "#FFFFFF", stroke: "#183C42", strokeWidth: 4 })));
  },
  edit: () => startEdit(),
  fill: () => restyle((l) => {
    l.fill = nextColor(l.fill);
    if (l.kind === "arrow") l.stroke = l.fill;
  }),
  stroke: () => restyle((l) => {
    if (!("stroke" in l)) return;
    l.stroke = nextColor(l.stroke);
    if (l.kind === "arrow") l.fill = l.stroke;
  }),
  fade: () => restyle((l) => {
    const steps = [1, 0.75, 0.5, 0.25];
    l.opacity = steps[(steps.indexOf(steps.reduce((a, b) => (Math.abs(b - l.opacity) < Math.abs(a - l.opacity) ? b : a))) + 1) % steps.length];
  }),
  bold: () => restyle((l) => l.kind === "text" && ((l.bold = !l.bold), fit(l))),
  font: () => restyle((l) => l.kind === "text" && ((l.font = l.font === "mono" ? "sans" : "mono"), fit(l))),
  cw: () => restyle((l) => (l.rotation = (l.rotation + 15) % 360)),
  ccw: () => restyle((l) => (l.rotation = (l.rotation - 15) % 360)),
  upright: () => restyle((l) => (l.rotation = 0)),
  inspect() { inspectorOpen = !inspectorOpen; },
  grid() { gridOpen = !gridOpen; },
  pages() {
    pagesOpen = !pagesOpen; // 🗂️ 見るためのもの: ↩️ にも資料にも入らない
  },
  duplicate: () => record(place((s) => {
    const l = C.clone(picked()), step = s.width / 40; // ⧉ 少しずらして手前に（1280 なら 32）
    return Object.assign(l, { id: uid(l.kind), x: l.x + step, y: l.y + step });
  })),
  forward: () => order((i) => i + 1),
  backward: () => order((i) => i - 1),
  front: () => order((i, last) => last),
  back: () => order(() => 0),
  delete: () => change(() => {
    slide().layers = slide().layers.filter((l) => l.id !== selected);
    selected = null;
  }),
  undo: () => travel(past, future, 1),
  "undo-2": () => travel(past, future, 2),
  redo: () => travel(future, past, 1),
  "redo-2": () => travel(future, past, 2),
  smaller: () => scaleText(level - 1),
  reset: () => scaleText(plain),
  bigger: () => scaleText(level + 1),
  "slide-add": () => change(() => {
    if (deck.slides.length >= 20) throw Error("⚠️ 20");
    deck.slides.splice(active + 1, 0, blank(slide().width, slide().height));
    active += 1;
    selected = null;
  }),
  "slide-copy": () => change(() => {
    if (deck.slides.length >= 20) throw Error("⚠️ 20");
    deck.slides.splice(active + 1, 0, C.clone(slide()));
    active += 1;
  }),
  "slide-delete": () => change(() => {
    if (deck.slides.length < 2) return;
    deck.slides.splice(active, 1);
    active = Math.min(active, deck.slides.length - 1);
    selected = null;
  }),
  new: () => change(() => {
    deck = { schema: D.SCHEMA, title: "Ironmate", slides: [blank()] };
    active = 0;
    level = plain;
    textFactor = 1;
    selected = null;
  }),
  open: () => toolbar.choose("open"), // 📥 a host or IronmateSlideStudio.act without a file: the toolbar's chooser
  image: () => toolbar.choose("image"),
  camera: () => toolbar.choose("camera"),
  clipboard: () => importClipboard(),
  markdown: () => toolbar.choose("markdown"),
  "save-md"() {
    const text = deck.slides.map(scene => scene.layers.filter(l => l.kind === "text")
      .map(l => (l.name === "md-title" ? "# " : "") + l.text).join("\n\n")).join("\n\n---\n\n");
    save("ironmate-slides.md", text + "\n", "text/markdown;charset=utf-8");
  },
  async "save-html"() {
    const pages = [];
    for (const [i, scene] of deck.slides.entries()) {
      const svg = C.svg(scene, await slideSource(scene));
      pages.push('<section><img alt="Slide ' + (i + 1) + '" src="data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg) + '"></section>');
    }
    save("ironmate-slides.html", '<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
      + '<title>Ironmate Slides</title><style>body{margin:0;background:#ddd}main{max-width:1280px;margin:auto}section{margin:1em;break-after:page}section:last-child{break-after:auto}img{display:block;width:100%;height:auto}</style><main>'
      + pages.join("\n") + "</main></html>", "text/html;charset=utf-8");
  },
  json: () => save("ironmate-slides.json", D.deckText(deck), "application/json"),
  async svg() {
    const s = slide();
    save(`ironmate-slide-${active + 1}.svg`, C.svg(s, await slideSource(s)), "image/svg+xml");
  },
  async png() {
    save(`ironmate-slide-${active + 1}.png`, await pagePng(), "image/png");
  },
  async base64() {
    // 📋 このページの PNG を data URI で（Flutter など、📥 クリップボードにも）。コピーできない端末では .txt に保存
    const { dataUri } = C.pngPayload(new Uint8Array(await (await pagePng()).arrayBuffer()));
    try {
      await navigator.clipboard.writeText(dataUri);
      note("📤 ✅ 📋");
    } catch {
      save(`ironmate-slide-${active + 1}.base64.txt`, dataUri, "text/plain");
      note("📤 ✅ 💾");
    }
  },
  async pptx() {
    note("📤 …");
    const sources = new Map();
    for (const s of deck.slides) {
      const source = await slideSource(s);
      for (const l of s.layers) if (needsMosaic(l)) sources.set(mosaicKey(l), source(l));
    }
    const result = await D.exportPptx(deck, (l) => D.layerPng(l, (x) => (needsMosaic(x) ? sources.get(mosaicKey(x)) : x.src)));
    save("ironmate-slides.pptx", result.data, "application/vnd.openxmlformats-officedocument.presentationml.presentation");
    note(`📤 ✅ ${result.slides}📄`);
  },
};
const files = {
  async image(file, destination = slide(), sampling = "smooth") {
    const p = await C.picture(file, 1920); // 🖼️ 写真は 4MP・長辺 1920 まで縮めて PNG に（画像工房と同じ取り込み）
    if (slide() !== destination) throw Error("スライドが切り替わりました。追加したいページで画像を選び直してください。");
    const before = place((s) => {
      const k = Math.min((s.width * 0.6) / p.w, (s.height * 0.6) / p.h);
      return { id: uid("image"), kind: "image", name: "image", x: (s.width - p.w * k) / 2, y: (s.height - p.h * k) / 2,
        w: p.w * k, h: p.h * k, rotation: 0, opacity: 1, src: p.src, cell: 1, levels: 256, sampling };
    });
    record(before);
  },
  pixels: (file) => files.image(file, slide(), "pixelated"), // ▦ ドット絵はくっきり拡大
  async markdown(file) {
    if (file.size > 256 * 1024) throw Error("Markdownは256 KiB以下です。");
    openMarkdown(new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer()));
  },
  async open(file) {
    // 📥 JSON: 全スライド、またはシーン 1 枚（画像工房・DRAgoWing のヒートマップ）を 1 ページの資料として。↩️ で前の資料へ
    if (file.size > 32 * 1024 * 1024) throw Error("全スライドJSONは32MiB以下です。");
    const data = JSON.parse(await file.text());
    replaceDeck(data?.schema === C.SCHEMA ? { schema: D.SCHEMA, title: "Ironmate", slides: [data] } : data);
  },
};
let busy = false;
async function run(fn) {
  if (busy) return false;
  busy = true;
  try {
    await fn();
    if (!/^📤/.test(status.text)) note("");
    return true;
  } catch (e) {
    note(e.message, true, e.code);
    return false;
  } finally {
    busy = false;
    render();
  }
}
function press(name, value) {
  // 🧰 the one way in: a toolbar press (PySaiyanWeBoo's bindToolbar; 🔷 🎨 ↻ 📥 📤 open their candidates themselves), a picked
  // 😊 (^^) (its face), a file 📥's chooser (the toolbar's) chose (its File: 画像 カメラ JSON) and IronmateSlideStudio.act — the same act
  if (name !== "edit") finishEdit();
  if (value instanceof Blob) return run(() => files[name === "camera" ? "image" : name](value)); // 📷 a photo is an image
  if (value !== undefined) return run(() => record(stamp(value)));
  if (acts[name]) return run(acts[name]);
}
const toolbar = PySaiyanWeBoo.bindToolbar($("slides-toolbar"), press);
const pasteBox = $("slides-paste-text"), pasteDialog = $("slides-paste");
async function acceptPaste(value) {
  const ok = await run(async () => {
    if (markdownData.test(value.trim())) openMarkdown(readMarkdownData(value));
    else {
      const {bytes, mime} = C.imageText(value);
      await files.image(new Blob([bytes], {type: mime}));
    }
  });
  if (ok) { pasteBox.value = ""; pasteDialog.close(); }
  else $("slides-paste-status").textContent = $("slides-status").textContent;
}
pasteBox.addEventListener("paste", (event) => {
  const value = event.clipboardData?.getData("text/plain");
  if (!value) return;
  event.preventDefault();
  pasteBox.value = value;
  acceptPaste(value);
});
$("slides-paste-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (event.submitter?.value === "cancel") { pasteBox.value = ""; pasteDialog.close(); }
  else acceptPaste(pasteBox.value);
});
// A previous close event may be delivered after a new paste dialog is already open.
pasteDialog.addEventListener("close", () => { if (!pasteDialog.open) pasteBox.value = ""; });
// 🖱️ ファイルをスライドに落とす: JSON は 📥 JSON、ほかは 📥 画像（1 つ目だけ）
stage.addEventListener("dragover", (e) => e.dataTransfer?.types.includes("Files") && e.preventDefault());
stage.addEventListener("drop", (e) => {
  const [file] = e.dataTransfer?.files ?? [];
  if (!file) return;
  e.preventDefault();
  press(/json/i.test(file.type) || /\.json$/i.test(file.name) ? "open" : /\.(?:md|markdown)$/i.test(file.name) ? "markdown" : "image", file);
});
document.addEventListener("keydown", (e) => {
  if (editing || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return; // ← → Home End: the pager's own keys
  if ((e.key === "Delete" || e.key === "Backspace") && selected) run(acts.delete);
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") run(e.shiftKey ? acts.redo : acts.undo);
});
try {
  const saved = localStorage.getItem(STORE);
  if (saved) restore(saved);
} catch {
  deck = { schema: D.SCHEMA, title: "Ironmate", slides: [blank()] };
}
stage.style.setProperty("--k", stage.clientWidth / slide().width);
PySaiyanWeBoo.bindLabels(); // 💻 To textual ⇄ 📱 To iconic: 絵文字（既定）と短い言葉を、同じページで切り替え（覚えておく）
render();
window.IronmateSlideStudio = {
  get deck() {
    return C.clone(deck);
  },
  get active() {
    return active;
  },
  get selected() {
    return selected;
  },
  get level() {
    return level;
  },
  // 🧰 what a toolbar press runs, awaitable from Node or a host: act("undo"), act("emoji", "🌱"), act("image", file) (a File or Blob)
  act: (name, value) => press(name, value),
};
})();