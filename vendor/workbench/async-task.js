/**
 * Run a browser task with optional deadline. cancel() rejects the pending result,
 * and the operation can observe the AbortSignal to stop its own work.
 */
export function startTask(run, {timeoutMs} = {}) {
  if (timeoutMs !== undefined && (!Number.isFinite(timeoutMs) || timeoutMs < 0 || timeoutMs > 2147483647))
    throw new RangeError("timeoutMs must be a non-negative timer value");
  const controller = new AbortController();
  const {signal} = controller;
  let timer, onAbort, finished = false;
  const stopped = new Promise((_, reject) => {
    onAbort = () => reject(signal.reason);
    signal.addEventListener("abort", onAbort, {once: true});
  });
  if (timeoutMs !== undefined) {
    timer = setTimeout(() => controller.abort(new DOMException("Task timed out", "TimeoutError")), timeoutMs);
  }
  const work = Promise.resolve().then(() => {
    signal.throwIfAborted();
    return run(signal);
  });
  const promise = Promise.race([stopped, work]).finally(() => {
    finished = true;
    clearTimeout(timer);
    signal.removeEventListener("abort", onAbort);
  });
  return {promise, cancel() { if (!finished) controller.abort(); }};
}

/** Match [id, ...payload] requests with [id, error, value] replies. A cancelled or
 * expired request stops the worker, since its synchronous work cannot observe an
 * AbortSignal. onClose(reason) runs once after the worker is stopped. The caller
 * can create a fresh worker and initialise it explicitly. */
export function workerClient(worker, {timeoutMs = 60000, onClose} = {}) {
  const pending = new Map();
  let sequence = 0, stopped = null;
  const finish = (id, error, value) => {
    const wait = pending.get(id);
    if (!wait) return; // late or duplicate reply
    pending.delete(id);
    wait.signal.removeEventListener("abort", wait.abort);
    if (error == null) wait.resolve(value);
    else wait.reject(error instanceof Error ? error : new Error(String(error)));
  };
  const close = (reason = new DOMException("Worker stopped", "AbortError")) => {
    if (stopped) return;
    stopped = reason instanceof Error ? reason : new Error(String(reason));
    worker.removeEventListener("message", message);
    worker.removeEventListener("error", failure);
    worker.removeEventListener("messageerror", failure);
    for (const id of pending.keys()) finish(id, stopped);
    worker.terminate();
    onClose?.(stopped);
  };
  const message = ({data}) => {
    if (Array.isArray(data)) finish(data[0], data[1], data[2]);
  };
  const failure = event => close(new Error(event.message || "Worker communication failed"));
  worker.addEventListener("message", message);
  worker.addEventListener("error", failure);
  worker.addEventListener("messageerror", failure);
  return {
    request(payload, options = {}) {
      if (!Array.isArray(payload)) throw new TypeError("Worker payload must be an array");
      const id = ++sequence;
      return startTask(signal => new Promise((resolve, reject) => {
        if (stopped) { reject(stopped); return; }
        const abort = () => close(signal.reason);
        signal.addEventListener("abort", abort, {once: true});
        pending.set(id, {resolve, reject, signal, abort});
        try { worker.postMessage([id, ...payload]); }
        catch (error) { finish(id, error); }
      }), {timeoutMs: options.timeoutMs ?? timeoutMs});
    },
    close,
    get pending() { return pending.size; },
    get closed() { return stopped !== null; },
  };
}

/** 🐍 One Pyodide room for every page that runs Python (the chat, the Python lab). A module worker loads Pyodide from ``runtime`` (the
 * folder of pyodide.mjs; it and ``sources`` may be relative to the page), writes ``sources`` (the URL of a JSON {file: text}; a package's file as folder/file) under /py, imports
 * ``module`` and, with ``setup`` [name, ...args], calls that once; the boot answers {python: version, setup: what it returned}. Then a
 * call is the message [n, name, args, kwargs] (kwargs: keyword arguments), its answer [n, error, value]. A function answers what a
 * worker can post (str, number, bool, None): JSON text for anything larger. */
export const PYTHON_ROOM = "(" + (() => { let mod; onmessage = async ({data: [n, name, args, kwargs]}) => { try {
  if (name !== "boot") return postMessage([n, null, kwargs ? mod[name].callKwargs(...args, kwargs) : mod[name](...args)]);
  const [runtime, sources, module, setup] = args, {loadPyodide} = await import(runtime + "pyodide.mjs"), py = await loadPyodide({indexURL: runtime});
  py.FS.mkdirTree("/py");
  for (const [file, text] of Object.entries(await (await fetch(sources)).json())) {     // 📦 a package's modules under its folder
    if (file.includes("/")) py.FS.mkdirTree("/py/" + file.split("/").slice(0, -1).join("/"));
    py.FS.writeFile("/py/" + file, text);
  }
  py.runPython("import sys; sys.path.insert(0, '/py')");
  mod = py.pyimport(module);
  const done = setup ? mod[setup[0]](...setup.slice(1)) : null;
  postMessage([n, null, {python: py.runPython("import sys; sys.version.split()[0]"), setup: done ?? null}]);
} catch (error) { postMessage([n, String(error?.message ?? error)]); } }; }) + ")()";

/** The page's side of PYTHON_ROOM. ``boot()`` starts the worker once (again after it was lost or closed) and answers the boot's
 * {python, setup}; ``call(name, args, kwargs)`` never starts it (it rejects until boot() has answered). ``onLost(error)``: the live
 * worker died (an error, an unreadable message, a call past its deadline) — not when the page closes it. ``ready``: booted and alive. */
export function pythonRoom({runtime, sources, module, setup = null, Worker = globalThis.Worker, bootMs = 180000, onLost} = {}) {
  let client = null, booted = null, booting = null;
  const lose = (lost, error) => { if (lost !== client) return; client = null; booted = null; booting = null; onLost?.(error); };
  return {
    boot() {
      if (booted && client && !client.closed) return Promise.resolve(booted);
      if (booting) return booting;
      let mine = null, url;
      const stopped = () => new DOMException("Worker stopped", "AbortError");
      const attempt = Promise.resolve().then(() => {
        if (booting !== attempt) throw stopped();
        url = URL.createObjectURL(new Blob([PYTHON_ROOM], {type: "text/javascript"}));
        const worker = new Worker(url, {type: "module"});
        mine = client = workerClient(worker, {onClose: error => lose(mine, error)});
        const here = (path) => new URL(path, location.href).href;    // a blob worker has no base: it gets absolute addresses
        return mine.request(["boot", [here(runtime), here(sources), module, setup]], {timeoutMs: bootMs}).promise;
      }).then(value => {
        if (mine !== client) throw stopped();
        booted = value;
        return value;
      }, error => {
        if (mine?.closed) lose(mine, error);
        else if (mine && mine === client) { client = null; mine.close(error); }
        throw error;
      }).finally(() => {
        if (url) URL.revokeObjectURL(url);
        if (booting === attempt) booting = null;
      });
      booting = attempt;
      return attempt;
    },
    call(name, args = [], kwargs, options) {
      const mine = client;
      if (!booted || !mine || mine.closed) return Promise.reject(new Error("🐍 not started"));
      return mine.request(kwargs ? [name, args, kwargs] : [name, args], options).promise
        .catch(error => { if (mine.closed) lose(mine, error); throw error; });
    },
    close(reason) { const mine = client; client = null; booted = null; booting = null; mine?.close(reason); },
    get ready() { return !!booted && !!client && !client.closed; },
  };
}
