#!/usr/bin/env python3
"""btk: BrowserTestKit's stdlib-only operations in one file.

Commands:
  js-search inventory JavaScript files and locate literal imports in JS and HTML
  fetch     fetch one archive from an allowed host, verify its integrity, and extract only named members
  plan      recommend the lightest ``playwright install`` for each workflow job of a checkout
  observe, act, locate, count, describe, compare, reduce, replay, operations
            loopback page inspection (see ``btk.py observe --help``)
  check-png, check-evidence, check-capture-evidence, write-capture-evidence, probe-capture-rejections
            📸 screenshot PNGs and their receipts (were tools/check_png.py and friends)

Stdlib only. Run as ``python -S btk.py <command> ...``. This one file is the unit to copy when the
kit is vendored: no btklib package is needed for these commands.
"""
from __future__ import annotations

import argparse, base64, binascii, contextlib, contextvars, hashlib, io, json, math, os, platform, re, shutil, signal, socket, struct, subprocess, sys, tarfile, tempfile, time, urllib.parse, urllib.request
from html.parser import HTMLParser
from pathlib import Path

@contextlib.contextmanager
def serve_static(directory: Path | None, *, port: int = 0):
    """Serve a trusted local fixture on loopback until the caller exits.

    Bind before yielding; port 0 chooses a free port. None leaves external
    URL scenarios unserved. This is a test server, not a public file service.
    """
    if directory is None:
        yield None
        return
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("port must be an integer from 0 to 65535")
    directory = Path(directory).resolve(strict=True)
    if not directory.is_dir():
        raise ValueError("fixture must be a directory")
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", port), partial(Quiet, directory=str(directory))) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


# ---- fetch -----------------------------------------------------------------------------

ALLOWED_HOSTS = {"registry.npmjs.org", "nodejs.org", "codeload.github.com"}
MAX_BYTES = 200 * 1024 * 1024


class FetchError(Exception):
    pass


def parse_integrity(text: str) -> tuple[str, bytes]:
    """Accept SRI (sha512-BASE64, sha256-BASE64) or a bare 64-character sha256 hex digest."""
    if text.startswith(("sha512-", "sha256-")):
        algorithm, _, encoded = text.partition("-")
        try:
            return algorithm, base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise FetchError("integrity is not valid base64") from exc
    if len(text) == 64:
        try:
            return "sha256", bytes.fromhex(text)
        except ValueError as exc:
            raise FetchError("integrity is not a sha256 hex digest") from exc
    raise FetchError("integrity must be sha512-BASE64, sha256-BASE64, or a sha256 hex digest")


def check_member_name(name: str) -> str:
    path = Path(name)
    if not name or path.is_absolute() or ".." in path.parts:
        raise FetchError(f"member name is not a plain relative path: {name}")
    return name


def read_archive(source: str) -> bytes:
    parts = urllib.parse.urlsplit(source)
    if parts.scheme == "https":
        if parts.hostname not in ALLOWED_HOSTS:
            raise FetchError(f"host is not allowed: {parts.hostname}")
        with urllib.request.urlopen(source, timeout=60) as response:
            data = response.read(MAX_BYTES + 1)
    elif parts.scheme == "" and os.path.isfile(source):
        # A local file path is accepted for tests and for archives already on disk.
        data = Path(source).read_bytes()
    else:
        raise FetchError("source must be an https URL on an allowed host, or a local file")
    if len(data) > MAX_BYTES:
        raise FetchError("archive is larger than the 200 MiB limit")
    return data


def fetch_members(source: str, integrity: str, members: list[str], dest: str) -> dict:
    algorithm, expected = parse_integrity(integrity)
    if not members:
        raise FetchError("name at least one member to extract")
    names = [check_member_name(name) for name in members]
    blob = read_archive(source)
    digest = hashlib.new(algorithm, blob).digest()
    if digest != expected:
        raise FetchError("archive does not match the expected integrity; nothing was extracted")
    target = Path(dest)
    target.mkdir(parents=True, exist_ok=True)
    written = []
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:*") as archive:
        for name in names:
            try:
                member = archive.getmember(name)
            except KeyError as exc:
                raise FetchError(f"member not found in archive: {name}") from exc
            if not member.isfile():
                raise FetchError(f"member is not a regular file: {name}")
            out = target / name
            out.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source_file:
                out.write_bytes(source_file.read())
            if member.mode & 0o111:
                out.chmod(0o755)
            written.append(str(out))
    return {"ok": True, "algorithm": algorithm, "files": written}


def load_part(lock_path: str, name: str) -> dict:
    """One part from parts.lock.json: its source, integrity, and the archive member it needs."""
    try:
        lock = json.loads(Path(lock_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FetchError(f"cannot read lock file: {lock_path}") from exc
    if lock.get("schema") != "btk-parts-lock/1":
        raise FetchError("lock file schema is not btk-parts-lock/1")
    part = (lock.get("parts") or {}).get(name)
    if not isinstance(part, dict):
        raise FetchError(f"no part named {name} in the lock file")
    if not part.get("integrity") or not part.get("source") or not part.get("member"):
        raise FetchError(f"part {name} cannot be fetched: it has no source, integrity, or member")
    return part


def fetch_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="btk.py fetch", description="Fetch one archive member; integrity is checked before extraction.")
    parser.add_argument("source", nargs="?", help="https URL on an allowed host, or a local archive path")
    parser.add_argument("--integrity", help="sha512-BASE64 or sha256-BASE64 from the registry")
    parser.add_argument("--member", action="append", default=[], help="path inside the archive (repeatable)")
    parser.add_argument("--lock", help="parts.lock.json; use with --part instead of source, integrity, and member")
    parser.add_argument("--part", help="part name in the lock file, for example node")
    parser.add_argument("--dest", required=True, help="directory to extract into")
    return parser


def resolve(args) -> tuple[str, str, list[str]]:
    if args.lock or args.part:
        if not (args.lock and args.part):
            raise FetchError("--lock and --part go together")
        part = load_part(args.lock, args.part)
        return part["source"], part["integrity"], [part["member"]]
    if not (args.source and args.integrity and args.member):
        raise FetchError("give source, --integrity, and --member, or use --lock with --part")
    return args.source, args.integrity, args.member


def fetch_cli(argv: list[str] | None = None) -> int:
    args = fetch_parser().parse_args(argv)
    try:
        source, integrity, members = resolve(args)
        payload = fetch_members(source, integrity, members, args.dest)
    except (FetchError, OSError, tarfile.TarError) as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
        return 2
    sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    return 0


# ---- plan ------------------------------------------------------------------------------

INSTALL = re.compile(r"playwright(?:@[\w.]+)?\s+install(?![\w-])([^\n]*)")
CONFIG_NAMES = re.compile(r"^playwright\.config\.(?:ts|js|mjs|cjs)$")
DEVICES = {"Desktop Chrome": "chromium", "Pixel": "chromium", "Galaxy": "chromium", "Desktop Edge": "chromium",
           "Desktop Firefox": "firefox", "Desktop Safari": "webkit", "iPhone": "webkit", "iPad": "webkit"}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "build", "dist"}


def walk(root):
    for directory, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            yield os.path.join(directory, name)


def read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return ""


def config_facts(root):
    """Union over Playwright configs: engines used and whether the full build is required."""
    engines, full_reasons = set(), []
    for path in walk(root):
        if not CONFIG_NAMES.match(os.path.basename(path)):
            continue
        text = read(path)
        rel = os.path.relpath(path, root)
        engines |= set(re.findall(r"browserName\s*:\s*['\"](chromium|firefox|webkit)['\"]", text))
        engines |= set(re.findall(r"name\s*:\s*['\"](?:[\w-]*-)?(chromium|firefox|webkit)['\"]", text))
        for device, engine in DEVICES.items():
            if re.search(r"devices\[\s*['\"]" + re.escape(device), text):
                engines.add(engine)
        if re.search(r"channel\s*:\s*['\"]chromium['\"]", text):
            full_reasons.append(f"{rel} uses channel 'chromium'")
        if re.search(r"headless\s*:\s*false", text):
            full_reasons.append(f"{rel} sets headless: false")
    return engines, full_reasons


def jobs(text):
    """Split a workflow into (job name, start line, lines) by indentation under ``jobs:``."""
    lines = text.splitlines()
    out, current, start, inside = [], None, 0, False
    for number, line in enumerate(lines, 1):
        if re.match(r"^jobs\s*:", line):
            inside = True
            continue
        match = re.match(r"^  ([A-Za-z0-9_-]+)\s*:", line) if inside else None
        if match:
            if current:
                out.append((current, start, lines[start - 1:number - 1]))
            current, start = match.group(1), number
    if current:
        out.append((current, start, lines[start - 1:]))
    return out


def chromium_modes(after):
    """Return whether later commands launch bundled Chromium headed and/or headless.

    ``for name in ... chromium ...`` makes ``$name`` a Chromium launch. A later
    ``for`` of the same name replaces that set. ``--channel`` is a branded browser.
    """
    chromium_vars = {}
    for line in after.splitlines():
        match = re.search(r"\bfor\s+(\w+)\s+in\s+([^;\n]+)", line)
        if match:
            chromium_vars[match.group(1)] = bool(re.search(r"\bchromium\b", match.group(2)))
    full = shell = False
    for line in after.splitlines():
        if line.lstrip().startswith("#"):
            continue
        for target in re.findall(r"--browser(?:=|\s+)[\"']?\$?(\w+)", line):
            if target != "chromium" and not chromium_vars.get(target):
                continue
            if re.search(r"--channel\b", line):
                continue
            if re.search(r"--headed\b", line):
                full = True
            else:
                shell = True
    return full, shell


def plan(root):
    engines, full_reasons = config_facts(root)
    rows = []
    workflows = os.path.join(root, ".github", "workflows")
    names = sorted(n for n in os.listdir(workflows) if n.endswith((".yml", ".yaml"))) if os.path.isdir(workflows) else []
    for name in names:
        rel = os.path.join(".github", "workflows", name)
        for job, start, body in jobs(read(os.path.join(workflows, name))):
            for offset, line in enumerate(body):
                match = INSTALL.search(line)
                if not match or line.lstrip().startswith("#"):
                    continue
                words = match.group(1).split()
                flags = {w for w in words if w.startswith("-")}
                targets = {w for w in words if not w.startswith("-")}
                where = f"{rel}:{start + offset}"
                after = "\n".join(body[offset + 1:])
                if targets - {"chromium", "firefox", "webkit"} or "chromium" not in targets:
                    if engines and targets & {"firefox", "webkit"} - engines:
                        rows.append(("warn", where, f"installs {', '.join(sorted(targets & {'firefox', 'webkit'} - engines))} but no config project uses it"))
                    continue
                uses_config = bool(re.search(r"playwright\s+test\b|npm\s+(?:run\s+)?test|npx\s+playwright\s+test", after))
                uses_cli = bool(re.search(r"playwright\s+(?:screenshot|pdf)\b", after))
                headed = bool(re.search(r"--headed\b", after))
                _launch_full, launch_shell = chromium_modes(after)
                needs_full = _launch_full or headed or (uses_config and bool(full_reasons))
                needs_shell = launch_shell or uses_cli or not (uses_config and full_reasons) and not headed
                if needs_full and needs_shell:
                    want, why = None, "job uses both the full build and the shell"
                elif needs_full:
                    want, why = "--no-shell", "; ".join(full_reasons) if not headed else "job runs --headed"
                else:
                    want, why = "--only-shell", "job runs headless only"
                have = "--only-shell" if "--only-shell" in flags else ("--no-shell" if "--no-shell" in flags else None)
                if want == have:
                    rows.append(("ok", where, f"{have or 'full + shell'} ({why})"))
                elif want is None:
                    rows.append(("suggest", where, f"remove {have} ({why})"))
                else:
                    rows.append(("suggest", where, f"{'replace ' + have + ' with' if have else 'add'} {want} ({why})"))
                if engines and targets & {"firefox", "webkit"} - engines:
                    rows.append(("warn", where, f"installs {', '.join(sorted(targets & {'firefox', 'webkit'} - engines))} but no config project uses it"))
    return rows


def plan_cli(argv=None) -> int:
    import argparse
    parser = argparse.ArgumentParser(prog="btk.py plan", description="Recommend the lightest playwright install for each workflow job.")
    parser.add_argument("root", nargs="?", default=".", help="checkout to inspect (default: .)")
    root = parser.parse_args(argv).root
    if not os.path.isdir(root):
        print(f"btk.py plan: not a directory: {root}", file=sys.stderr)
        return 2
    rows = plan(root)
    for state, where, text in rows:
        print(f"{state:7} {where} {text}")
    if not rows:
        print("no playwright install lines in .github/workflows")
    return 1 if any(state == "suggest" for state, _, _ in rows) else 0


# ---- page inspection -------------------------------------------------------------------


SCHEMA_INSPECT = "btk-page-inspect/1"
SCHEMA_OBSERVE = "btk-page-observe/1"
SCHEMA_COMPARE = "btk-page-compare/1"
SCHEMA_RUN = "btk-page-observe-run/1"
COMPARE_ENVIRONMENT_KEYS = (
    "os", "browser", "version", "channel", "profile", "headless", "viewport", "viewport_source",
    "emulation", "emulated_device", "device_profile_emulated", "has_touch", "real_device",
    "color_scheme", "reduced_motion", "locale", "timezone", "device_scale_factor",
)
COMPLETE_COVERAGE = {"complete", "complete_within_window"}
INTERACTIVE_ROLES = {
    "button", "link", "textbox", "searchbox", "checkbox", "radio", "combobox",
    "slider", "spinbutton", "switch", "tab", "menuitem",
}
STEP_ACTIONS = {
    "click", "dblclick", "rightclick", "hover", "drag", "scroll", "scroll-into-view",
    "type", "fill", "clear", "press", "shortcut", "focus", "blur",
    "check", "uncheck", "select", "set-files", "submit",
    "goto", "back", "forward", "reload", "wait", "resize", "settle",
    "tap", "long-press", "swipe", "touch-scroll",
}
ACT_ACTIONS = set(STEP_ACTIONS) | {"wait_for_timeout"}
VALUE_ACTIONS = {"type", "fill", "select"}
LOCATOR_ACTIONS = {
    "click", "dblclick", "rightclick", "hover", "scroll-into-view", "clear",
    "focus", "blur", "check", "uncheck", "submit", "tap", "long-press", "swipe", "touch-scroll",
}
TAP_NEEDS_TOUCH = "tap needs a hasTouch context; a mouse click was not substituted"
KEY_MODIFIERS = {"Primary", "Control", "Ctrl", "Meta", "Command", "Alt", "Shift", "ControlOrMeta"}
PAGE_LOAD_STATES = {"load", "domcontentloaded", "networkidle", "commit"}
LOCATOR_STATES = {"attached", "detached", "visible", "hidden"}
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
VIEWPORT_RE = re.compile(r"^([1-9][0-9]{0,4})x([1-9][0-9]{0,4})$")
MAX_STEPS = 64
ACT_TEXT_ACTIONS = {"fill", "press", "select", "goto"}
MAX_VALUE_CHARS = 65536
# Stagehand quietWait (packages/integrations/core/src/facade/runtime.ts): past "loading",
# then 400 ms with no DOM mutation, polled every 100 ms. A timeout is quiet:false.
QUIET_MS = 400
QUIET_POLL_S = 0.1
SETTLE_UNSUPPORTED = (
    "settle waits until readyState is past loading and the main document has not mutated for 400 ms, "
    "using Chromium CDP Page lifecycle events and DOM mutation events. "
    "This engine has no CDP DOM mutation stream, and a page script was not substituted"
)
NAVIGATION_TIMEOUT_MS = 30000
POPUP_EVENT_TIMEOUT_MS = 1000
SCROLL_SETTLE_MS = 200
LONG_PRESS_DEFAULT_MS = 700
LONG_PRESS_MIN_MS = 500
LONG_PRESS_MAX_MS = 3000
SWIPE_DEFAULT_DX = 160
SWIPE_DEFAULT_DY = 0
TOUCH_SCROLL_DEFAULT_DX = 0
TOUCH_SCROLL_DEFAULT_DY = 400
GESTURE_POINT_PX = 20
GESTURE_MIN_STEPS = 2
GESTURE_MAX_STEPS = 30
TOUCH_MOVE_PAUSE_S = 0.016
TOUCH_DWELL_S = 0.12
TOUCH_STROKE_MARGIN = 8
TOUCH_SCROLL_PASSES = 8
TOUCH_GESTURES = {"long-press", "swipe", "touch-scroll"}
TOUCH_ENGINE_LIMIT = (
    "Firefox Page.dispatchTapEvent and WebKit Input.dispatchTapEvent are a point tap with no hold, move, or touch scroll, "
    "and those engines have no CDP Input session. A mouse event was not substituted. "
    "Chromium uses Input.synthesizeTapGesture for long-press and Input.dispatchTouchEvent for swipe and touch-scroll when hasTouch is set."
)
_secrets: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar("page_inspect_secrets", default=())
HARD_CAP = 500
SURVEY_LIMIT_DEFAULT = 50
SURVEY_LIMIT_MAX = 200
PAGE_LIMIT_DEFAULT = 20
PAGE_LIMIT_MAX = 100
CONTEXT_DEFAULT = 1
CONTEXT_MAX = 5
SUGGESTIONS = 3
THRESHOLD_DEFAULT = 1.0
SAFE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
PROFILES = {"desktop": None, "iphone": "iPhone 13", "pixel": "Pixel 7"}
DESKTOP_VIEWPORT = {"width": 1280, "height": 800}
_ROLE_ADDRESS = re.compile(r"^([^/]*)/([^#]*)#(\d+)$")
_ROLE_EQ = re.compile(r'^role=([A-Za-z0-9_-]+)\[name="([^"]*)"\](?:#(\d+))?$')
_GET_BY_ROLE = re.compile(
    r"""getByRole\(\s*['"]([A-Za-z0-9_-]+)['"]\s*,\s*\{\s*name\s*:\s*['"]([^'"]*)['"]\s*\}\s*\)$"""
)
_QUOTED_ROLE = re.compile(r'^([A-Za-z0-9_-]+)\s+"([^"]*)"$')
_HASH_ID = re.compile(r"^#([A-Za-z_][A-Za-z0-9_-]*)$")
_TESTID_ATTR = re.compile(r'^\[data-testid="([^"]+)"\]$')
_EQ_ID = re.compile(r"^(id|testid)=([A-Za-z_][A-Za-z0-9_-]*)$")


class InspectError(Exception):
    def __init__(self, error: str, hint: str, *, stage: str = "input", suggestions: list | None = None, code: int = 2):
        super().__init__(error)
        self.error = error
        self.hint = hint
        self.stage = stage
        self.suggestions = suggestions or []
        self.code = code


def utf16_units(text: str) -> tuple[int, ...]:
    """UTF-16 code units, including unpaired surrogates that str.encode rejects."""
    units = []
    for char in text:
        code = ord(char)
        if code > 0xFFFF:
            code -= 0x10000
            units.append(0xD800 + (code >> 10))
            units.append(0xDC00 + (code & 0x3FF))
        else:
            units.append(code)
    return tuple(units)


def unit_len(text: str) -> int:
    return len(utf16_units(text))


def lcs_length(left: str, right: str) -> int:
    """Longest contiguous shared slice, after simple lowercasing, in UTF-16 units."""
    first = utf16_units(left.lower())
    second = utf16_units(right.lower())
    if not first or not second:
        return 0
    previous = [0] * (len(second) + 1)
    best = 0
    for unit in first:
        current = [0] * (len(second) + 1)
        for index, other in enumerate(second, 1):
            if unit == other:
                current[index] = previous[index - 1] + 1
                if current[index] > best:
                    best = current[index]
        previous = current
    return best


def round6(value: float) -> float:
    return math.floor(value * 1000000 + 0.5) / 1000000


def similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    first, second = left.lower(), right.lower()
    return round6(lcs_length(first, second) / min(unit_len(first), unit_len(second)))


def _unpaired_surrogate(units: tuple[int, ...]) -> bool:
    index = 0
    while index < len(units):
        unit = units[index]
        if 0xD800 <= unit <= 0xDBFF:
            if index + 1 < len(units) and 0xDC00 <= units[index + 1] <= 0xDFFF:
                index += 2
                continue
            return True
        if 0xDC00 <= unit <= 0xDFFF:
            return True
        index += 1
    return False


def storage_fingerprint(value: str) -> dict:
    """SHA-256 of a storage value. The value itself is not returned."""
    if not isinstance(value, str):
        raise InspectError("storage value must be a string", "fingerprint the host string, then drop the value")
    units = utf16_units(value)
    if _unpaired_surrogate(units):
        raw = bytes([0xFF]) + b"".join(unit.to_bytes(2, "little") for unit in units)
        encoding = "utf16le-unpaired"
    else:
        raw = value.encode("utf-8")
        encoding = "utf8"
    return {"fingerprint_version": 2, "encoding": encoding, "sha256": hashlib.sha256(raw).hexdigest()}


def evidence_relation(left, right) -> str:
    """Same, different, or unknown. Missing, truncated, and unrequested coverage is never same."""
    if not isinstance(left, dict) or not isinstance(right, dict):
        return "unknown"
    if left.get("coverage") not in COMPLETE_COVERAGE or right.get("coverage") not in COMPLETE_COVERAGE:
        return "unknown"
    left_digest = left.get("digest")
    right_digest = right.get("digest")
    if not isinstance(left_digest, str) or not isinstance(right_digest, str) or not left_digest or not right_digest:
        return "unknown"
    return "same" if left_digest == right_digest else "different"


def loopback_target(target: str) -> str:
    """Accept only http(s) on 127.0.0.1 or ::1 with an explicit port."""
    if not isinstance(target, str) or not (target.startswith("http://") or target.startswith("https://")):
        raise InspectError(
            "target must be an http or https loopback URL",
            "hostnames, file URLs, and other schemes are rejected",
        )
    try:
        parts = urllib.parse.urlsplit(target)
        host = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise InspectError(
            "target is not a loopback URL",
            "use http://127.0.0.1:PORT/path or http://[::1]:PORT/path",
        ) from exc
    if parts.username or parts.password:
        raise InspectError(
            "URL must not include credentials",
            "use http://127.0.0.1:PORT/path with no user or password",
        )
    if host not in {"127.0.0.1", "::1"}:
        raise InspectError(
            "target host must be a loopback address",
            "use 127.0.0.1 or [::1] with an explicit port; localhost and other hosts are rejected",
        )
    if port is None:
        raise InspectError(
            "target needs an explicit port",
            "write the port; implicit 80 and 443 are rejected",
        )
    return target


def _secret_needles() -> list[str]:
    needles = []
    for secret in _secrets.get():
        if not isinstance(secret, str) or secret == "":
            continue
        for form in (secret, urllib.parse.quote(secret, safe=""), urllib.parse.quote_plus(secret)):
            if form and form not in needles:
                needles.append(form)
    needles.sort(key=len, reverse=True)
    return needles


# Stagehand sanitizeErrorMessage (browserbase/stagehand
# packages/integrations/core/src/harness/redact.ts, MIT). Exact env:/file: values
# are replaced first, so a known secret is removed in full rather than leaving a key prefix.
KEY_REDACTIONS = (
    (re.compile(r"([?&](?:signingKey|apiKey|api_key|token|key)=)[^&\s\"']+", re.IGNORECASE), r"\1[redacted]"),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{6})[A-Za-z0-9_-]+"), r"\1[redacted]"),
    (re.compile(r"\b(bb_(?:live|test)_[A-Za-z0-9]{4})[A-Za-z0-9_-]+"), r"\1[redacted]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), "AIza[redacted]"),
    (re.compile(r"\b(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE), r"\1[redacted]"),
)


def redact_text(value: str) -> str:
    """Replace typed values, their percent-encoded forms, and key-like strings."""
    if not isinstance(value, str) or not value:
        return value
    for needle in _secret_needles():
        if needle in value:
            value = value.replace(needle, "[redacted]")
    for pattern, replacement in KEY_REDACTIONS:
        value = pattern.sub(replacement, value)
    return re.sub(r"https?://[^\s\"'<>]+", lambda match: strip_userinfo(match.group()), value)


def redact_obj(value):
    """Walk a JSON-like tree and redact string values. Object keys stay stable."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact_obj(item) for item in value]
    if isinstance(value, dict):
        return {key: redact_obj(item) for key, item in value.items()}
    return value


class bound_secrets:
    """Hold typed values for redaction and drop them when the session ends."""

    def __init__(self, values: list[str]):
        self._values = tuple(item for item in values if isinstance(item, str))
        self._token = None

    def __enter__(self):
        self._token = _secrets.set(self._values)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._token is not None:
            _secrets.reset(self._token)
        return False


def clip(value: str, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", redact_text(value or "")).strip()[:limit]


def os_name() -> str:
    return {"Darwin": "macOS", "Windows": "Windows", "Linux": "Linux"}.get(platform.system(), platform.system())


def _require_str(item: dict, key: str) -> str:
    value = item.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise InspectError(f"{key} must be a string", "the observe payload was modified; run observe again", stage="inspect")
    return value


def _require_bool(item: dict, key: str, default: bool | None = None) -> bool:
    if key not in item and default is not None:
        return default
    value = item.get(key)
    if not isinstance(value, bool):
        raise InspectError(f"{key} must be a boolean", "the observe payload was modified; run observe again", stage="inspect")
    return value


def _box(item: dict) -> dict:
    raw = item.get("box")
    if not isinstance(raw, dict):
        raise InspectError("box must be an object", "the observe payload was modified; run observe again", stage="inspect")
    box = {}
    for key in ("x", "y", "width", "height"):
        value = raw.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise InspectError(f"box.{key} must be a finite number", "the observe payload was modified; run observe again", stage="inspect")
        box[key] = int(math.floor(float(value)))
    return box


def encode_address(value: str) -> str:
    """Percent-encode like encodeURIComponent, so the Node twin builds the same address."""
    return urllib.parse.quote(value, safe="!'()*")


def _role_address(role: str, name: str, nth: int) -> str:
    return f"role:{encode_address(role)}/{encode_address(name)}#{nth}"


def _locator(kind: str, selector: str, unique: bool, nth: int | None) -> dict:
    return {"kind": kind, "selector": selector, "unique": unique, "nth": nth}


def normalize_elements(raw: dict, *, start: int = 0, limit: int = SURVEY_LIMIT_DEFAULT) -> dict:
    """Turn collected controls into addressed elements and one page of them."""
    if not isinstance(raw, dict) or not isinstance(raw.get("elements"), list):
        raise InspectError("observe payload has no elements list", "run observe again", stage="inspect")
    _check_page(start, limit, SURVEY_LIMIT_MAX)
    prepared = []
    counts: dict[tuple[str, str], int] = {}
    nths = []
    for item in raw["elements"]:
        if not isinstance(item, dict):
            raise InspectError("observe element must be an object", "run observe again", stage="inspect")
        role = clip(_require_str(item, "role"), 40) or "generic"
        name = clip(_require_str(item, "name"))
        key = (role, name)
        nths.append(counts.get(key, 0))
        counts[key] = counts.get(key, 0) + 1
        prepared.append((item, role, name))
    built = []
    for index, ((item, role, name), nth) in enumerate(zip(prepared, nths)):
        element_id = clip(_require_str(item, "id"), 200)
        testid = clip(_require_str(item, "testid"), 200)
        css = _require_str(item, "css")
        id_unique = _require_bool(item, "id_unique", False) and bool(SAFE.fullmatch(element_id))
        testid_unique = _require_bool(item, "testid_unique", False) and bool(SAFE.fullmatch(testid))
        css_unique = _require_bool(item, "css_unique", False) and bool(css)
        locators = []
        if id_unique:
            locators.append(_locator("id", "#" + element_id, True, None))
        if testid_unique:
            locators.append(_locator("testid", f'[data-testid="{testid}"]', True, None))
        role_safe = role not in {"", "generic"} and name and not any(char in name for char in '"\\]\n')
        if role_safe:
            locators.append(_locator("role", f'role={role}[name="{name}"]', counts[(role, name)] == 1, nth))
        if css:
            locators.append(_locator("css", css, css_unique, None))
        if id_unique:
            address = f"id:{element_id}"
        elif testid_unique:
            address = f"testid:{testid}"
        elif role_safe:
            address = _role_address(role, name, nth)
        elif css:
            address = "css:" + css
        else:
            address = f"h:{index}"
        built.append({
            "handle": f"h:{index}",
            "index": index,
            "address": address,
            "tag": clip(_require_str(item, "tag"), 40),
            "role": role,
            "name": name,
            "text": clip(_require_str(item, "text")),
            "id": element_id,
            "testid": testid,
            "href": _require_str(item, "href")[:500],
            "visible": _require_bool(item, "visible"),
            "enabled": _require_bool(item, "enabled"),
            "in_viewport": _require_bool(item, "in_viewport"),
            "obscured": _require_bool(item, "obscured"),
            "box": _box(item),
            "parent_tag": clip(_require_str(item, "parent_tag"), 40),
            "locators": locators,
        })
    reported = raw.get("total", len(built))
    if isinstance(reported, bool) or not isinstance(reported, int) or reported < len(built):
        reported = len(built)
    page = [element for element in built if start <= element["index"] < start + limit]
    truncated = bool(raw.get("truncated")) or len(built) < reported or start + len(page) < len(built) or start + len(page) < reported
    return {"elements": page, "total": reported, "truncated": truncated, "start": start, "limit": limit, "collected": len(built)}


def _check_page(start: int, limit: int, limit_max: int) -> None:
    if type(start) is not int or start < 0 or start > 100000:
        raise InspectError("start must be an integer from 0 to 100000", "pass --start as a whole number")
    if type(limit) is not int or limit < 1 or limit > limit_max:
        raise InspectError(f"limit must be an integer from 1 to {limit_max}", "lower --limit and page with --start")


def _check_threshold(threshold: float) -> None:
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(float(threshold)):
        raise InspectError("threshold must be a number from 0 to 1", "pass --threshold 1 for containment, or a lower score")
    if not 0 <= float(threshold) <= 1:
        raise InspectError("threshold must be a number from 0 to 1", "pass --threshold 1 for containment, or a lower score")


def field_score(element: dict, query: str) -> tuple[float, str | None]:
    best = 0.0
    matched = None
    for key in ("name", "text", "id", "testid", "role"):
        value = element.get(key) or ""
        if not value:
            continue
        score = similarity(query, value)
        if score > best:
            best = score
            matched = key
    return best, matched


def _role_ok(element: dict, role: str) -> bool:
    return not role or str(element.get("role") or "").lower() == role.lower()


def suggest(elements: list, query: str, limit: int = SUGGESTIONS) -> list:
    if not query:
        return []
    ranked = []
    for element in elements:
        score, _matched = field_score(element, query)
        if score > 0:
            ranked.append((score, element))
    ranked.sort(key=lambda pair: (-pair[0], pair[1].get("index", 0)))
    return [{
        "address": element["address"], "handle": element["handle"], "name": element.get("name") or "",
        "role": element.get("role") or "", "score": score,
    } for score, element in ranked[:limit]]


def _view(element: dict) -> dict:
    item = dict(element)
    item.setdefault("role", "")
    item.setdefault("name", "")
    item.setdefault("text", "")
    item.setdefault("id", "")
    item.setdefault("testid", "")
    if type(item.get("index")) is not int:
        item["index"] = 0
    return item


def locate(elements: list, *, query: str = "", role: str = "", threshold: float = THRESHOLD_DEFAULT,
           start: int = 0, limit: int = PAGE_LIMIT_DEFAULT, unique: bool = False) -> dict:
    _check_page(start, limit, PAGE_LIMIT_MAX)
    _check_threshold(threshold)
    chosen = [_view(element) for element in elements if _role_ok(element, role)]
    if query:
        scored = []
        for element in chosen:
            score, matched = field_score(element, query)
            if score + 1e-9 >= float(threshold):
                item = dict(element)
                item["score"] = score
                item["matched"] = matched
                scored.append(item)
        query_lower = query.lower()
        scored.sort(key=lambda element: (
            -element["score"],
            0 if (element.get("name") or "").lower() == query_lower else 1,
            unit_len(element.get("name") or ""),
            element["index"],
        ))
    else:
        scored = []
        for element in chosen:
            item = dict(element)
            item["score"] = None
            item["matched"] = None
            scored.append(item)
    total = len(scored)
    page = scored[start:start + limit]
    next_start = start + len(page)
    if next_start >= total:
        next_start = None
    payload = {
        "schema": SCHEMA_INSPECT,
        "ok": True,
        "operation": "locate",
        "pagination": {"start": start, "limit": limit, "returned": len(page), "total": total, "next_start": next_start},
        "items": page,
        "hint": _locate_hint(query, unique, total, next_start),
    }
    if query and total == 0:
        payload.update({
            "ok": False,
            "stage": "input",
            "error": "no element matches",
            "hint": "lower --threshold, or reuse a suggest address. count lists role totals without element bodies",
            "suggestions": suggest(chosen if role else elements, query),
        })
        return payload
    if unique and query and total:
        top = scored[0]["score"]
        tied = [element for element in scored if element["score"] == top]
        if len(tied) > 1:
            shown = tied[:limit]
            payload.update({
                "ok": False,
                "stage": "input",
                "error": "more than one element shares the top score",
                "hint": "pass one address to describe; do not guess",
                "items": shown,
                "suggestions": suggest_from(tied),
            })
            payload["pagination"] = {
                "start": 0, "limit": limit, "returned": len(shown), "total": len(tied), "next_start": None,
            }
            return payload
        payload["items"] = scored[:1]
        payload["pagination"] = {"start": 0, "limit": limit, "returned": 1, "total": 1, "next_start": None}
        payload["hint"] = "unique top score; lower scores were omitted. Omit --unique to see the whole page"
    return payload


def suggest_from(elements: list) -> list:
    return [{
        "address": element["address"], "handle": element["handle"], "name": element.get("name") or "",
        "role": element.get("role") or "", "score": element.get("score"),
    } for element in elements[:SUGGESTIONS]]


def _locate_hint(query: str, unique: bool, total: int, next_start: int | None) -> str:
    if not query:
        extra = f" Pass --start {next_start} for the next page." if next_start is not None else ""
        return "pass --query to rank by longest-common-substring similarity." + extra
    if next_start is not None:
        return f"showing a page of {total}. Pass --start {next_start} for the next page, or count for totals only"
    return f"{total} match(es). describe one address to read a single control"


def count_elements(elements: list, *, query: str = "", role: str = "", threshold: float = THRESHOLD_DEFAULT) -> dict:
    _check_threshold(threshold)
    chosen = [_view(element) for element in elements if _role_ok(element, role)]
    if query:
        matched = []
        for element in chosen:
            score, _field = field_score(element, query)
            if score + 1e-9 >= float(threshold):
                matched.append(element)
        chosen = matched
    by_role: dict[str, int] = {}
    visible = enabled = 0
    for element in chosen:
        key = element.get("role") or ""
        by_role[key] = by_role.get(key, 0) + 1
        visible += 1 if element.get("visible") else 0
        enabled += 1 if element.get("enabled") else 0
    return {
        "schema": SCHEMA_INSPECT,
        "ok": True,
        "operation": "count",
        "total": len(chosen),
        "visible": visible,
        "enabled": enabled,
        "by_role": {key: by_role[key] for key in sorted(by_role)},
        "hint": "locate --start 0 --limit 20 returns one page of controls; count does not",
    }


def decode_address(value: str) -> str:
    if re.search(r"%(?![0-9A-Fa-f]{2})", value):
        raise InspectError("role address has a bad percent escape", "copy the address from observe or locate")
    return urllib.parse.unquote(value)


def _split_role_address(value: str) -> tuple[str, str, int]:
    match = _ROLE_ADDRESS.fullmatch(value)
    if not match:
        raise InspectError("role address must look like role:button/Save%20draft#0", "copy an address from locate or observe")
    role, name, nth = match.groups()
    return decode_address(role), decode_address(name), int(nth)


def stored_nth(elements: list, element: dict) -> int:
    for locator in element.get("locators") or []:
        if locator.get("kind") == "role" and type(locator.get("nth")) is int:
            return locator["nth"]
    return _role_nth(elements, element)


def _by_role_name(elements: list, role: str, name: str, nth: int | None) -> list[tuple[dict, str]]:
    found = []
    for element in elements:
        if (element.get("role") or "").lower() == role.lower() and (element.get("name") or "") == name:
            if nth is None or stored_nth(elements, element) == nth:
                found.append((element, "role"))
    return found


def _role_nth(elements: list, element: dict) -> int:
    nth = 0
    for other in elements:
        if other is element or other.get("handle") == element.get("handle"):
            return nth
        if (other.get("role"), other.get("name")) == (element.get("role"), element.get("name")):
            nth += 1
    return nth


def resolve_target(elements: list, target: str) -> dict:
    text = (target or "").strip()
    if not text:
        raise InspectError("target is empty", "pass an address from locate, such as id:save-draft")
    if re.fullmatch(r"0x[0-9A-Fa-f]+", text):
        raise InspectError(
            "memory addresses are not element addresses",
            "use id:, testid:, role:, css:, or a snapshot h:N handle",
        )
    views = [_view(element) for element in elements]
    kind, matches = _match_target(views, text)
    if len(matches) == 1:
        return {"ok": True, "element": matches[0], "resolved_as": kind}
    if len(matches) > 1:
        return {
            "schema": SCHEMA_INSPECT, "ok": False, "operation": "describe", "stage": "input",
            "error": "target matches more than one element",
            "hint": "pass one full address, including the role nth",
            "suggestions": [{
                "address": element["address"], "handle": element["handle"], "name": element.get("name") or "",
                "role": element.get("role") or "", "score": None,
            } for element in matches[:SUGGESTIONS]],
        }
    folded = _casefold_name(views, text) if kind == "bare" else []
    if len(folded) == 1:
        return {"ok": True, "element": folded[0], "resolved_as": "name-casefold"}
    return {
        "schema": SCHEMA_INSPECT, "ok": False, "operation": "describe", "stage": "input",
        "error": "target is not in this snapshot",
        "hint": "h:N is valid only in the snapshot that minted it; reuse an address or run observe again",
        "suggestions": suggest(views, text),
    }


def _casefold_name(elements: list, text: str) -> list:
    lowered = text.lower()
    return [element for element in elements if (element.get("name") or "").lower() == lowered or (element.get("id") or "").lower() == lowered]


def _match_target(elements: list, text: str) -> tuple[str, list]:
    if text.startswith("h:"):
        return "handle", [element for element in elements if element.get("handle") == text]
    if text.startswith("id:"):
        return "id", [element for element in elements if element.get("id") == text[3:]]
    if text.startswith("testid:"):
        return "testid", [element for element in elements if element.get("testid") == text[7:]]
    if text.startswith("role:"):
        role, name, nth = _split_role_address(text[5:])
        return "role", [element for element, _kind in _by_role_name(elements, role, name, nth)]
    if text.startswith("css:"):
        selector = text[4:]
        return "css", [element for element in elements if element.get("address") == text or _has_selector(element, selector)]
    hash_id = _HASH_ID.fullmatch(text)
    if hash_id:
        return "id", [element for element in elements if element.get("id") == hash_id.group(1)]
    testid = _TESTID_ATTR.fullmatch(text)
    if testid:
        return "testid", [element for element in elements if element.get("testid") == testid.group(1)]
    role_eq = _ROLE_EQ.fullmatch(text)
    if role_eq:
        role, name, nth = role_eq.groups()
        return "role", [element for element, _kind in _by_role_name(elements, role, name, int(nth) if nth is not None else None)]
    getter = _GET_BY_ROLE.fullmatch(text)
    if getter:
        return "role", [element for element, _kind in _by_role_name(elements, getter.group(1), getter.group(2), None)]
    quoted = _QUOTED_ROLE.fullmatch(text)
    if quoted:
        return "role", [element for element, _kind in _by_role_name(elements, quoted.group(1), quoted.group(2), None)]
    equals = _EQ_ID.fullmatch(text)
    if equals:
        key = "id" if equals.group(1) == "id" else "testid"
        return key, [element for element in elements if element.get(key) == equals.group(2)]
    exact = [element for element in elements if element.get("id") == text]
    if exact:
        return "id", exact
    exact = [element for element in elements if element.get("testid") == text]
    if exact:
        return "testid", exact
    exact = [element for element in elements if element.get("address") == text]
    if exact:
        return "address", exact
    return "bare", [element for element in elements if element.get("name") == text]


def _has_selector(element: dict, selector: str) -> bool:
    return any(locator.get("selector") == selector for locator in element.get("locators") or [])


def element_line(element: dict, *, marker: bool = False) -> str:
    score = element.get("score")
    score_text = "" if not isinstance(score, (int, float)) or isinstance(score, bool) else f" score={score:.6f}"
    mark = "* " if marker else ""
    name = element.get("name") or ""
    return f"{mark}{element.get('handle')} {element.get('role')} \"{name}\" {element.get('address')}{score_text}"


def describe_element(elements: list, target: str, *, context: int = CONTEXT_DEFAULT) -> dict:
    if type(context) is not int or not 0 <= context <= CONTEXT_MAX:
        raise InspectError(f"context must be an integer from 0 to {CONTEXT_MAX}", "pass --context 1 for one neighbor on each side")
    resolved = resolve_target(elements, target)
    if not resolved["ok"]:
        resolved["operation"] = "describe"
        return resolved
    element = resolved["element"]
    position = next(index for index, item in enumerate(elements) if item.get("handle") == element.get("handle"))
    lines = [
        element_line(elements[index], marker=index == position)
        for index in range(max(0, position - context), min(len(elements), position + context + 1))
    ]
    return {
        "schema": SCHEMA_INSPECT,
        "ok": True,
        "operation": "describe",
        "resolved_as": resolved["resolved_as"],
        "item": element,
        "context": lines,
        "hint": (
            f"resolved as {resolved['resolved_as']}. Neighbors are adjacent controls in this snapshot, "
            f"not DOM siblings. Reuse {element.get('address')}"
        ),
    }


def operations() -> dict:
    items = [
        {"name": "observe", "needs": "playwright", "summary": "Passive CDP snapshot, or that snapshot before and after each --step",
         "limit_default": SURVEY_LIMIT_DEFAULT, "limit_max": SURVEY_LIMIT_MAX},
        {"name": "act", "needs": "playwright", "summary": "One declared Playwright action that re-queries a locator",
         "limit_default": None, "limit_max": None},
        {"name": "pages", "needs": "playwright", "summary": "Discover same-origin pages from a loopback start and give each an emoji",
         "limit_default": None, "limit_max": None},
        {"name": "count", "needs": "snapshot", "summary": "Count matches and roles without element bodies",
         "limit_default": None, "limit_max": None},
        {"name": "locate", "needs": "snapshot", "summary": "Rank controls by longest-common-substring similarity and page them",
         "limit_default": PAGE_LIMIT_DEFAULT, "limit_max": PAGE_LIMIT_MAX},
        {"name": "describe", "needs": "snapshot", "summary": "Return one control, its locators, and a few neighbor lines",
         "limit_default": CONTEXT_DEFAULT, "limit_max": CONTEXT_MAX},
        {"name": "compare", "needs": "snapshot", "summary": "Compare two observe snapshots by section relation and counts",
         "limit_default": None, "limit_max": None},
        {"name": "reduce", "needs": "snapshot", "summary": "Reduce a recorded observe run to replayable steps and a press log",
         "limit_default": None, "limit_max": None},
        {"name": "replay", "needs": "playwright", "summary": "Replay the reduced steps of a recorded observe run",
         "limit_default": None, "limit_max": None},
        {"name": "operations", "needs": "none", "summary": "List these commands",
         "limit_default": None, "limit_max": None},
    ]
    return {
        "schema": SCHEMA_INSPECT, "ok": True, "operation": "operations", "items": items,
        "actions": [_action_catalog(name) for name in sorted(STEP_ACTIONS)],
        "hint": "observe, locate, and act are separate. count before locate. steps re-query an address and reject h:N. Primary is Playwright ControlOrMeta",
    }


def emulation_label(profile: str) -> dict:
    """Phone profiles are Playwright device descriptors, never a physical device."""
    device = PROFILES[profile]
    if device:
        return {"emulation": True, "emulated_device": device, "real_device": False}
    return {"emulation": False, "emulated_device": None, "real_device": False}


def parse_viewport(text: str) -> dict:
    match = VIEWPORT_RE.fullmatch((text or "").strip())
    if not match:
        raise InspectError("viewport must look like 390x844", "pass width x height, each from 1 to 99999")
    width, height = int(match.group(1)), int(match.group(2))
    if width > 8192 or height > 8192:
        raise InspectError("viewport is larger than 8192 on one side", "pass a smaller width x height")
    return {"width": width, "height": height}


def viewport_source_for(profile: str, headed: bool, viewport_flag: dict | None) -> str:
    if viewport_flag is not None:
        return "flag"
    if PROFILES[profile]:
        return "device_descriptor"
    if headed:
        return "headed_window"
    return "desktop_default"


def resolve_key(key: str) -> str:
    """Map Primary to Playwright's ControlOrMeta. The OS choice stays in Playwright."""
    parts = []
    for part in key.split("+"):
        if part == "Primary":
            parts.append("ControlOrMeta")
        elif part == "Ctrl":
            parts.append("Control")
        elif part == "Command":
            parts.append("Meta")
        else:
            parts.append(part)
    return "+".join(parts)


def _action_catalog(action: str) -> dict:
    support, reason = action_support(action, has_touch=True)
    item = {"name": action, "support": support, "note": reason}
    if action == "tap" or action in TOUCH_GESTURES:
        item["without_has_touch"] = action_support(action, has_touch=False)[0]
    if action == "tap":
        item["note"] = "tap is supported on Chromium, Firefox, and WebKit only when the context hasTouch is true"
    return item


def action_support(action: str, *, has_touch: bool) -> tuple[dict, str | None]:
    browsers = ("chromium", "firefox", "webkit")
    if action in TOUCH_GESTURES:
        if not has_touch:
            return (
                {name: "unsupported" for name in browsers},
                f"{action} needs a hasTouch context; a mouse event was not substituted",
            )
        return {
            "chromium": "supported",
            "firefox": "unsupported",
            "webkit": "unsupported",
        }, TOUCH_ENGINE_LIMIT
    if action == "tap" and not has_touch:
        return {name: "unsupported" for name in browsers}, TAP_NEEDS_TOUCH
    if action == "settle":
        return {
            "chromium": "supported",
            "firefox": "unsupported",
            "webkit": "unsupported",
        }, SETTLE_UNSUPPORTED
    return {name: "supported" for name in browsers}, None


def _check_key(key: str) -> None:
    parts = (key or "").split("+")
    if not key or len(parts) > 4 or any(not part for part in parts):
        raise InspectError("key must look like Enter or Primary+k", "use Playwright key names, plus Primary for the platform modifier")
    *mods, main = parts
    for mod in mods:
        if mod not in KEY_MODIFIERS:
            raise InspectError(f"unknown modifier {mod}", "use Primary, Control, Alt, Shift, or Meta")
    if main in KEY_MODIFIERS or not re.fullmatch(r"[A-Za-z0-9]+", main):
        raise InspectError("key combination needs a non-modifier key", "for example Primary+k or Enter")


def _read_text_file(path: Path) -> str:
    if not path.is_file():
        raise InspectError("value file is not a file", "pass file:PATH to a UTF-8 text file. Do not put a secret in the command arguments")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise InspectError("value file could not be read", "choose a readable UTF-8 text file") from exc
    if len(data) > MAX_VALUE_CHARS:
        raise InspectError("value file is too long", f"the limit is {MAX_VALUE_CHARS} bytes")
    try:
        return data.decode("utf-8")
    except UnicodeError as exc:
        raise InspectError("value file is not UTF-8 text", "type and fill read text. set-files passes a path to Playwright") from exc


def load_action_value(raw: str) -> dict:
    """Read a typed value from the environment or a file. The value is not returned in JSON."""
    if raw.startswith("env:"):
        name = raw[4:]
        if not ENV_NAME.fullmatch(name):
            raise InspectError("environment variable name is not valid", "use env:NAME with a shell-style name")
        if name not in os.environ:
            raise InspectError(
                f"environment variable {name} is not set",
                "export the value in the environment. Do not put a secret in the command arguments",
            )
        value = os.environ[name]
        if len(value) > MAX_VALUE_CHARS:
            raise InspectError("environment value is too long", f"the limit is {MAX_VALUE_CHARS} characters")
        return {"source": "env", "name": name, "value": value}
    if raw.startswith("file:"):
        return {"source": "file", "name": None, "value": _read_text_file(Path(raw[5:]))}
    if len(raw) > MAX_VALUE_CHARS:
        raise InspectError("value is too long", f"the limit is {MAX_VALUE_CHARS} characters. Prefer env:NAME or file:PATH")
    return {"source": "cli", "name": None, "value": raw}


def load_file_path(raw: str) -> dict:
    """Pass a filesystem path to Playwright. File contents are not copied into the result."""
    if raw.startswith("env:"):
        raise InspectError("set-files takes a path", "pass the path, or file:PATH. Contents are not written to the output")
    source = "file" if raw.startswith("file:") else "cli"
    path_text = raw[5:] if raw.startswith("file:") else raw
    path = Path(path_text)
    if not path.is_file():
        raise InspectError("set-files path is not a file", "pass the file path. Contents are not copied into the output")
    return {"source": source, "path": str(path)}


def _parse_signed_pair(text: str, action: str) -> tuple[int, int]:
    coords = (text or "").split(",", 1)
    if len(coords) != 2:
        raise InspectError(f"{action} needs DX,DY", "use two integers separated by a comma")
    try:
        dx = int(coords[0].strip(), 10)
        dy = int(coords[1].strip(), 10)
    except ValueError as exc:
        raise InspectError(f"{action} needs integer DX and DY", f"example: {action}:id:card=0,400") from exc
    if abs(dx) > 20000 or abs(dy) > 20000:
        raise InspectError(f"{action} delta is too large", "keep DX and DY within 20000")
    if dx == 0 and dy == 0:
        raise InspectError(f"{action} delta is zero", "pass a non-zero DX,DY. A mouse event was not substituted")
    return dx, dy


def _parse_long_press_ms(spec: str | None) -> int:
    if spec is None or spec == "":
        return LONG_PRESS_DEFAULT_MS
    if not re.fullmatch(r"[1-9][0-9]*", spec.strip()):
        raise InspectError(
            "long-press duration must be a whole number of milliseconds",
            "example: long-press:id:card=700",
        )
    duration = int(spec.strip())
    if duration < LONG_PRESS_MIN_MS or duration > LONG_PRESS_MAX_MS:
        raise InspectError(
            "long-press duration must be from 500 to 3000 milliseconds",
            "a shorter press is a tap. Pass long-press:LOCATOR=700",
        )
    return duration


FRAME_ADDRESS = re.compile(r"frame:([1-9]\d*)>")  # frame:N>ADDRESS: the Nth child frame of sections.frames.items, then an address inside it


def _frame_prefix(text: str) -> tuple[str, str]:
    """``("frame:2>", "id:save")`` for an address inside a child frame; ``("", text)`` otherwise."""
    found = FRAME_ADDRESS.match(text or "")
    return (found.group(0), text[found.end():]) if found else ("", text or "")


def _split_locator_value(rest: str) -> tuple[str, str | None]:
    if _frame_prefix(rest)[1].startswith("css:"):
        index = rest.rfind("=")
    else:
        index = rest.find("=")
    if index < 0:
        return rest, None
    return rest[:index], rest[index + 1:]


def _require_locator(text: str) -> str:
    locator = (text or "").strip()
    prefix, inner = _frame_prefix(locator)
    if prefix:
        return prefix + _require_locator(inner)
    if not locator:
        raise InspectError("this step needs a locator", "pass id:, testid:, role:, or css:")
    if locator.startswith("h:"):
        raise InspectError("a step does not accept a snapshot ordinal", "pass id:, testid:, role:, or css: so the control is queried again")
    if locator.startswith("id:"):
        if not SAFE.fullmatch(locator[3:]):
            raise InspectError("id locator has unsafe characters", "use the id: value from observe")
        return locator
    if locator.startswith("testid:"):
        if not SAFE.fullmatch(locator[7:]):
            raise InspectError("testid locator has unsafe characters", "use the testid: value from observe")
        return locator
    if locator.startswith("css:"):
        if not locator[4:] or "javascript:" in locator.lower():
            raise InspectError("css locator cannot carry a script URL", "pass a CSS selector")
        return locator
    if locator.startswith("role:"):
        _split_role_address(locator[5:])
        return locator
    raise InspectError("locator must be id:, testid:, role:, or css:", "observe prints those addresses; h:N is not accepted")


def _blank_step(action: str) -> dict:
    return {
        "action": action,
        "locator": None,
        "to": None,
        "key": None,
        "url": None,
        "viewport": None,
        "wait": None,
        "secret": None,
        "dx": None,
        "dy": None,
        "value_source": None,
        "value_name": None,
        "select_mode": None,
        "file_path": None,
    }


def parse_step(text: str) -> dict:
    """Parse one ``--step`` token into an action that re-queries locators on each call."""
    raw = (text or "").strip()
    match = re.fullmatch(r"([a-z][a-z0-9-]*)(?::([\s\S]*))?", raw)
    if not match:
        raise InspectError("step must start with an action name", "for example click:id:save or type:id:search=env:SEARCH")
    action, rest = match.group(1), match.group(2)
    if action not in STEP_ACTIONS:
        raise InspectError(
            f"unknown step action {action}",
            "use the stage 1-2 vocabulary: keyboard, mouse, form, page, and touch actions",
        )
    step = _blank_step(action)
    rest = "" if rest is None else rest
    if action in {"back", "forward", "reload", "settle"}:
        if rest:
            raise InspectError(f"{action} does not take an argument", f"pass --step {action}")
        return step
    if action == "goto":
        step["url"] = loopback_target(rest)
        return step
    if action == "resize":
        step["viewport"] = parse_viewport(rest)
        return step
    if action == "scroll":
        coords = rest.split(",", 1)
        if len(coords) != 2:
            raise InspectError("scroll needs scroll:DX,DY", "use two integers separated by a comma")
        try:
            dx = int(coords[0].strip(), 10)
            dy = int(coords[1].strip(), 10)
        except ValueError as exc:
            raise InspectError("scroll needs integer DX and DY", "example: scroll:0,400") from exc
        if abs(dx) > 20000 or abs(dy) > 20000:
            raise InspectError("scroll delta is too large", "keep DX and DY within 20000")
        step["dx"] = dx
        step["dy"] = dy
        return step
    if action == "long-press":
        locator, spec = _split_locator_value(rest)
        step["locator"] = _require_locator(locator)
        step["duration_ms"] = _parse_long_press_ms(spec)
        return step
    if action in TOUCH_GESTURES:
        locator, spec = _split_locator_value(rest)
        step["locator"] = _require_locator(locator)
        if spec is None:
            if action == "swipe":
                step["dx"], step["dy"] = SWIPE_DEFAULT_DX, SWIPE_DEFAULT_DY
            else:
                step["dx"], step["dy"] = TOUCH_SCROLL_DEFAULT_DX, TOUCH_SCROLL_DEFAULT_DY
        else:
            step["dx"], step["dy"] = _parse_signed_pair(spec, action)
        return step
    if action == "wait":
        step["wait"] = _parse_wait(rest)
        if step["wait"]["kind"] == "locator":
            step["locator"] = step["wait"]["locator"]
        return step
    if action in {"press", "shortcut"}:
        if _frame_prefix(rest)[1].startswith(("id:", "testid:", "role:", "css:")):
            locator, key = _split_locator_value(rest)
            step["locator"] = _require_locator(locator)
            if not key:
                raise InspectError(f"{action} needs a key", "for example press:id:search=Enter or shortcut:Primary+k")
        else:
            key = rest
        _check_key(key)
        step["key"] = key
        return step
    if action == "drag":
        locator, target = _split_locator_value(rest)
        step["locator"] = _require_locator(locator)
        if not target:
            raise InspectError("drag needs a target locator", "for example drag:id:source=id:drop")
        step["to"] = _require_locator(target)
        return step
    if action == "set-files":
        locator, spec = _split_locator_value(rest)
        step["locator"] = _require_locator(locator)
        if spec is None:
            raise InspectError("set-files needs a path", "pass set-files:id:upload=file:PATH. Contents are not copied into the output")
        loaded = load_file_path(spec)
        step["file_path"] = loaded["path"]
        step["value_source"] = loaded["source"]
        step["secret"] = loaded["path"]
        return step
    if action in VALUE_ACTIONS:
        locator, spec = _split_locator_value(rest)
        step["locator"] = _require_locator(locator)
        if spec is None:
            raise InspectError(f"{action} needs a value", "pass =text, =env:NAME, or =file:PATH. The value is redacted in the output")
        mode = "label"
        if action == "select":
            if spec.startswith("label:"):
                mode, spec = "label", spec[6:]
            elif spec.startswith("value:"):
                mode, spec = "value", spec[6:]
        loaded = load_action_value(spec)
        step["select_mode"] = mode if action == "select" else None
        step["secret"] = loaded["value"]
        step["value_source"] = loaded["source"]
        step["value_name"] = loaded.get("name")
        return step
    step["locator"] = _require_locator(rest)
    return step


def _parse_wait(rest: str) -> dict:
    if rest.startswith("timeout:"):
        number = rest[8:]
        if not re.fullmatch(r"[1-9][0-9]*", number):
            raise InspectError("wait timeout must be a positive whole number of milliseconds", "for example wait:timeout:50")
        value = int(number)
        if value > 120000:
            raise InspectError("wait timeout must be at most 120000", "pass a shorter wait:timeout")
        return {"kind": "timeout", "timeout_ms": value}
    if rest in PAGE_LOAD_STATES:
        return {"kind": "load", "state": rest}
    if _frame_prefix(rest)[1].startswith(("id:", "testid:", "role:", "css:")):
        locator, state = _split_locator_value(rest)
        state = state or "visible"
        if state not in LOCATOR_STATES:
            raise InspectError("wait state must be attached, detached, visible, or hidden", "for example wait:id:results or wait:id:results=hidden")
        return {"kind": "locator", "locator": _require_locator(locator), "state": state}
    raise InspectError(
        "wait needs a locator, a load state, or timeout:N",
        "for example wait:id:results, wait:load, or wait:timeout:50",
    )


def act_arguments_to_step(action: str, locator: str, text: str | None, text_env: str | None,
                          text_file: str | None, to: str | None, timeout_ms: int) -> dict:
    """Build the same step record the observe ``--step`` grammar uses."""
    if action == "wait_for_timeout":
        return parse_step(f"wait:timeout:{timeout_ms}")
    supplied = []
    if text is not None:
        supplied.append(text)
    if text_env:
        supplied.append(f"env:{text_env}")
    if text_file:
        supplied.append(f"file:{text_file}")
    if len(supplied) > 1:
        raise InspectError("pass only one of --text, --text-env, and --text-file", "secrets belong in the environment or a file, and are redacted in the output")
    value = supplied[0] if supplied else None
    if action in {"back", "forward", "reload", "settle"}:
        return parse_step(action)
    if action == "goto":
        if value is None:
            raise InspectError("goto needs a loopback URL", "pass --text with the http://127.0.0.1:PORT/path destination")
        return parse_step(f"goto:{value}")
    if action == "resize":
        if value is None:
            raise InspectError("resize needs WIDTHxHEIGHT", "pass --text 390x844. A viewport is not a physical device")
        return parse_step(f"resize:{value}")
    if action == "drag":
        if not to:
            raise InspectError("drag needs --to", "pass the destination id:, testid:, role:, or css: locator")
        return parse_step(f"drag:{locator}={to}")
    if action in {"press", "shortcut"}:
        if value is None:
            raise InspectError(f"{action} needs a key", "pass --text Enter or --text Primary+k")
        if locator:
            return parse_step(f"{action}:{locator}={value}")
        return parse_step(f"{action}:{value}")
    if action == "wait":
        if locator:
            suffix = f"={value}" if value else ""
            return parse_step(f"wait:{locator}{suffix}")
        if value is None:
            raise InspectError("wait needs a locator, a load state, or a timeout", "pass --locator id:results, or use wait_for_timeout")
        return parse_step(f"wait:{value}")
    if action in VALUE_ACTIONS or action == "set-files":
        if value is None:
            raise InspectError(f"{action} needs a value", "pass --text, --text-env, or --text-file. The value is redacted in the output")
        return parse_step(f"{action}:{locator}={value}")
    if action in TOUCH_GESTURES:
        if not locator:
            raise InspectError(f"{action} needs a locator", "pass id:, testid:, role:, or css:")
        if value is None:
            return parse_step(f"{action}:{locator}")
        return parse_step(f"{action}:{locator}={value}")
    if action not in STEP_ACTIONS:
        raise InspectError(f"unknown action {action}", "use the stage 1-2 vocabulary")
    if not locator:
        raise InspectError(f"{action} needs a locator", "pass id:, testid:, role:, or css:")
    return parse_step(f"{action}:{locator}")


def publish_step(step: dict, outcome: dict, *, url_before: str, url_after: str, index: int) -> dict:
    """Step record safe to embed in JSON. Typed values are not included."""
    record = {
        "index": index,
        "action": step["action"],
        "status": outcome["status"],
        "locator": step.get("locator") or "",
        "url_before": strip_userinfo(url_before),
        "url_after": strip_userinfo(url_after),
        "page_js_called": bool(outcome.get("page_js_called")),
        "support": outcome.get("support") or {},
        "input": outcome.get("input") or "none",
    }
    if step.get("locator"):
        record["target"] = step["locator"]
    elif step["action"] == "scroll" and step.get("dx") is not None:
        record["target"] = f"{step['dx']},{step['dy']}"
    if step.get("to"):
        record["to"] = step["to"]
    if step.get("key"):
        record["key_requested"] = step["key"]
        record["key"] = outcome.get("key_resolved") or resolve_key(step["key"])
        if "Primary" in step["key"].split("+"):
            record["primary"] = "ControlOrMeta"
            record["primary_owner"] = "playwright"
    if step.get("value_source"):
        record["value_recorded"] = False
        record["value_source"] = step["value_source"]
        if step.get("value_name"):
            record["value_name"] = step["value_name"]
        if step.get("secret") is not None:
            record["value_fingerprint"] = storage_fingerprint(step["secret"])["sha256"]
    if step.get("select_mode"):
        record["select_by"] = step["select_mode"]
    if step.get("wait"):
        record["wait"] = {key: value for key, value in step["wait"].items() if key != "locator"}
    if step.get("viewport"):
        record["viewport"] = step["viewport"]
    if step.get("duration_ms") is not None:
        record["duration_ms"] = step["duration_ms"]
    if step["action"] in TOUCH_GESTURES and step.get("dx") is not None:
        record["dx"] = step["dx"]
        record["dy"] = step["dy"]
    if outcome.get("reason"):
        record["reason"] = outcome["reason"]
    if outcome.get("unsupported_reason"):
        record["unsupported_reason"] = outcome["unsupported_reason"]
    if outcome.get("scroll_y") is not None:
        record["scroll_y"] = outcome["scroll_y"]
    if "quiet" in outcome:
        record["quiet"] = bool(outcome["quiet"])
    if step["action"] == "goto" and step.get("url"):
        record["url"] = strip_userinfo(step["url"])
    if outcome.get("press"):
        record["press"] = outcome["press"]
    if step["action"] == "click" and outcome["status"] == "done":
        record["hint"] = "network and console on the following snapshot start after the previous snapshot; query-only and fragment-only navigation is intentionally indistinguishable in saved URLs"
    return record


PRESS_POINTER = {
    "click": ("click", "left"),
    "dblclick": ("dblclick", "left"),
    "rightclick": ("click", "right"),
    "tap": ("tap", None),
    "submit": ("click", "left"),
    "check": ("click", "left"),
    "uncheck": ("click", "left"),
}
SCHEMA_REPLAY = "btk-page-replay/1"


def note_press(page, step: dict) -> dict | None:
    """Record the press that is about to be sent. The locator is re-queried; the point is the integer box centre."""
    action = step["action"]
    if action in {"press", "shortcut"}:
        return {
            "event": "keydown",
            "key": step.get("key") or "",
            "locator": step.get("locator") or "",
            "button": None,
            "x": None,
            "y": None,
            "point_source": "keyboard",
        }
    if action not in PRESS_POINTER:
        return None
    event, button = PRESS_POINTER[action]
    press = {
        "event": event,
        "key": None,
        "locator": step.get("locator") or "",
        "button": button,
        "x": None,
        "y": None,
        "point_source": "unavailable",
    }
    locator = step.get("locator") or ""
    if not locator:
        return press
    try:
        found, _calls = _action_locator(page, locator)
        box = found.bounding_box()
    except Exception:
        box = None
    if isinstance(box, dict) and box.get("width") and box.get("height"):
        press["x"] = int(box["x"] + box["width"] / 2)
        press["y"] = int(box["y"] + box["height"] / 2)
        press["point_source"] = "locator_box_center"
    return press


def read_run(path: str) -> dict:
    file = Path(path)
    if not file.is_file():
        raise InspectError(f"run not found: {path}", "run observe --step --out this path first")
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InspectError("run is not JSON", "pass a btk-page-observe-run/1 file from observe --step") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA_RUN:
        raise InspectError("run schema is not btk-page-observe-run/1", "pass the file written by observe --step")
    if not isinstance(data.get("steps"), list) or not isinstance(data.get("observations"), list):
        raise InspectError("run has no steps or observations", "pass a complete observe --step file")
    return data


def step_token(step: dict) -> str:
    """Turn one recorded public step back into the --step token that can replay it."""
    if not isinstance(step, dict):
        raise InspectError("step is not an object", "pass a btk-page-observe-run/1 file")
    action = step.get("action")
    if not isinstance(action, str) or action not in STEP_ACTIONS:
        raise InspectError(f"unknown recorded action {action}", "the run must come from observe --step")
    if action not in VALUE_ACTIONS and step.get("locator") is not None and not isinstance(step["locator"], str):
        raise InspectError("recorded locator is not text", "re-run observe --step")
    if action in {"back", "forward", "reload", "settle"}:
        return action
    if action == "goto":
        url = step.get("url")
        if not isinstance(url, str) or not url:
            raise InspectError("goto step has no recorded URL", "re-run observe --step so the destination is stored")
        return f"goto:{url}"
    if action == "resize":
        viewport = step.get("viewport")
        if not isinstance(viewport, dict):
            raise InspectError("resize step has no recorded viewport", "re-run observe --step so the destination is stored")
        width, height = viewport.get("width"), viewport.get("height")
        if type(width) is not int or type(height) is not int:
            raise InspectError("resize step has no recorded viewport", "re-run observe --step")
        return f"resize:{width}x{height}"
    if action == "scroll":
        target = step.get("target")
        if not isinstance(target, str) or "," not in target:
            raise InspectError("scroll step has no recorded delta", "re-run observe --step")
        return f"scroll:{target}"
    if action == "wait":
        wait = step.get("wait")
        if not isinstance(wait, dict):
            raise InspectError("wait step cannot be reduced", "re-run observe --step")
        kind = wait.get("kind")
        if kind == "timeout" and type(wait.get("timeout_ms")) is int:
            return f"wait:timeout:{wait['timeout_ms']}"
        if kind == "load" and isinstance(wait.get("state"), str) and wait["state"] in PAGE_LOAD_STATES:
            return f"wait:{wait['state']}"
        if kind == "locator" and step.get("locator"):
            state = wait.get("state")
            if not isinstance(state, str) or state not in LOCATOR_STATES:
                raise InspectError("wait step has no valid recorded state", "re-run observe --step")
            locator = _require_locator(step["locator"])
            # An attribute selector can contain "="; give the parser an explicit state.
            if state == "visible" and "=" not in locator:
                return f"wait:{locator}"
            return f"wait:{locator}={state}"
        raise InspectError("wait step cannot be reduced", "re-run observe --step")
    if action in {"press", "shortcut"}:
        key = step.get("key_requested", step.get("key"))
        if not isinstance(key, str) or not key:
            raise InspectError(f"{action} step has no recorded key", "re-run observe --step")
        if step.get("locator"):
            return f"{action}:{step['locator']}={key}"
        return f"{action}:{key}"
    if action == "drag":
        if not step.get("locator") or not isinstance(step.get("to"), str) or not step["to"]:
            raise InspectError("drag step is missing a locator", "re-run observe --step")
        return f"drag:{step['locator']}={step['to']}"
    if action in VALUE_ACTIONS:
        if step.get("value_source") != "env" or not step.get("value_name"):
            raise InspectError(
                f"{action} value was not kept",
                "replay needs =env:NAME. A literal or file value is redacted and cannot be reduced",
            )
        locator, name = step.get("locator"), step.get("value_name")
        if not isinstance(locator, str) or not locator.strip():
            raise InspectError(f"{action} step has no recorded locator", "re-run observe --step")
        if not isinstance(name, str) or not ENV_NAME.fullmatch(name):
            raise InspectError("environment variable name is not valid", "use env:NAME with a shell-style name")
        locator = _require_locator(locator)
        prefix = ""
        if action == "select":
            mode = step.get("select_by")
            if mode not in ("value", "label"):
                raise InspectError("select step has no valid recorded mode", "re-run observe --step")
            prefix = f"{mode}:"
        return f"{action}:{locator}={prefix}env:{name}"
    if action == "set-files":
        raise InspectError(
            "set-files path was not kept",
            "the recorded run redacts the path, so this step cannot be reduced",
        )
    if action == "long-press":
        if not step.get("locator") or type(step.get("duration_ms")) is not int:
            raise InspectError("long-press step is incomplete", "re-run observe --step")
        return f"long-press:{step['locator']}={step['duration_ms']}"
    if action in TOUCH_GESTURES:
        if not step.get("locator"):
            raise InspectError(f"{action} step has no locator", "re-run observe --step")
        if type(step.get("dx")) is not int or type(step.get("dy")) is not int:
            raise InspectError(f"{action} step has no recorded delta", "re-run observe --step")
        return f"{action}:{step['locator']}={step['dx']},{step['dy']}"
    if not step.get("locator"):
        raise InspectError(f"{action} step has no locator", "re-run observe --step")
    return f"{action}:{step['locator']}"


def reduce_run(data: dict) -> dict:
    """Reduce a recorded observe run to the step tokens and log that can replay it."""
    steps = data.get("steps")
    observations = data.get("observations")
    comparisons = data.get("comparisons")
    steps = steps if isinstance(steps, list) else []
    observations = observations if isinstance(observations, list) else []
    first = observations[0] if observations and isinstance(observations[0], dict) else {}
    environment = first.get("environment") if isinstance(first.get("environment"), dict) else {}
    tokens: list[str] = []
    log: list[str] = []
    blocked: list[dict] = []
    # build_run records one initial snapshot, one per step and one comparison per pair.
    # Reducing tokens does not prove that the recorded run was complete.
    if data.get("schema") != SCHEMA_RUN or data.get("ok") is not True:
        blocked.append({"index": None, "action": None, "reason": "source run did not complete"})
    if not steps:
        blocked.append({"index": None, "action": None, "reason": "no recorded steps"})
    if len(observations) != len(steps) + 1 or any(
        not isinstance(item, dict) or item.get("schema") != SCHEMA_OBSERVE or item.get("ok") is not True
        for item in observations
    ):
        blocked.append({"index": None, "action": None, "reason": "missing or invalid observations"})
    if not isinstance(comparisons, list) or len(comparisons) != len(steps) or any(
        not isinstance(item, dict) or item.get("schema") != SCHEMA_COMPARE or item.get("ok") is not True
        for item in comparisons
    ):
        blocked.append({"index": None, "action": None, "reason": "missing or invalid comparisons"})
    for position, step in enumerate(steps, start=1):
        index = step.get("index") if isinstance(step, dict) else None
        press = step.get("press") if isinstance(step, dict) else None
        point = ""
        if isinstance(press, dict) and type(press.get("x")) is int and type(press.get("y")) is int:
            point = f" press={press.get('event')}@{press['x']},{press['y']}"
        elif isinstance(press, dict) and press.get("event"):
            point = f" press={press.get('event')}"
        try:
            if isinstance(step, dict):
                if type(index) is not int or index != position:
                    raise InspectError("recorded step index is missing or out of order", "record the complete run again")
                if step.get("status") != "done":
                    raise InspectError("recorded step was not completed", "record the complete run again")
            token = step_token(step)
            # The ordinary grammar already validates non-value actions without I/O.
            # Environment-backed actions were checked above without reading secrets.
            if step["action"] not in VALUE_ACTIONS:
                parse_step(token)
        except InspectError as exc:
            blocked.append({"index": index, "action": step.get("action") if isinstance(step, dict) else None, "reason": exc.error})
            log.append(f"{index} {(step.get('action') if isinstance(step, dict) else '?')} unreproducible: {exc.error}")
            continue
        tokens.append(token)
        status = step.get("status") if isinstance(step, dict) else "?"
        log.append(f"{index} {token} {status}{point}")
    payload = {
        "schema": SCHEMA_REPLAY,
        "ok": bool(tokens) and not blocked,
        "source_schema": SCHEMA_RUN,
        "url": first.get("url"),
        "browser": environment.get("browser"),
        "profile": environment.get("profile"),
        "headless": environment.get("headless"),
        "has_touch": environment.get("has_touch"),
        "viewport": environment.get("viewport"),
        "viewport_source": environment.get("viewport_source"),
        "steps": tokens,
        "log": log,
        "unreproducible": blocked,
        "hint": (
            "steps are the --step tokens reduced from the recorded run. "
            "press describes the requested event and, when available, the estimated locator box centre. "
            "A redacted literal or file value is unreproducible and is not guessed"
        ),
    }
    return payload


def replay_text(payload: dict) -> str:
    lines = [
        f"{payload.get('schema')} ok={str(payload.get('ok')).lower()} steps={len(payload.get('steps') or [])}"
    ]
    lines.extend(payload.get("log") or [])
    if payload.get("replay"):
        replay = payload["replay"]
        lines.append(
            f"replay ok={str(replay.get('ok')).lower()} final={replay.get('final_relation')} "
            f"steps_match={str(replay.get('steps_match')).lower()}"
        )
    if payload.get("error"):
        lines.append(f"error: {payload['error']}")
    lines.append(f"hint: {payload.get('hint')}")
    return "\n".join(lines) + "\n"


def _secret_values(step: dict) -> list[str]:
    values = []
    secret = step.get("secret")
    if isinstance(secret, str) and secret:
        values.append(secret)
    path = step.get("file_path")
    if isinstance(path, str) and path:
        values.append(path)
        name = Path(path).name
        if name:
            values.append(name)
    return values


def _wait_quiet(page, client, sent: list, timeout_ms: int) -> bool:
    """True when Chromium went quiet before the timeout. A timeout is a result, not an error.

    readyState past loading comes from Page lifecycle events and Playwright's already-tracked
    domcontentloaded state. DOM mutation events stand in for Stagehand's MutationObserver.
    No page script is installed.
    """
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    deadline = time.monotonic() + max(0, timeout_ms) / 1000
    quiet_s = QUIET_MS / 1000
    state = {"last": time.monotonic(), "ready": False}

    def on_mutation(*_args):
        state["last"] = time.monotonic()

    def on_document(*_args):
        state["ready"] = False
        state["last"] = time.monotonic()

    def on_lifecycle(*args):
        params = args[0] if args else None
        name = str(params.get("name") or "") if isinstance(params, dict) else ""
        if name in {"DOMContentLoaded", "load", "networkAlmostIdle", "networkIdle"}:
            state["ready"] = True

    client.on("DOM.attributeModified", on_mutation)
    client.on("DOM.characterDataModified", on_mutation)
    client.on("DOM.childNodeInserted", on_mutation)
    client.on("DOM.childNodeRemoved", on_mutation)
    client.on("DOM.documentUpdated", on_document)
    client.on("Page.lifecycleEvent", on_lifecycle)
    _cdp_send(client, "Page.enable", {}, sent)
    _cdp_send(client, "Page.setLifecycleEventsEnabled", {"enabled": True}, sent)
    _cdp_send(client, "DOM.enable", {}, sent)
    _cdp_send(client, "DOM.getDocument", {"depth": -1, "pierce": False}, sent)
    state["last"] = time.monotonic()
    while True:
        now = time.monotonic()
        if now >= deadline:
            return False
        if not state["ready"]:
            remaining_ms = max(1, int((deadline - now) * 1000))
            try:
                page.wait_for_load_state("domcontentloaded", timeout=min(50, remaining_ms))
            except PlaywrightTimeout:
                pass
            else:
                state["ready"] = True
        now = time.monotonic()
        if now >= deadline:
            return False
        if state["ready"] and (now - state["last"]) >= quiet_s and (state["last"] + quiet_s) <= deadline:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        page.wait_for_timeout(max(1, int(min(QUIET_POLL_S, remaining) * 1000)))


def _settle_quiet(page, *, cdp_client, cdp_sent: list | None, timeout_ms: int) -> bool:
    """Chromium-only quiet wait. The caller has already rejected other engines."""
    owns = cdp_client is None
    sent = cdp_sent if cdp_sent is not None else []
    client = cdp_client
    if owns:
        try:
            client = page.context.new_cdp_session(page)
        except Exception as exc:
            raise InspectError(
                "settle needs a Chromium CDP session",
                SETTLE_UNSUPPORTED,
                stage="inspect",
            ) from exc
    try:
        return _wait_quiet(page, client, sent, timeout_ms)
    finally:
        if owns:
            try:
                client.detach()
            except Exception:
                pass


def perform_action(page, step: dict, *, timeout_ms: int, has_touch: bool, browser_name: str,
                   cdp_client=None, cdp_sent: list | None = None) -> dict:
    """Run one step with Playwright's own methods. Unsupported actions are not imitated."""
    action = step["action"]
    support, reason = action_support(action, has_touch=has_touch)
    if support.get(browser_name) == "unsupported":
        return {
            "status": "unsupported",
            "support": support,
            "page_js_called": False,
            "input": "touch" if action in {"tap", "long-press", "swipe", "touch-scroll"} else "none",
            "reason": reason,
        }

    def target(locator=None):
        found, _calls_page = _action_locator(page, locator or step["locator"])
        return found

    try:
        if action == "click":
            _call_and_allow_popup(page, lambda: target().click(timeout=timeout_ms))
            return _done(support, "mouse", True)
        if action == "dblclick":
            _call_and_allow_popup(page, lambda: target().dblclick(timeout=timeout_ms))
            return _done(support, "mouse", True)
        if action == "rightclick":
            _call_and_allow_popup(page, lambda: target().click(button="right", timeout=timeout_ms))
            return _done(support, "mouse", True)
        if action == "hover":
            target().hover(timeout=timeout_ms)
            return _done(support, "mouse", True)
        if action == "drag":
            target().drag_to(target(step["to"]), timeout=timeout_ms)
            return _done(support, "mouse", True)
        if action == "scroll":
            page.mouse.wheel(step["dx"], step["dy"])
            page.wait_for_timeout(SCROLL_SETTLE_MS)
            extra = {}
            offsets = _read_visual_offsets(page, cdp_client, cdp_sent)
            if offsets is not None and offsets.get("pageY") is not None:
                extra["scroll_y"] = offsets["pageY"]
            return _done(support, "scroll", False, **extra)
        if action in {"scroll-into-view", "scroll_into"}:
            target().scroll_into_view_if_needed(timeout=timeout_ms)
            page.wait_for_timeout(SCROLL_SETTLE_MS)
            return _done(support, "scroll", True)
        if action == "type":
            target().press_sequentially(step["secret"], timeout=timeout_ms)
            return _done(support, "keyboard", True)
        if action == "fill":
            target().fill(step["secret"], timeout=timeout_ms)
            return _done(support, "keyboard", True)
        if action == "clear":
            target().clear(timeout=timeout_ms)
            return _done(support, "keyboard", True)
        if action in {"press", "shortcut"}:
            resolved = resolve_key(step["key"])
            if step.get("locator"):
                _call_and_allow_popup(page, lambda: target().press(resolved, timeout=timeout_ms))
                page_js = True
            else:
                _call_and_allow_popup(page, lambda: page.keyboard.press(resolved))
                page_js = False
            return _done(support, "keyboard", page_js, key_resolved=resolved)
        if action == "focus":
            target().focus(timeout=timeout_ms)
            return _done(support, "keyboard", True)
        if action == "blur":
            target().blur(timeout=timeout_ms)
            return _done(support, "keyboard", True)
        if action == "check":
            target().check(timeout=timeout_ms)
            return _done(support, "form", True)
        if action == "uncheck":
            target().uncheck(timeout=timeout_ms)
            return _done(support, "form", True)
        if action == "select":
            if step["select_mode"] == "value":
                target().select_option(value=step["secret"], timeout=timeout_ms)
            else:
                target().select_option(label=step["secret"], timeout=timeout_ms)
            return _done(support, "form", True)
        if action == "set-files":
            target().set_input_files(step["file_path"], timeout=timeout_ms)
            return _done(support, "form", True)
        if action == "submit":
            _call_and_allow_popup(
                page,
                lambda: target().locator("input[type='submit'], button[type='submit'], button:not([type])").first.click(timeout=timeout_ms),
            )
            return _done(support, "form", True)
        if action == "goto":
            page.goto(step["url"], wait_until="load", timeout=NAVIGATION_TIMEOUT_MS)
            return _done(support, "navigation", False)
        if action == "back":
            _history(page, "back")
            return _done(support, "navigation", False)
        if action == "forward":
            _history(page, "forward")
            return _done(support, "navigation", False)
        if action == "reload":
            page.reload(wait_until="load", timeout=NAVIGATION_TIMEOUT_MS)
            return _done(support, "navigation", False)
        if action == "resize":
            page.set_viewport_size(step["viewport"])
            return _done(support, "viewport", False)
        if action == "wait":
            return _perform_wait(page, step, timeout_ms=timeout_ms, support=support)
        if action == "settle":
            quiet = _settle_quiet(
                page, cdp_client=cdp_client, cdp_sent=cdp_sent, timeout_ms=timeout_ms,
            )
            return _done(support, "wait", False, quiet=quiet)
        if action == "tap":
            _call_and_allow_popup(page, lambda: target().tap(timeout=timeout_ms))
            return _done(support, "touch", True)
        if action in TOUCH_GESTURES:
            scroll_y = _perform_chromium_touch(page, step, timeout_ms=timeout_ms)
            extra = {"unsupported_reason": TOUCH_ENGINE_LIMIT}
            if scroll_y is not None:
                extra["scroll_y"] = scroll_y
            return _done(support, "touch", True, **extra)
    except InspectError:
        raise
    except Exception as exc:
        raise InspectError(
            redact_text(f"{type(exc).__name__}: {exc}"),
            "the locator was resolved on this call. If it missed, observe again and pass that address",
            stage="inspect",
        ) from exc
    raise InspectError(f"unknown action {action}", "use the stage 1-2 vocabulary", stage="inspect")


def _call_and_allow_popup(page, fn) -> None:
    """Run fn, then wait until a popup event arrives or the grace passes.

    Playwright's click returns before a target=_blank page exists. expect_popup
    is the standard wait. No popup is a completed action, not a failure.
    """
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    try:
        with page.expect_popup(timeout=POPUP_EVENT_TIMEOUT_MS):
            fn()
    except PlaywrightTimeout as exc:
        if 'event "popup"' not in str(exc):
            raise


def _done(support: dict, kind: str, page_js: bool, **extra) -> dict:
    payload = {"status": "done", "support": support, "page_js_called": page_js, "input": kind, "reason": None}
    payload.update(extra)
    return payload


def _history(page, direction: str) -> None:
    before = page.url
    if direction == "back":
        response = page.go_back(wait_until="load", timeout=NAVIGATION_TIMEOUT_MS)
        hint = "the page has no earlier history entry"
    else:
        response = page.go_forward(wait_until="load", timeout=NAVIGATION_TIMEOUT_MS)
        hint = "the page has no later history entry"
    if response is None and page.url == before:
        raise InspectError(f"cannot go {direction}", hint, stage="navigate")


def _perform_wait(page, step: dict, *, timeout_ms: int, support: dict) -> dict:
    wait = step["wait"]
    if wait["kind"] == "timeout":
        page.wait_for_timeout(wait["timeout_ms"])
        return _done(support, "wait", False)
    if wait["kind"] == "load":
        page.wait_for_load_state(wait["state"], timeout=timeout_ms)
        return _done(support, "wait", False)
    found, _calls_page = _action_locator(page, wait["locator"])
    found.wait_for(state=wait["state"], timeout=timeout_ms)
    return _done(support, "wait", True)


def _watch_pages(page, dialog_policy: str, dialog_items: list, popup_pages: list) -> None:
    """Record dialogs and popups. Accept only when the caller declared that policy."""

    def on_dialog(dialog):
        try:
            message = dialog.message if isinstance(dialog.message, str) else ""
            dialog_items.append({
                "type": dialog.type,
                "message": clip(message, 500),
                "has_default_value": bool(dialog.default_value),
                "action": dialog_policy,
            })
        finally:
            if dialog_policy == "accept":
                if dialog.type == "prompt":
                    dialog.accept("")
                else:
                    dialog.accept()
            else:
                dialog.dismiss()

    def on_page(new_page):
        # Attached after the main page exists, so every later page is a new tab.
        # opener() is null for rel=noopener; those tabs are still recorded.
        popup_pages.append(new_page)
        new_page.on("dialog", on_dialog)

    page.on("dialog", on_dialog)
    page.context.on("page", on_page)


def _popup_rows(pages: list) -> list:
    rows = []
    for popup in pages:
        load = "complete"
        closed = True
        url = ""
        try:
            closed = popup.is_closed()
            if not closed:
                try:
                    popup.wait_for_load_state("load", timeout=5000)
                except Exception:
                    load = "not_settled"
                closed = popup.is_closed()
            url = "" if closed else (popup.url or "")
        except Exception:
            load = "not_settled"
        rows.append({
            "url": strip_userinfo(url),
            "closed": closed,
            "load": load,
            "contents": "not_entered",
        })
    return rows


def _dialog_section(items: list, policy: str) -> dict:
    return _section("playwright:dialog", "complete", {
        "policy": policy,
        "accept_requires_declared_policy": True,
        "items": items,
    })


def _popup_section(pages: list) -> dict:
    rows = _popup_rows(pages)
    return _section("playwright:context.page", "complete", {
        "opened": len(rows),
        "contents": "not_entered",
        "items": rows,
    })


def build_run(observations: list, steps: list, *, dialog_policy: str, error: InspectError | None = None) -> dict:
    """One observe snapshot before the steps and one after each step, compared with the existing relation."""
    comparisons = []
    for left, right in zip(observations, observations[1:]):
        if isinstance(left, dict) and isinstance(right, dict) and left.get("schema") == SCHEMA_OBSERVE and right.get("schema") == SCHEMA_OBSERVE:
            comparisons.append(compare_snapshots(left, right))
    payload = {
        "schema": SCHEMA_RUN,
        "ok": error is None,
        "dialog_policy": dialog_policy,
        "steps": steps,
        "observations": observations,
        "comparisons": comparisons,
        "hint": (
            "observations are btk-page-observe/1 snapshots taken before the steps and after each step. "
            "comparisons reuse btk-page-compare/1 between each pair. Typed values are redacted. "
            "An unsupported step was not performed and was not imitated"
        ),
    }
    if error is not None:
        payload["stage"] = error.stage
        payload["error"] = redact_text(error.error)
        payload["ok"] = False
    return payload


def context_options(devices: dict, browser_name: str, profile: str, headed: bool, viewport: dict | None = None, touch: bool = False) -> dict:
    """Playwright Python context kwargs. Firefox rejects is_mobile on phone descriptors."""
    device = PROFILES[profile]
    if device:
        args = dict(devices[device])
    elif headed:
        args = {"no_viewport": True}
    else:
        args = {"viewport": dict(DESKTOP_VIEWPORT)}
    args.pop("default_browser_type", None)
    if browser_name == "firefox":
        args.pop("is_mobile", None)
    if viewport is not None:
        args.pop("no_viewport", None)
        args["viewport"] = {"width": viewport["width"], "height": viewport["height"]}
    if touch:
        args["has_touch"] = True
    return args


def _url_evidence(url: str) -> dict:
    """Project URL evidence, recording only whether a nonempty query was omitted."""
    try:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in {"http", "https"}:
            netloc = parts.netloc
        else:
            host = parts.hostname or ""
            if ":" in host:
                host = f"[{host}]"
            netloc = host
            if parts.port is not None:
                netloc = f"{netloc}:{parts.port}"
        return {"url": urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, "", "")),
                "query_omitted": bool(parts.query)}
    except ValueError:
        return {"url": "[invalid-url]", "query_omitted": None}


def index_network_evidence(section: dict) -> dict[tuple[str, bool | None], list[dict]]:
    """Group already-published network rows once by (evidence URL, query_omitted).

    Preserve event order, duplicates and response/requestfailed rows. True and
    None are not exact-URL matches. Absence from this index is not proof of
    absence of network activity; the caller retains the section's coverage.
    No URL normalization, new redaction, network access or status inference.
    """
    if (not isinstance(section, dict)
            or section.get("source") not in ("playwright:page.response", "playwright:request")
            or section.get("coverage") not in ("attach_limited", "truncated")
            or not isinstance(section.get("items"), list)):
        raise ValueError("expected a recorded Playwright network section")
    index: dict[tuple[str, bool | None], list[dict]] = {}
    for row in section["items"]:
        if (not isinstance(row, dict) or not isinstance(row.get("url"), str)
                or "query_omitted" not in row
                or (row["query_omitted"] is not None and type(row["query_omitted"]) is not bool)):
            raise ValueError("network row lacks valid URL evidence")
        key = (row["url"], row["query_omitted"])
        index.setdefault(key, []).append(row)
    return index


def strip_userinfo(url: str) -> str:
    """Evidence URL only: omit credentials, query and fragment; never use for navigation."""
    return _url_evidence(url)["url"]


def restrict_request(route):
    """Stay on loopback and do not follow redirects. This does not call the page."""
    try:
        loopback_target(route.request.url)
    except InspectError:
        route.abort("blockedbyclient")
        return
    response = route.fetch(max_redirects=0)
    if 300 <= response.status < 400:
        route.abort("blockedbyclient")
    else:
        route.fulfill(response=response)


def _section(source: str | None, coverage: str, body: dict | None = None) -> dict:
    payload = {"source": source, "coverage": coverage}
    if body:
        payload.update(body)
    if coverage in COMPLETE_COVERAGE:
        canonical = json.dumps(body or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        payload["digest"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return payload


def assemble_observe(raw: dict, *, environment: dict, url: str, start: int, limit: int, sections: dict, limits: dict) -> dict:
    normalized = normalize_elements(raw, start=start, limit=limit)
    hints = [
        "h:N is an ordinal in this snapshot only. act rejects it and queries the address again",
        "a missing or not_requested section is not evidence that the page had nothing",
    ]
    if raw.get("child_frames"):
        hints.append("controls inside a child frame are in sections.frames.items; act on one with its frame:N>ADDRESS. "
                     "A frame rendered by another process stays not_entered")
    hints.append("DOM attributes are not read inside shadow roots; sections.shadow_roots.controls lists the controls inside open roots")
    if normalized["truncated"]:
        hints.append("this snapshot is a page of the observe result; raise --limit or pass --role")
    child_frames = raw.get("child_frames") or 0
    if isinstance(child_frames, bool) or not isinstance(child_frames, int):
        raise InspectError("child_frames must be an integer", "run observe again", stage="inspect")
    return {
        "schema": SCHEMA_OBSERVE,
        "ok": True,
        "url": strip_userinfo(url),
        "title": clip(str(raw.get("title") or ""), 200),
        "environment": environment,
        "limits": limits,
        "sections": sections,
        "child_frames": child_frames,
        "truncated": normalized["truncated"],
        "total": normalized["total"],
        "start": start,
        "limit": limit,
        "hint": ". ".join(hints),
        "elements": normalized["elements"],
    }


def _close_browser(browser):
    if browser is None:
        return None
    try:
        browser.close()
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
    return None


# ---- 🧭 a browser already on disk (nano environments: no `playwright install` for a revision bump) ---------------------

PLAYWRIGHT_BUILD = re.compile(r"^(chromium|chromium_headless_shell|chromium_tip_of_tree|firefox|firefox_beta|webkit)-(\d+)$")
SYSTEM_CHROMIUM = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge",
                   "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def browser_roots() -> list[Path]:
    """Where Playwright keeps browsers: its own PLAYWRIGHT_BROWSERS_PATH (read, never set here) and the per-OS caches."""
    roots = []
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured and configured != "0":
        roots.append(Path(configured))
    home = Path.home()
    roots += [home / ".cache/ms-playwright", home / "Library/Caches/ms-playwright"]
    if os.environ.get("LOCALAPPDATA"):
        roots.append(Path(os.environ["LOCALAPPDATA"]) / "ms-playwright")
    return list(dict.fromkeys(roots))


def find_browser(engine: str, expected: str | None, *, headless: bool = True, roots: list[Path] | None = None,
                 system: tuple = SYSTEM_CHROMIUM) -> dict:
    """The executable to launch ``engine`` with when Playwright's own build (``expected``) may be missing.

    ``{"source": "playwright"}``: the expected build exists (for headless chromium, its ``chromium_headless_shell`` of the
    same revision counts), launch as usual. ``"revision"``: the same build under another revision directory
    (``-1243`` for an expected ``-1248``), newest first. ``"system"``: an installed Chrome / Chromium / Edge (chromium
    only: Firefox and WebKit need Playwright's patched builds). ``"missing"``: nothing found. Reads the disk only."""
    if expected and Path(expected).exists():
        return {"source": "playwright", "path": None}
    found, wanted = [], None
    parts = Path(expected).parts if expected else ()
    for at in range(len(parts) - 1, -1, -1):                          # the build directory, not some other name-123 above it
        build = PLAYWRIGHT_BUILD.match(parts[at])
        if not build:
            continue
        name, wanted, rest = build[1], int(build[2]), Path(*parts[at + 1:])
        layouts = [(name, lambda d, rest=rest: [d / rest])]
        if engine == "chromium" and headless:                         # what a headless launch really runs
            layouts.append(("chromium_headless_shell", lambda d: [*d.glob("*/chrome-headless-shell"), *d.glob("*/chrome-headless-shell.exe")]))
        for root in dict.fromkeys([Path(*parts[:at])] + list(roots if roots is not None else browser_roots())):
            for rank, (prefix, paths) in enumerate(layouts):          # the shell outranks the full build headless
                with contextlib.suppress(OSError):
                    for directory in root.glob(f"{prefix}-*"):
                        other = directory.name.rpartition("-")[2]
                        if other.isdigit():
                            found += [(int(other), rank, str(path)) for path in paths(directory) if path.is_file()]
        break
    # Only the shell in Playwright's own cache is a valid implicit launch.
    # The same revision in another cache still needs its explicit path.
    native_shell = Path(*parts[:at]) / f"chromium_headless_shell-{wanted}" if wanted is not None else None
    if engine == "chromium" and headless and any(
            revision == wanted and Path(path).parent.parent == native_shell for revision, _, path in found):
        return {"source": "playwright", "path": None}
    if found:
        revision, _, path = max(found)
        return {"source": "revision", "path": path, "revision": revision}
    if engine == "chromium":
        for name in system:
            path = shutil.which(name) or (name if os.path.isabs(name) and os.path.isfile(name) else None)
            if path:
                return {"source": "system", "path": path}
    return {"source": "missing", "path": None}


# ---- 🎭 another repository's Playwright Test, with a browser already on disk -------------------------------------------

PW_TEST_BRIDGE = """'use strict';
// Written by btk.py pw-test: the repository's own config, unchanged except for the browser and absolute paths.
const path = require('node:path');
const o = %s;
const base = require(o.config);
const cfg = base.default || base;
const dir = path.dirname(o.config);
const use = (u) => {
  const next = { ...u, launchOptions: { ...((u && u.launchOptions) || {}) } };
  if (o.browser && (next.browserName || 'chromium') === 'chromium') {
    next.launchOptions.executablePath = o.browser;
    delete next.channel;  // a path replaces the Chromium channel build only
  }
  return next;
};
const paths = (config) => Object.fromEntries(['testDir', 'outputDir', 'snapshotDir']
  .filter(key => config[key] !== undefined).map(key => [key, path.resolve(dir, config[key])]));
const cwd = (s) => ({ ...s, cwd: path.resolve(dir, s.cwd || '.') });
module.exports = {
  ...cfg,
  ...(cfg.webServer ? { webServer: Array.isArray(cfg.webServer) ? cfg.webServer.map(cwd) : cwd(cfg.webServer) } : {}),
  testDir: path.resolve(dir, cfg.testDir || '.'),
  outputDir: path.resolve(dir, cfg.outputDir || 'test-results'),
  ...paths(cfg),
  // Do not let a global Chromium executable leak into a Firefox/WebKit project.
  use: cfg.projects ? (cfg.use || {}) : use(cfg.use || {}),
  ...(cfg.projects ? { projects: cfg.projects.map((p) => ({ ...p, ...paths(p), use: use({
    ...(cfg.use || {}), ...(p.use || {}),
    launchOptions: { ...((cfg.use || {}).launchOptions || {}), ...((p.use || {}).launchOptions || {}) },
  }) })) } : {}),
};
"""


def pw_test_cli(argv: list[str] | None = None) -> int:
    """Run a repository's Playwright Test (Node) and print a short JSON receipt (``btk-pw-test/1``).

    When Playwright's own Chromium is not installed, the run uses one already on disk (``find_browser``: another
    revision, then an installed Chrome / Chromium / Edge) instead of failing, so a nano environment needs no
    ``playwright install``. The repository's config is used as it is, through a bridge file written for the run.
    Exit code: the test run's own, 124 on timeout, 127 when node could not start, 2 for a usage error."""
    import subprocess
    parser = argparse.ArgumentParser(prog="btk.py pw-test", description=pw_test_cli.__doc__.split("\n\n")[0], allow_abbrev=False)
    parser.add_argument("--root", default=".", help="the repository to test (holds node_modules/@playwright/test)")
    parser.add_argument("--config", default="playwright.config.js", help="its Playwright config, relative to --root")
    parser.add_argument("--browser", help="launch this executable instead of looking for one")
    parser.add_argument("--timeout", type=float, default=900, help="seconds before the run is stopped")
    parser.add_argument("--limit", type=int, default=20, help="receipt lines to keep; 0 keeps all")
    parser.add_argument("--match", default=r"passed|failed|skipped|flaky|^\s+\d+\) |Error:", help="regex of output lines worth keeping")
    parser.add_argument("--node", default="node")
    parser.add_argument("--dry-run", action="store_true", help="print the command and the browser, run nothing")
    parser.add_argument("specs", nargs="*", help="spec files or filters passed to playwright test")
    args = parser.parse_args(argv)
    if args.timeout <= 0 or args.limit < 0:
        parser.error("timeout must be positive and limit nonnegative")
    root = Path(args.root).resolve()
    config, cli = root / args.config, root / "node_modules/@playwright/test/cli.js"
    if not config.is_file():
        parser.error(f"missing {config}")
    if args.browser:
        if not Path(args.browser).is_file():
            parser.error(f"browser not found: {args.browser}")
        browser = {"source": "explicit", "path": str(Path(args.browser).resolve())}
    else:
        expected = None                                               # where this Playwright would look for its own build
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            asked = subprocess.run([args.node, "-e", "process.stdout.write(require('@playwright/test').chromium.executablePath())"],
                                   cwd=root, capture_output=True, text=True, timeout=30)
            expected = asked.stdout.strip() if asked.returncode == 0 and asked.stdout.strip() else None
        browser = find_browser("chromium", expected)
    with tempfile.TemporaryDirectory(prefix="btk-pw-test-") as directory:
        bridge = Path(directory) / "playwright.bridge.config.cjs"
        bridge.write_text(PW_TEST_BRIDGE % json.dumps({"config": str(config), "browser": browser["path"]}), encoding="utf-8")
        command = [args.node, str(cli), "test", "-c", str(bridge), *args.specs, "--reporter=line"]
        if args.dry_run:
            print(json.dumps({"schema": "btk-pw-test/1", "command": command, "browser": browser, "cwd": str(root)}, ensure_ascii=False))
            return 0
        receipt = {"schema": "btk-pw-test/1", "exit_code": None, "timed_out": False, "browser": browser, "lines": []}
        try:
            done = subprocess.run(command, cwd=root, capture_output=True, text=True, errors="replace", timeout=args.timeout)
            lines = [line for line in (done.stdout + "\n" + done.stderr).splitlines() if re.search(args.match, line)]
            receipt.update(exit_code=done.returncode if done.returncode >= 0 else 128 - done.returncode,
                           lines=lines[:args.limit] if args.limit else lines)
        except subprocess.TimeoutExpired:
            receipt.update(exit_code=124, timed_out=True)
        except OSError as exc:
            receipt.update(exit_code=127, error=str(exc))
    print(json.dumps(receipt, ensure_ascii=False))
    return receipt["exit_code"]


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise InspectError(
            "Playwright is not available in this interpreter",
            "observe and act need the browser extra; count, locate, describe, and operations run under python -S",
            stage="launch",
        ) from exc
    return sync_playwright


def _environment(browser, browser_name, channel, headed, profile, viewport, *, has_touch=False, viewport_source="desktop_default") -> dict:
    viewport = viewport or {}
    label = emulation_label(profile)
    return {
        "os": os_name(),
        "browser": browser_name,
        "version": browser.version,
        "channel": channel,
        "headless": not headed,
        "profile": profile,
        "viewport": {"width": viewport.get("width"), "height": viewport.get("height")},
        "viewport_source": viewport_source,
        "has_touch": bool(has_touch),
        "emulation": label["emulation"],
        "emulated_device": label["emulated_device"],
        "real_device": False,
    }


def _unavailable_sections(reason: str) -> dict:
    body = {"reason": reason}
    return {
        "dom": _section(None, "unavailable", body),
        "accessibility": _section(None, "unavailable", body),
        "scripts": _section(None, "unavailable", body),
        "resources": _section(None, "unavailable", body),
        "network": _section(None, "unavailable", body),
        "console": _section(None, "unavailable", body),
        "storage": _section(None, "not_requested"),
        "frames": _section(None, "unavailable", body),
        "shadow_roots": _section(None, "unavailable", body),
        "dialogs": _section(None, "unavailable", body),
        "popups": _section(None, "unavailable", body),
    }


def _content_digest(items: list) -> str:
    canonical = json.dumps(items, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _ax_text(field) -> str:
    if isinstance(field, dict) and field.get("value") is not None:
        return redact_text(str(field.get("value")))
    return ""


def _walk_dom(node, found: list) -> bool:
    truncated = False
    if node.get("nodeType") == 1:
        if len(found) >= HARD_CAP:
            return True
        attrs = node.get("attributes") or []
        names = []
        values = {}
        for index in range(0, len(attrs) - 1, 2):
            names.append(str(attrs[index]))
            values[str(attrs[index])] = attrs[index + 1]
        tag = str(node.get("nodeName") or "").lower()
        found.append({
            "node_id": node.get("nodeId"),
            "backend_id": node.get("backendNodeId"),
            "tag": tag,
            "attr_names": names,
            "id": str(values.get("id") or ""),
            "testid": str(values.get("data-testid") or ""),
            "hidden_attr": "hidden" in names or values.get("aria-hidden") == "true",
            "script_src": str(values.get("src") or "") if tag == "script" else "",
            "inline_script": tag == "script" and "src" not in names,
        })
    for child in node.get("children") or []:
        if _walk_dom(child, found):
            truncated = True
            break
    return truncated


def _is_open_root(shadow: dict) -> bool:
    return shadow.get("shadowRootType") not in {"user-agent", "closed"}


def open_shadow_nodes(root: dict) -> tuple[list, bool]:
    """Elements inside the open shadow roots of one document, in document order.

    Open roots nested in open roots are entered. Closed and user-agent roots and child frame documents are not.
    """
    found: list[dict] = []

    def visit(node: dict, inside: bool) -> bool:
        if inside and node.get("nodeType") == 1:
            if len(found) >= HARD_CAP:
                return True
            _walk_dom({**node, "children": []}, found)  # One row for this element; its children follow below.
        for shadow in node.get("shadowRoots") or []:
            if _is_open_root(shadow) and any(visit(child, True) for child in shadow.get("children") or []):
                return True
        return any(visit(child, inside) for child in node.get("children") or [])

    return found, visit(root, False)


def frame_documents(root: dict) -> dict:
    """``frameId`` → the child document a pierced DOM tree carries for that frame owner.

    A frame rendered by another process has no ``contentDocument`` here and stays out of the map.
    """
    found: dict = {}
    stack = [root]
    while stack:
        node = stack.pop()
        document = node.get("contentDocument")
        if isinstance(document, dict):
            if node.get("frameId"):
                found[node["frameId"]] = document
            stack.append(document)
        for shadow in node.get("shadowRoots") or []:
            if _is_open_root(shadow):
                stack.append(shadow)
        stack.extend(node.get("children") or [])
    return found


def _control_rows(elements: list, *, prefix: str = "", tags: list | None = None) -> tuple[list, bool]:
    """Compact rows for controls found inside a frame or an open shadow root: address, tag, role, name, visible, enabled."""
    page = normalize_elements({"elements": elements}, start=0, limit=SURVEY_LIMIT_MAX)
    rows = []
    for index, item in enumerate(page["elements"]):
        rows.append({
            "address": prefix + item["address"],
            "tag": (tags[index] if tags else "") or item["tag"],
            "role": item["role"],
            "name": item["name"],
            "visible": item["visible"],
            "enabled": item["enabled"],
        })
    return rows, page["truncated"]


def _frame_count(node) -> int:
    return 1 + sum(_frame_count(child) for child in node.get("childFrames") or [])


def frame_rows(frame_tree: dict, *, limit: int = HARD_CAP, enter=None) -> tuple[list, bool]:
    """Child frames in document order: name, URL, origin, and what is inside.

    Frame ids change per load, so they are not listed; ``frame:N>`` (N from 1, this order) addresses a frame instead.
    ``enter(frame_id, prefix)`` returns the row fields for a frame whose document could be read
    (``contents: entered``, ``elements``, ``controls``) or None, which leaves it ``not_entered``.
    """
    rows: list[dict] = []
    stack = list(reversed(frame_tree.get("childFrames") or []))
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if len(rows) >= limit:
            return rows, True
        frame = node.get("frame") or {}
        prefix = f"frame:{len(rows) + 1}>"
        inside = enter(frame.get("id"), prefix) if enter else None
        rows.append({
            "name": clip(str(frame.get("name") or ""), 120),
            "url": strip_userinfo(str(frame.get("url") or "")),
            "origin": clip(str(frame.get("securityOrigin") or ""), 200),
            "address": prefix,
            **(inside or {"contents": "not_entered"}),
        })
        stack.extend(reversed(node.get("childFrames") or []))
    return rows, False


def count_shadow_roots(root: dict, *, limit: int = HARD_CAP * 10) -> dict:
    """Count open and closed shadow roots in a pierced DOM tree. Roots are counted, never entered.

    Walks children and shadowRoots of the main document only; child frame documents are not descended.
    """
    opened = closed = user_agent = visited = 0
    truncated = False
    stack = [root]
    while stack:
        node = stack.pop()
        visited += 1
        if visited > limit:
            truncated = True
            break
        for shadow in node.get("shadowRoots") or []:
            kind = shadow.get("shadowRootType")
            if kind == "user-agent":
                user_agent += 1
            elif kind == "closed":
                closed += 1
            else:
                opened += 1
            stack.append(shadow)
        stack.extend(node.get("children") or [])
    return {"open": opened, "closed": closed, "count": opened + closed, "user_agent": user_agent, "truncated": truncated}


def _controls_from_cdp(dom_nodes, ax_nodes, *, include_hidden: bool, role: str, document_url: str = "") -> tuple[list, dict]:
    by_backend = {node["backend_id"]: node for node in dom_nodes if node.get("backend_id") is not None}
    id_counts: dict[str, int] = {}
    testid_counts: dict[str, int] = {}
    for node in dom_nodes:
        if node["id"]:
            id_counts[node["id"]] = id_counts.get(node["id"], 0) + 1
        if node["testid"]:
            testid_counts[node["testid"]] = testid_counts.get(node["testid"], 0) + 1
    elements = []
    backend_ids = []
    wanted = role.lower()
    for ax in ax_nodes:
        if ax.get("ignored") and not include_hidden:
            continue
        role_name = _ax_text(ax.get("role")).lower()
        if role_name not in INTERACTIVE_ROLES:
            continue
        if wanted and role_name != wanted:
            continue
        dom = by_backend.get(ax.get("backendDOMNodeId"), {})
        if dom.get("hidden_attr") and not include_hidden:
            continue
        disabled = False
        for prop in ax.get("properties") or []:
            if prop.get("name") == "disabled" and isinstance(prop.get("value"), dict) and prop["value"].get("value") is True:
                disabled = True
        element_id = dom.get("id") or ""
        testid = dom.get("testid") or ""
        name = clip(_ax_text(ax.get("name")))
        backend_ids.append(ax.get("backendDOMNodeId"))
        elements.append({
            "tag": dom.get("tag") or "",
            "role": role_name,
            "name": name,
            "text": name,
            "id": element_id,
            "testid": testid,
            "href": "",
            "visible": not bool(ax.get("ignored") or dom.get("hidden_attr")),
            "enabled": not disabled,
            "in_viewport": True,
            "obscured": False,
            "box": {"x": 0, "y": 0, "width": 0, "height": 0},
            "parent_tag": "",
            "css": f"#{element_id}" if element_id and id_counts.get(element_id) == 1 else "",
            "id_unique": bool(element_id) and id_counts.get(element_id) == 1,
            "testid_unique": bool(testid) and testid_counts.get(testid) == 1,
            "css_unique": bool(element_id) and id_counts.get(element_id) == 1,
        })
    scripts = []
    for node in dom_nodes:
        if node["tag"] != "script":
            continue
        if node["script_src"]:
            # CDP exposes the literal src attribute (often relative); publish
            # a canonical URL without exposing the document's query/fragment.
            script_url = urllib.parse.urljoin(document_url, node["script_src"])
            scripts.append({"kind": "external", "url": strip_userinfo(script_url)})
        elif node["inline_script"]:
            scripts.append({"kind": "inline"})
    return elements, {"scripts": scripts, "dom_nodes": len(dom_nodes), "ax_nodes": len(ax_nodes), "backend_ids": backend_ids}


def _storage_section(client, origin: str, *, keys: bool, fingerprints: bool, sent: list) -> dict:
    if not keys and not fingerprints:
        return _section(None, "not_requested")
    if fingerprints and not keys:
        raise InspectError(
            "storage fingerprints require key names",
            "pass --include-storage-keys with --include-storage-fingerprints",
        )
    try:
        sent.append("DOMStorage.enable")
        client.send("DOMStorage.enable")
        sent.append("DOMStorage.getDOMStorageItems")
        local = client.send("DOMStorage.getDOMStorageItems", {"storageId": {"securityOrigin": origin, "isLocalStorage": True}})
        session = client.send("DOMStorage.getDOMStorageItems", {"storageId": {"securityOrigin": origin, "isLocalStorage": False}})
        sent.append("Network.getCookies")
        cookies = client.send("Network.getCookies")
    except Exception as exc:
        return _section("cdp:DOMStorage", "unavailable", {"reason": type(exc).__name__})
    areas = []
    for kind, rows in (("local", local.get("entries") or []), ("session", session.get("entries") or [])):
        items = []
        for row in rows:
            if not isinstance(row, list) or not row:
                continue
            key = str(row[0])
            item = {"key": key}
            if fingerprints and len(row) > 1:
                item.update(storage_fingerprint(str(row[1])))
            items.append(item)
        areas.append({"area": kind, "items": items})
    cookie_items = []
    for cookie in cookies.get("cookies") or []:
        item = {"key": str(cookie.get("name") or ""), "domain": cookie.get("domain") or "", "path": cookie.get("path") or ""}
        if fingerprints:
            item.update(storage_fingerprint(str(cookie.get("value") or "")))
        cookie_items.append(item)
    areas.append({"area": "cookie", "items": cookie_items})
    return _section("cdp:DOMStorage+Network.getCookies", "complete", {"areas": areas, "values": "redacted"})


def _offsets_from_metrics(metrics) -> dict | None:
    visual = metrics.get("cssVisualViewport") if isinstance(metrics, dict) else None
    if not isinstance(visual, dict):
        return None
    offsets = {}
    for key in ("pageX", "pageY"):
        value = visual.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            offsets[key] = int(round(value))
    return offsets or None


def _read_visual_offsets(page, client, sent: list | None) -> dict | None:
    """Read cssVisualViewport from the observe session when that session exists."""
    if client is not None and sent is not None:
        try:
            metrics = _cdp_send(client, "Page.getLayoutMetrics", {}, sent)
        except InspectError:
            raise
        except Exception:
            return None
        return _offsets_from_metrics(metrics)
    return _css_visual_offsets(page)


def _css_visual_offsets(page) -> dict | None:
    """CSS visual viewport offsets from Page.getLayoutMetrics. No page JavaScript."""
    client = None
    try:
        client = page.context.new_cdp_session(page)
        metrics = client.send("Page.getLayoutMetrics")
    except Exception:
        return None
    finally:
        if client is not None:
            try:
                client.detach()
            except Exception:
                pass
    return _offsets_from_metrics(metrics)


def _layout_offsets(client) -> dict | None:
    try:
        return _offsets_from_metrics(client.send("Page.getLayoutMetrics"))
    except Exception:
        return None


def _dispatch_touch(client, kind: str, x: float | None = None, y: float | None = None) -> None:
    if kind == "touchEnd":
        points: list[dict] = []
    else:
        points = [{"x": int(round(x)), "y": int(round(y)), "id": 1}]
    client.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points, "modifiers": 0})


def _interpolate_points(x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    """Stagehand drag path: t = i / steps from the start point to the end point."""
    distance = math.hypot(x1 - x0, y1 - y0)
    steps = max(GESTURE_MIN_STEPS, min(GESTURE_MAX_STEPS, math.ceil(distance / GESTURE_POINT_PX)))
    points = []
    for index in range(1, steps + 1):
        t = index / steps
        points.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    return points


def _touch_drag(client, x0: float, y0: float, x1: float, y1: float) -> None:
    """Finger path via Input.dispatchTouchEvent.

    Sleep instead of page.wait_for_timeout. A Playwright wait while the finger
    is down was measured to drop the rest of the gesture on headless Chromium.
    The dwell before touchEnd stops the fling that would scroll past the drag.
    """
    started = False
    try:
        _dispatch_touch(client, "touchStart", x0, y0)
        started = True
        time.sleep(TOUCH_MOVE_PAUSE_S)
        for x, y in _interpolate_points(x0, y0, x1, y1):
            _dispatch_touch(client, "touchMove", x, y)
            time.sleep(TOUCH_MOVE_PAUSE_S)
        _dispatch_touch(client, "touchMove", x1, y1)
        time.sleep(TOUCH_DWELL_S)
    finally:
        if started:
            try:
                _dispatch_touch(client, "touchEnd")
            except Exception:
                pass


def _fit_stroke(origin_x: float, origin_y: float, finger_dx: float, finger_dy: float, viewport: dict) -> tuple[float, float, float, float]:
    """Place the finger path inside the viewport, shifting the start so the stroke is not clipped."""
    margin = TOUCH_STROKE_MARGIN
    max_x = max(margin + 1, viewport["width"] - margin)
    max_y = max(margin + 1, viewport["height"] - margin)

    def clamp_finger(finger: float, limit: float) -> float:
        span = limit - margin
        return max(-span, min(span, finger))

    finger_dx = clamp_finger(finger_dx, max_x)
    finger_dy = clamp_finger(finger_dy, max_y)

    def start_on(origin: float, finger: float, limit: float) -> float:
        low = max(margin, margin - finger)
        high = min(limit, limit - finger)
        if low > high:
            return margin
        if origin < low:
            return low
        if origin > high:
            return high
        return origin

    start_x = start_on(origin_x, finger_dx, max_x)
    start_y = start_on(origin_y, finger_dy, max_y)
    return start_x, start_y, start_x + finger_dx, start_y + finger_dy


def _gesture_origin(page, locator: str, timeout_ms: int, *, bring_into_view: bool) -> tuple[float, float, dict]:
    """Center of the visible box. A missing box is not dispatched at 0,0."""
    found, _calls_page = _action_locator(page, locator)
    if bring_into_view:
        found.scroll_into_view_if_needed(timeout=timeout_ms)
    box = found.bounding_box()
    viewport = page.viewport_size or dict(DESKTOP_VIEWPORT)
    if box and box.get("width", 0) > 0 and box.get("height", 0) > 0:
        center_x = box["x"] + box["width"] / 2
        center_y = box["y"] + box["height"] / 2
        inside = 1 <= center_x <= viewport["width"] - 1 and 1 <= center_y <= viewport["height"] - 1
        if inside:
            return center_x, center_y, viewport
    if bring_into_view:
        raise InspectError(
            "element has no visible box",
            "the locator was scrolled into view and still has no positive box inside the viewport. The gesture was not sent at 0,0",
            stage="inspect",
        )
    return viewport["width"] / 2, viewport["height"] / 2, viewport


def _perform_chromium_touch(page, step: dict, *, timeout_ms: int) -> int | None:
    """Chromium CDP touch gestures. Firefox and WebKit never reach this."""
    try:
        client = page.context.new_cdp_session(page)
    except Exception as exc:
        raise InspectError(
            "CDP Input session is not available",
            "Chromium touch gestures need a CDP session",
            stage="inspect",
        ) from exc
    try:
        action = step["action"]
        if action == "long-press":
            x, y, _viewport = _gesture_origin(page, step["locator"], timeout_ms, bring_into_view=True)
            client.send("Input.synthesizeTapGesture", {
                "x": x,
                "y": y,
                "duration": int(step["duration_ms"]),
                "gestureSourceType": "touch",
            })
            return None
        if action == "swipe":
            x, y, viewport = _gesture_origin(page, step["locator"], timeout_ms, bring_into_view=True)
            start_x, start_y, end_x, end_y = _fit_stroke(x, y, step["dx"], step["dy"], viewport)
            if abs(end_x - start_x) < 1 and abs(end_y - start_y) < 1:
                raise InspectError(
                    "swipe does not fit in the viewport",
                    "use a shorter DX,DY. A mouse drag was not substituted",
                    stage="inspect",
                )
            _touch_drag(client, start_x, start_y, end_x, end_y)
            return None
        remaining_x = float(step["dx"])
        remaining_y = float(step["dy"])
        for pass_index in range(TOUCH_SCROLL_PASSES):
            if abs(remaining_x) < 1 and abs(remaining_y) < 1:
                break
            x, y, viewport = _gesture_origin(
                page, step["locator"], timeout_ms, bring_into_view=pass_index == 0,
            )
            start_x, start_y, end_x, end_y = _fit_stroke(x, y, -remaining_x, -remaining_y, viewport)
            traveled_x = start_x - end_x
            traveled_y = start_y - end_y
            if abs(traveled_x) < 1 and abs(traveled_y) < 1:
                break
            before = _layout_offsets(client)
            _touch_drag(client, start_x, start_y, end_x, end_y)
            time.sleep(0.05)
            after = _layout_offsets(client)
            if before and after and after.get("pageX") == before.get("pageX") and after.get("pageY") == before.get("pageY"):
                break
            remaining_x -= traveled_x
            remaining_y -= traveled_y
        offsets = _layout_offsets(client)
        if offsets is None:
            return None
        return offsets.get("pageY")
    finally:
        try:
            client.detach()
        except Exception:
            pass


def _cdp_send(client, method: str, params: dict | None, sent: list):
    if method in {"Runtime.evaluate", "Runtime.callFunctionOn"}:
        raise InspectError(
            "observe does not call page JavaScript",
            "act is the command that lets Playwright resolve a locator",
            stage="inspect",
        )
    sent.append(method)
    return client.send(method, params or {})


def _with_browser(url, browser_name, profile, headed, channel, viewport=None, touch=False):
    sync_playwright = _playwright()
    playwright = sync_playwright().start()
    browser = None
    try:
        kwargs = {"headless": not headed}
        if channel:
            kwargs["channel"] = channel
        else:                                                         # 🧭 a pinned revision that is not installed: use one on disk
            engine = getattr(playwright, browser_name)
            found = find_browser(browser_name, engine.executable_path, headless=not headed)
            if found["path"]:
                kwargs["executable_path"] = found["path"]
        try:
            browser = getattr(playwright, browser_name).launch(**kwargs)
        except Exception as exc:
            raise InspectError(
                f"{type(exc).__name__}: {exc}",
                "install the browser that matches this Playwright build. Headless commands use the shell build; --headed needs the full browser",
                stage="launch",
            ) from exc
        options = context_options(playwright.devices, browser_name, profile, headed, viewport=viewport, touch=touch)
        has_touch = bool(options.get("has_touch"))
        context = browser.new_context(**options, service_workers="block")
        context.route("**/*", restrict_request)
        page = context.new_page()
        page.set_default_timeout(15000)
        page.set_default_navigation_timeout(30000)
        return playwright, browser, page, has_touch
    except Exception:
        if browser is not None:
            _close_browser(browser)
        playwright.stop()
        raise


def _finish(playwright, browser, failure, result):
    close_note = _close_browser(browser)
    try:
        playwright.stop()
    except Exception as exc:
        extra = f"{type(exc).__name__}: {exc}"
        close_note = f"{close_note}; {extra}" if close_note else extra
    if failure is not None:
        if close_note:
            failure.hint = failure.hint + f" Browser close also failed: {close_note}"
        raise failure
    if close_note:
        raise InspectError("browser close failed", close_note, stage="cleanup")
    return result


def observe_page(*, url: str, browser_name: str, profile: str, headed: bool, channel: str | None,
                 include_hidden: bool, include_storage_keys: bool, include_storage_fingerprints: bool,
                 role: str, start: int, limit: int, steps: list | None = None, want_run: bool = False,
                 dialog_policy: str = "dismiss", timeout_ms: int = 5000, viewport: dict | None = None,
                 touch: bool = False) -> dict:
    """Passive snapshot, or the same snapshot before and after each declared step."""
    url = loopback_target(url)
    steps = list(steps or [])
    source = viewport_source_for(profile, headed, viewport)
    playwright, browser, page, has_touch = _with_browser(
        url, browser_name, profile, headed, channel, viewport=viewport, touch=touch,
    )
    failure = None
    results: list[dict] = []
    public_steps: list[dict] = []
    secret_values: list[str] = []
    try:
        sent: list[str] = []
        network: list[dict] = []
        console: list[dict] = []
        dialog_items: list[dict] = []
        popup_pages: list = []
        state = {"network_truncated": False, "console_truncated": False}
        client = None
        try:
            client = page.context.new_cdp_session(page)
        except Exception as exc:
            if not steps:
                seen = page.viewport_size or {}
                limits = {
                    "page_js_called": False,
                    "navigation_runs_page_scripts": False,
                    "service_workers": "blocked",
                    "reason": "cdp_session_unavailable",
                    "detail": type(exc).__name__,
                    "cdp_methods": sent,
                    "dialog_policy": dialog_policy,
                }
                results.append(_note_emulation(assemble_observe(
                    {"title": "", "elements": [], "child_frames": 0, "total": 0, "truncated": False},
                    environment=_environment(
                        browser, browser_name, channel, headed, profile, seen,
                        has_touch=has_touch, viewport_source=source,
                    ),
                    url=url, start=start, limit=limit, sections=_unavailable_sections("cdp_session_unavailable"),
                    limits=limits,
                )))
                return _finish(playwright, browser, None, {"observations": results, "run": None, "ok": True})
            client = None
            cdp_detail = type(exc).__name__
        else:
            cdp_detail = None
        # Network and console come from Playwright events, which exist in every engine. Listeners
        # are attached before navigation; the page itself is not called for them.
        def on_response(response):
            if len(network) >= 100:
                state["network_truncated"] = True
                return
            request = response.request
            network.append({
                "method": request.method or "",
                "status": response.status,
                "mime": (response.headers.get("content-type") or "").split(";")[0].strip(),
                "type": request.resource_type or "",
                **_url_evidence(response.url or ""),
            })

        def on_request_failed(request):
            if len(network) >= 100:
                state["network_truncated"] = True
                return
            network.append({
                "method": request.method or "",
                "status": None,
                "mime": "",
                "type": request.resource_type or "",
                **_url_evidence(request.url or ""),
                "failure": clip(request.failure or "", 200),
            })

        def on_console(message):
            if len(console) >= 50:
                state["console_truncated"] = True
                return
            console.append({"type": message.type or "", "argument_count": len(message.args)})

        page.on("response", on_response)
        page.on("requestfailed", on_request_failed)
        page.on("console", on_console)
        _watch_pages(page, dialog_policy, dialog_items, popup_pages)
        try:
            page.goto(url, wait_until="load", timeout=30000)
        except Exception as exc:
            raise InspectError(
                f"{type(exc).__name__}: {exc}",
                "check that the loopback server is up. Core checks serve a local fixture on 127.0.0.1",
                stage="navigate",
            ) from exc

        def _env():
            return _environment(
                browser, browser_name, channel, headed, profile, page.viewport_size or {},
                has_touch=has_touch, viewport_source=source,
            )

        def _limits(page_js: bool, step: dict | None, *, reason: str | None = None) -> dict:
            limits = {
                "page_js_called": page_js,
                "navigation_runs_page_scripts": True,
                "network_source": "playwright events",
                "console_source": "playwright events; argument values are not read",
                "service_workers": "blocked",
                "redirects": "blocked",
                "non_loopback": "blocked",
                "cdp_methods": list(sent),
                "dialog_policy": dialog_policy,
            }
            if reason:
                limits["reason"] = reason
                if cdp_detail:
                    limits["detail"] = cdp_detail
            if step is not None:
                limits["action_status"] = step.get("status")
                if step.get("page_js_called"):
                    limits["selector_engine"] = "playwright"
                if step.get("action") == "click" and step.get("status") == "done":
                    limits["click_runs_page_scripts"] = True
                    limits["selector_engine"] = "playwright"
                if step.get("action") == "hover" and step.get("status") == "done":
                    limits["hover_may_trigger_css"] = True
                    limits["selector_engine"] = "playwright"
                if step.get("action") in {"scroll", "scroll_into", "scroll-into-view"} and step.get("status") == "done":
                    limits["scroll_may_run_page_scripts"] = True
                if step.get("action") in {"scroll_into", "scroll-into-view"} and step.get("status") == "done":
                    limits["scroll_into_view"] = True
                    limits["selector_engine"] = "playwright"
                if step.get("scroll_y") is not None:
                    limits["scroll_y"] = step["scroll_y"]
                if "quiet" in step:
                    limits["quiet"] = bool(step["quiet"])
            return limits

        def _take_intervals():
            network_items = list(network)
            console_items = list(console)
            dialogs = list(dialog_items)
            popups = list(popup_pages)
            flags = (state["network_truncated"], state["console_truncated"])
            network.clear()
            console.clear()
            dialog_items.clear()
            popup_pages.clear()
            state["network_truncated"] = False
            state["console_truncated"] = False
            return network_items, console_items, dialogs, popups, flags

        def _capture_without_cdp(step: dict | None, page_js: bool) -> dict:
            network_items, console_items, dialogs, popups, _flags = _take_intervals()
            sections = _unavailable_sections("cdp_session_unavailable")
            sections["dialogs"] = _dialog_section(dialogs, dialog_policy)
            sections["popups"] = _popup_section(popups)
            sections["network"] = _section("playwright:request", "attach_limited", {
                "prior_activity_available": False, "bodies": "not_requested", "items": network_items,
            })
            snapshot = assemble_observe(
                {"title": "", "elements": [], "child_frames": 0, "total": 0, "truncated": False},
                environment=_env(), url=page.url, start=start, limit=limit, sections=sections,
                limits=_limits(page_js, step, reason="cdp_session_unavailable"),
            )
            return _note_emulation(snapshot, step)

        def capture(step: dict | None, page_js: bool) -> dict:
            if client is None:
                return _capture_without_cdp(step, page_js)
            document = _cdp_send(client, "DOM.getDocument", {"depth": -1, "pierce": False}, sent)
            pierced = _cdp_send(client, "DOM.getDocument", {"depth": -1, "pierce": True}, sent)
            shadow = count_shadow_roots(pierced.get("root") or {})
            ax = _cdp_send(client, "Accessibility.getFullAXTree", {}, sent)
            resources = _cdp_send(client, "Page.getResourceTree", {}, sent)
            frames = _cdp_send(client, "Page.getFrameTree", {}, sent)
            dom_nodes: list[dict] = []
            dom_truncated = _walk_dom(document.get("root") or {}, dom_nodes)
            elements, meta = _controls_from_cdp(
                dom_nodes, ax.get("nodes") or [], include_hidden=include_hidden, role=role,
                document_url=page.url,
            )
            title = ""
            for ax_node in ax.get("nodes") or []:
                if _ax_text(ax_node.get("role")) == "RootWebArea":
                    title = clip(_ax_text(ax_node.get("name")), 200)
                    break
            child_frames = max(0, _frame_count(frames.get("frameTree") or {}) - 1)
            resource_rows = []
            for item in (resources.get("frameTree") or {}).get("resources") or []:
                resource_rows.append({
                    "type": item.get("type") or "",
                    "mime": item.get("mimeType") if isinstance(item.get("mimeType"), str) else "",
                    **_url_evidence(item.get("url") or ""),
                })
            document_url = strip_userinfo(((frames.get("frameTree") or {}).get("frame") or {}).get("url") or "")
            documents = frame_documents(pierced.get("root") or {})

            def enter_frame(frame_id, prefix: str):
                if frame_id not in documents:
                    return None  # Rendered by another process: listed, not entered.
                inner_nodes: list[dict] = []
                inner_truncated = _walk_dom(documents[frame_id], inner_nodes)
                inner_ax = _cdp_send(client, "Accessibility.getFullAXTree", {"frameId": frame_id}, sent)
                inner, _meta = _controls_from_cdp(
                    inner_nodes, inner_ax.get("nodes") or [], include_hidden=include_hidden, role=role,
                )
                controls, cut = _control_rows(inner, prefix=prefix)
                return {"contents": "entered", "elements": len(inner_nodes), "controls": controls,
                        "truncated": inner_truncated or cut}

            frame_items, frame_truncated = frame_rows(frames.get("frameTree") or {}, enter=enter_frame)
            frame_contents = "not_entered"
            if frame_items:
                entered = sum(row["contents"] == "entered" for row in frame_items)
                frame_contents = "entered" if entered == len(frame_items) else "partly_entered" if entered else "not_entered"
            shadow_nodes, shadow_cut = open_shadow_nodes(pierced.get("root") or {})
            shadow_tags = {row["backend_id"]: row["tag"] for row in shadow_nodes}
            inside_shadow = [i for i, backend in enumerate(meta["backend_ids"]) if backend in shadow_tags]
            addressed = normalize_elements({"elements": elements}, start=0, limit=SURVEY_LIMIT_MAX)["elements"]
            shadow_controls = [
                {"address": addressed[i]["address"], "tag": shadow_tags[meta["backend_ids"][i]], "role": addressed[i]["role"],
                 "name": addressed[i]["name"], "visible": addressed[i]["visible"], "enabled": addressed[i]["enabled"]}
                for i in inside_shadow if i < len(addressed)
            ]
            shadow_cut = shadow_cut or any(i >= len(addressed) for i in inside_shadow)
            controls_digest = _content_digest([
                [e.get("address"), e.get("role"), e.get("name"), e.get("text")] for e in elements
            ])
            names_digest = _content_digest([
                [_ax_text(n.get("role")), _ax_text(n.get("name"))]
                for n in (ax.get("nodes") or []) if not n.get("ignored")
            ])
            origin = urllib.parse.urlsplit(page.url)
            origin_text = f"{origin.scheme}://{origin.netloc}"
            storage = _storage_section(
                client, origin_text, keys=include_storage_keys, fingerprints=include_storage_fingerprints, sent=sent,
            )
            network_items, console_items, dialogs, popups, flags = _take_intervals()
            network_coverage = "truncated" if flags[0] else "attach_limited"
            console_coverage = "truncated" if flags[1] else "attach_limited"
            sections = {
                "dom": _section("cdp:DOM.getDocument", "truncated" if dom_truncated else "complete", {
                    "nodes": meta["dom_nodes"], "attribute_values": "id and data-testid only",
                    "document_url": strip_userinfo(document_url), "title": title, "controls_sha256": controls_digest,
                }),
                "accessibility": _section("cdp:Accessibility.getFullAXTree", "complete", {
                    "nodes": meta["ax_nodes"], "names_sha256": names_digest,
                }),
                "scripts": _section("cdp:DOM.getDocument", "complete_within_window", {
                    "items": meta["scripts"], "note": "scripts with no DOM node are outside this section",
                }),
                "resources": _section("cdp:Page.getResourceTree", "complete", {
                    "items": resource_rows, "document_url": document_url,
                }),
                "network": _section("playwright:page.response", network_coverage, {
                    "prior_activity_available": False, "bodies": "not_requested", "items": network_items,
                }),
                "console": _section("playwright:page.console", console_coverage, {
                    "text": "not_requested", "prior_activity_available": False, "items": console_items,
                }),
                "storage": storage,
                "frames": _section("cdp:Page.getFrameTree", "truncated" if frame_truncated else "complete", {
                    "child_frames": child_frames, "contents": frame_contents, "items": frame_items,
                }),
                "shadow_roots": _section("cdp:DOM.getDocument pierce", "truncated" if shadow["truncated"] or shadow_cut else "complete", {
                    "open": shadow["open"], "closed": shadow["closed"], "count": shadow["count"],
                    "user_agent": shadow["user_agent"],
                    "contents": "open_entered" if shadow["open"] else "not_entered",
                    "elements": len(shadow_nodes), "controls": shadow_controls,
                }),
                "dialogs": _dialog_section(dialogs, dialog_policy),
                "popups": _popup_section(popups),
            }
            snapshot = assemble_observe(
                {"title": title, "elements": elements, "child_frames": child_frames, "total": len(elements), "truncated": dom_truncated},
                environment=_env(), url=page.url, start=start, limit=limit, sections=sections,
                limits=_limits(page_js, step),
            )
            return _note_emulation(snapshot, step)

        results.append(capture(None, False))
        for action_index, step in enumerate(steps, start=1):
            raw_before = page.url
            url_before = strip_userinfo(raw_before)
            secret_values.extend(_secret_values(step))
            _secrets.set(tuple(secret_values))
            press = note_press(page, step)
            try:
                outcome = perform_action(
                    page, step, timeout_ms=timeout_ms, has_touch=has_touch, browser_name=browser_name,
                    cdp_client=client, cdp_sent=sent,
                )
                if outcome.get("status") == "done" and page.url != raw_before:
                    page.wait_for_load_state("load", timeout=NAVIGATION_TIMEOUT_MS)
            except InspectError as exc:
                caught = exc
            except Exception as exc:
                caught = InspectError(
                    redact_text(f"{type(exc).__name__}: {exc}"),
                    "the step did not settle. The following snapshot was not written",
                    stage="navigate",
                )
            else:
                caught = None
                if press is not None and outcome.get("status") == "done":
                    outcome = dict(outcome)
                    outcome["press"] = press
            if caught is not None:
                public_steps.append(publish_step(
                    step,
                    {"status": "error", "page_js_called": False, "support": {}, "input": "none", "reason": caught.error},
                    url_before=url_before, url_after=strip_userinfo(page.url), index=action_index,
                ))
                failure = caught
                break
            public = publish_step(
                step, outcome, url_before=url_before, url_after=strip_userinfo(page.url), index=action_index,
            )
            public_steps.append(public)
            embedded = dict(public)
            embedded["index"] = action_index + 1
            results.append(capture(embedded, bool(outcome.get("page_js_called"))))
    except InspectError as exc:
        failure = exc
    except Exception as exc:
        failure = InspectError(
            redact_text(f"{type(exc).__name__}: {exc}"),
            "the CDP read failed; the snapshot was not written",
            stage="inspect",
        )
    if failure is not None and not want_run:
        failure.error = redact_text(failure.error)
        failure.hint = redact_text(failure.hint)
        _secrets.set(())
        return _finish(playwright, browser, failure, None)
    run = build_run(results, public_steps, dialog_policy=dialog_policy, error=failure) if want_run else None
    payload = redact_obj({"observations": results, "run": run, "ok": failure is None})
    _secrets.set(())
    return _finish(playwright, browser, None, payload)





def _child_frames(frame) -> list:
    """Child frames depth first, the order sections.frames.items lists them in."""
    found = []
    for child in frame.child_frames:
        found.append(child)
        found.extend(_child_frames(child))
    return found


def _action_locator(page, locator: str):
    text = (locator or "").strip()
    prefix, inner = _frame_prefix(text)
    if prefix:
        number = int(prefix[6:-1])
        frames = _child_frames(page.main_frame) if hasattr(page, "main_frame") else []
        if number > len(frames):
            raise InspectError(
                f"{prefix[:-1]} is not on the page",
                "run observe again; sections.frames.items lists the child frames in order",
            )
        return _action_locator(frames[number - 1], inner)  # Queried inside that frame each time, so a redraw is followed.
    if text.startswith("h:"):
        raise InspectError(
            "act does not accept a snapshot ordinal",
            "pass id:, testid:, role:, or css: so the control is queried again",
        )
    if text.startswith("id:"):
        ident = text[3:]
        if not SAFE.fullmatch(ident):
            raise InspectError("id locator has unsafe characters", "use the id: value from observe")
        return page.locator("#" + ident), True
    if text.startswith("testid:"):
        ident = text[7:]
        if not SAFE.fullmatch(ident):
            raise InspectError("testid locator has unsafe characters", "use the testid: value from observe")
        return page.get_by_test_id(ident), True
    if text.startswith("css:"):
        selector = text[4:]
        if "javascript:" in selector.lower():
            raise InspectError("css locator cannot carry a script URL", "pass a CSS selector")
        return page.locator(selector), True
    if text.startswith("role:"):
        role, name, nth = _split_role_address(text[5:])
        return page.get_by_role(role, name=name, exact=True).nth(nth), True
    raise InspectError(
        "act locator must be id:, testid:, role:, or css:",
        "observe prints those addresses; h:N is not accepted",
    )


def _note_emulation(snapshot: dict, step: dict | None = None) -> dict:
    env = snapshot.get("environment") or {}
    if env.get("emulation") and env.get("emulated_device"):
        snapshot["hint"] = snapshot.get("hint", "") + (
            f". {env['emulated_device']} is Playwright device emulation, not a physical device"
        )
    if step is not None:
        snapshot["step"] = step
    return snapshot


def act_page(*, url: str, browser_name: str, profile: str, headed: bool, channel: str | None,
             action: str, locator: str, text: str, timeout_ms: int, text_env: str | None = None,
             text_file: str | None = None, to: str | None = None, touch: bool = False,
             viewport: dict | None = None, dialog_policy: str = "dismiss") -> dict:
    step = act_arguments_to_step(action, locator, text, text_env, text_file, to, timeout_ms)
    url = loopback_target(url)
    source = viewport_source_for(profile, headed, viewport)
    secret_values = _secret_values(step)
    playwright, browser, page, has_touch = _with_browser(
        url, browser_name, profile, headed, channel, viewport=viewport, touch=touch,
    )
    failure = None
    result = None
    _secrets.set(tuple(secret_values))
    try:
        dialog_items: list[dict] = []
        popup_pages: list = []
        _watch_pages(page, dialog_policy, dialog_items, popup_pages)
        try:
            page.goto(url, wait_until="load", timeout=30000)
        except Exception as exc:
            raise InspectError(
                f"{type(exc).__name__}: {exc}",
                "check that the loopback server is up",
                stage="navigate",
            ) from exc
        outcome = perform_action(page, step, timeout_ms=timeout_ms, has_touch=has_touch, browser_name=browser_name)
        page_js = bool(outcome.get("page_js_called"))
        if browser_name == "chromium":
            try:
                client = page.context.new_cdp_session(page)
                ax = _cdp_send(client, "Accessibility.getFullAXTree", {}, [])
                names = []
                for node in ax.get("nodes") or []:
                    role_name = _ax_text(node.get("role")).lower()
                    if role_name in INTERACTIVE_ROLES and not node.get("ignored"):
                        names.append(clip(_ax_text(node.get("name"))))
                ax_section = _section("cdp:Accessibility.getFullAXTree", "complete", {"names": names})
            except Exception as exc:
                ax_section = _section("cdp:Accessibility.getFullAXTree", "unavailable", {"reason": type(exc).__name__})
        else:
            ax_section = _section(None, "not_requested")
        seen = page.viewport_size or {}
        published = publish_step(step, outcome, url_before=strip_userinfo(url), url_after=strip_userinfo(page.url), index=1)
        result = {
            "schema": SCHEMA_INSPECT,
            "ok": True,
            "operation": "act",
            "action": action,
            "status": outcome["status"],
            "locator": locator,
            "url": strip_userinfo(page.url),
            "support": outcome.get("support") or {},
            "environment": _environment(
                browser, browser_name, channel, headed, profile, seen,
                has_touch=has_touch, viewport_source=source,
            ),
            "limits": {
                "page_js_called": page_js,
                "bounded_to": [action],
                **({"quiet": outcome["quiet"]} if "quiet" in outcome else {}),
                "ordinals": "rejected",
                "dom": "not_requested",
                "selector_engine": "playwright" if page_js else "none",
                "dialog_policy": dialog_policy,
                "action_status": outcome["status"],
            },
            "sections": {
                "url": _section("playwright:page.url", "complete", {"url": strip_userinfo(page.url)}),
                "accessibility": ax_section,
                "dom": _section(None, "not_requested"),
                "storage": _section(None, "not_requested"),
                "dialogs": _dialog_section(dialog_items, dialog_policy),
                "popups": _popup_section(popup_pages),
            },
            "step": published,
            "hint": "url was captured. dom was not requested, so this result cannot say the markup was unchanged. typed values are redacted",
        }
        if "quiet" in outcome:
            result["limits"]["quiet"] = bool(outcome["quiet"])
        if outcome.get("reason"):
            result["reason"] = outcome["reason"]
        result = _note_emulation(redact_obj(result))
    except InspectError as exc:
        failure = exc
    except Exception as exc:
        failure = InspectError(
            redact_text(f"{type(exc).__name__}: {exc}"),
            "the action failed before it could write a result",
            stage="inspect",
        )
    finally:
        _secrets.set(())
    return _finish(playwright, browser, failure, result)


def read_snapshot(path: str) -> dict:
    file = Path(path)
    if not file.is_file():
        raise InspectError(f"snapshot not found: {path}", "run observe --out this path first")
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InspectError("snapshot is not JSON", "run observe again and pass that file") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA_OBSERVE:
        raise InspectError("snapshot schema is not btk-page-observe/1", "pass a file written by observe, not a locate result")
    elements = data.get("elements")
    if not isinstance(elements, list):
        raise InspectError("snapshot has no elements list", "run observe again")
    for element in elements:
        if not isinstance(element, dict) or not isinstance(element.get("address"), str) or not isinstance(element.get("handle"), str):
            raise InspectError("snapshot element is missing address or handle", "run observe again")
    return data


def _shadow_counts(snapshot: dict) -> dict | None:
    section = (snapshot.get("sections") or {}).get("shadow_roots")
    if not isinstance(section, dict) or section.get("coverage") not in COMPLETE_COVERAGE:
        return None
    counts = {}
    for key in ("open", "closed", "count"):
        value = section.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        counts[key] = value
    return counts


def _count_pair(left, right) -> dict:
    delta = right - left if isinstance(left, int) and isinstance(right, int) else None
    return {"left": left, "right": right, "delta": delta}


def compare_snapshots(left: dict, right: dict) -> dict:
    """Section relations and counts for two observe snapshots. A missing side is never same."""
    left_sections = left.get("sections") or {}
    right_sections = right.get("sections") or {}
    sections = {}
    for name in sorted(set(left_sections) | set(right_sections)):
        left_part = left_sections.get(name)
        right_part = right_sections.get(name)
        sections[name] = {
            "relation": evidence_relation(left_part, right_part),
            "left": left_part.get("coverage") if isinstance(left_part, dict) else None,
            "right": right_part.get("coverage") if isinstance(right_part, dict) else None,
        }
    left_shadow = _shadow_counts(left)
    right_shadow = _shadow_counts(right)
    shadow = {key: _count_pair(*_side(left_shadow, right_shadow, key)) for key in ("open", "closed", "count")}
    left_env = left.get("environment") if isinstance(left.get("environment"), dict) else {}
    right_env = right.get("environment") if isinstance(right.get("environment"), dict) else {}
    environment = {key: [left_env.get(key), right_env.get(key)] for key in COMPARE_ENVIRONMENT_KEYS}
    differences = [key for key, (before, after) in environment.items()
                   if before != after or (key in left_env) != (key in right_env)]
    same_environment = not differences
    hints = [
        "same, different, and unknown are section relations; a missing or truncated section is never same",
        "shadow_roots counts are null when that section was not complete on one side",
    ]
    if not same_environment:
        hints.append("environments differ; section differences may come from the browser, profile, touch, emulation, or viewport, not only the page")
    return {
        "schema": SCHEMA_COMPARE,
        "ok": True,
        "left_url": strip_userinfo(left["url"]) if isinstance(left.get("url"), str) else None,
        "right_url": strip_userinfo(right["url"]) if isinstance(right.get("url"), str) else None,
        "same_environment": same_environment,
        "environment_differences": differences,
        "environment": environment,
        "sections": sections,
        "shadow_roots": shadow,
        "child_frames": _count_pair(left.get("child_frames"), right.get("child_frames")),
        "elements": _count_pair(left.get("total"), right.get("total")),
        "hint": ". ".join(hints),
    }


def _side(left_shadow, right_shadow, key):
    return (
        left_shadow[key] if left_shadow else None,
        right_shadow[key] if right_shadow else None,
    )


def dumps(payload: dict) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


# Ported from Stagehand's sanitizeErrorMessage (packages/integrations/core/src/harness/redact.ts).
# Playwright exception text can carry URLs with keys, bearer tokens, or provider keys.
REDACTIONS = (
    (re.compile(r"([?&](?:signingKey|apiKey|api_key|token|key)=)[^&\s\"']+", re.IGNORECASE), r"\1[redacted]"),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{6})[A-Za-z0-9_-]+"), r"\1[redacted]"),
    (re.compile(r"\b(bb_(?:live|test)_[A-Za-z0-9]{4})[A-Za-z0-9_-]+"), r"\1[redacted]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), "AIza[redacted]"),
    (re.compile(r"\b(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE), r"\1[redacted]"),
)




# Ported from Playwright's resolveSmartModifierString (packages/playwright-core/src/server/input.ts).
# ControlOrMeta is Meta on macOS and Control elsewhere. Chords are split on "+" and each part resolved.
def resolve_smart_key(key: str, platform_name: str | None = None) -> str:
    name = sys.platform if platform_name is None else platform_name
    smart = "Meta" if name == "darwin" else "Control"
    return "+".join(smart if part == "ControlOrMeta" else part for part in key.split("+"))


def error_envelope(operation: str, exc: InspectError) -> dict:
    payload = {
        "schema": SCHEMA_INSPECT, "ok": False, "operation": operation, "stage": exc.stage,
        "error": redact_text(exc.error), "hint": redact_text(exc.hint),
    }
    if exc.suggestions:
        payload["suggestions"] = exc.suggestions
    return payload


def error_text(payload: dict) -> str:
    lines = [f"stage: {payload.get('stage', 'input')}", f"error: {payload.get('error')}", f"hint: {payload.get('hint')}"]
    for item in payload.get("suggestions") or []:
        score = item.get("score")
        score_text = "" if not isinstance(score, (int, float)) or isinstance(score, bool) else f" {score:.6f}"
        lines.append(f"suggest: {item.get('address')}{score_text} {item.get('name')}")
    return "\n".join(lines) + "\n"


def observe_text(payload: dict) -> str:
    env = payload["environment"]
    mode = "headless" if env.get("headless") else "headed"
    lines = [
        f"btk-page-observe/1 {env.get('os')} {env.get('browser')} {env.get('profile')} {mode} "
        f"elements={payload.get('total')} showing={len(payload.get('elements') or [])}"
    ]
    if env.get("emulation"):
        lines.append(f"emulation: {env.get('emulated_device')} real_device=false")
    elif env.get("viewport_source") == "flag":
        lines.append(f"viewport: {env.get('viewport', {}).get('width')}x{env.get('viewport', {}).get('height')} source=flag real_device=false")
    lines.extend(element_line(element) for element in payload.get("elements") or [])
    lines.append(f"hint: {payload.get('hint')}")
    return "\n".join(lines) + "\n"


def run_text(payload: dict) -> str:
    lines = [
        f"btk-page-observe-run/1 steps={len(payload.get('steps') or [])} "
        f"observations={len(payload.get('observations') or [])} ok={str(payload.get('ok')).lower()}"
    ]
    for step in payload.get("steps") or []:
        locator = step.get("locator") or ""
        redacted = " redacted" if step.get("value_source") else ""
        reason = ""
        if step.get("status") == "unsupported" and step.get("reason"):
            reason = " unsupported"
        press = step.get("press") if isinstance(step.get("press"), dict) else None
        point = ""
        if press and type(press.get("x")) is int and type(press.get("y")) is int:
            point = f" press={press.get('event')}@{press['x']},{press['y']}"
        elif press and press.get("event"):
            point = f" press={press.get('event')}"
        lines.append(f"{step.get('index')} {step.get('action')} {locator}{redacted} {step.get('status')}{reason}{point}".rstrip())
    if payload.get("error"):
        lines.append(f"error: {payload['error']}")
    if payload.get("files"):
        lines.append(f"files={len(payload['files'])}")
    lines.append(f"hint: {payload.get('hint')}")
    return "\n".join(lines) + "\n"


def locate_text(payload: dict) -> str:
    if not payload.get("ok"):
        return error_text(payload)
    lines = [element_line(element) for element in payload.get("items") or []]
    page = payload["pagination"]
    lines.append(f"returned {page['returned']} of {page['total']}; start {page['start']}")
    lines.append(f"hint: {payload.get('hint')}")
    return "\n".join(lines) + "\n"


def count_text(payload: dict) -> str:
    lines = [f"total={payload['total']} visible={payload['visible']} enabled={payload['enabled']}"]
    for role, count in payload["by_role"].items():
        lines.append(f"role {role}={count}")
    lines.append(f"hint: {payload['hint']}")
    return "\n".join(lines) + "\n"


def describe_text(payload: dict) -> str:
    if not payload.get("ok"):
        return error_text(payload)
    lines = [f"resolved_as={payload['resolved_as']}", *payload["context"], f"hint: {payload['hint']}"]
    return "\n".join(lines) + "\n"


def compare_text(payload: dict) -> str:
    lines = [f"btk-page-compare/1 same_environment={str(payload['same_environment']).lower()}"]
    if payload.get("environment_differences"):
        lines.append("environment differences: " + ", ".join(payload["environment_differences"]))
    for name, item in payload["sections"].items():
        lines.append(f"section {name}={item['relation']} left={item['left']} right={item['right']}")
    for key in ("open", "closed", "count"):
        pair = payload["shadow_roots"][key]
        lines.append(f"shadow_roots {key} left={pair['left']} right={pair['right']} delta={pair['delta']}")
    for key in ("elements", "child_frames"):
        pair = payload[key]
        lines.append(f"{key} left={pair['left']} right={pair['right']} delta={pair['delta']}")
    lines.append(f"hint: {payload['hint']}")
    return "\n".join(lines) + "\n"


def operations_text(payload: dict) -> str:
    lines = [f"{item['name']}: {item['summary']}" for item in payload["items"]]
    lines.append(f"hint: {payload['hint']}")
    return "\n".join(lines) + "\n"


def _bounded(maximum: int):
    def parse(text: str) -> int:
        if not re.fullmatch(r"(?:0|[1-9][0-9]*)", text):
            raise argparse.ArgumentTypeError("must be a whole number")
        value = int(text)
        if value > maximum:
            raise argparse.ArgumentTypeError(f"must be at most {maximum}")
        return value
    return parse


def _viewport_arg(text: str) -> dict:
    try:
        return parse_viewport(text)
    except InspectError as exc:
        raise argparse.ArgumentTypeError(exc.error) from exc


def _threshold(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number") from exc
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise argparse.ArgumentTypeError("must be from 0 to 1")
    return value


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    common.add_argument("--json", action="store_true", help="write the JSON document to stdout")
    common.add_argument("--out", help="write the JSON document to this path; the parent directory must exist")
    parser = argparse.ArgumentParser(prog="btk.py", description=__doc__.split("\n\n")[0], allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    observe = sub.add_parser("observe", parents=[common], help="passive CDP snapshot of a loopback page", allow_abbrev=False)
    observe.add_argument("target", help="http://127.0.0.1:PORT/path or http://[::1]:PORT/path")
    observe.add_argument("--browser", choices=("chromium", "firefox", "webkit"), default="chromium")
    observe.add_argument("--profile", choices=tuple(PROFILES), default="desktop")
    observe.add_argument("--channel", help="branded browser channel, for example chrome")
    observe.add_argument("--headed", action="store_true", help="launch the full browser instead of headless")
    observe.add_argument("--include-hidden", action="store_true", help="keep controls the accessibility tree ignored")
    observe.add_argument("--include-storage-keys", action="store_true", help="record storage key names, never values")
    observe.add_argument("--include-storage-fingerprints", action="store_true", help="add SHA-256 fingerprints; requires keys")
    observe.add_argument("--role", default="", help="only this role")
    observe.add_argument("--start", type=_bounded(100000), default=0)
    observe.add_argument("--limit", type=_bounded(SURVEY_LIMIT_MAX), default=SURVEY_LIMIT_DEFAULT)
    observe.add_argument("--viewport", type=_viewport_arg, default=None, help="WIDTHxHEIGHT size. Not a physical device")
    observe.add_argument("--touch", action="store_true", help="set hasTouch on the context. Not a physical device")
    observe.add_argument("--dialog-policy", choices=("dismiss", "accept"), default="dismiss",
                         help="record JavaScript dialogs. accept only when this is accept; the default dismisses")
    observe.add_argument("--timeout-ms", type=_bounded(120000), default=5000)
    observe.add_argument("--step", action="append", default=None,
                         help="repeatable action such as click:id:save or type:id:search=env:SEARCH. Values are redacted")
    observe.add_argument(
        "--out-dir",
        help="with --step, also write each observation as its own btk-page-observe/1 file in this existing directory",
    )
    observe.add_argument(
        "--after-action",
        metavar="SPEC",
        help="one step, then a second snapshot: click:LOCATOR, hover:LOCATOR, scroll:DX,DY, or scroll-into:LOCATOR",
    )
    observe.add_argument("--after-out", help="write the second snapshot here; requires --after-action and --out")
    act = sub.add_parser("act", parents=[common], help="one declared action that re-queries a locator", allow_abbrev=False)
    act.add_argument("target", help="loopback URL; a snapshot ordinal is not accepted")
    act.add_argument("--action", required=True, choices=tuple(sorted(ACT_ACTIONS)))
    act.add_argument("--locator", default="", help="id:, testid:, role:, or css: from observe")
    act.add_argument("--text", default=None, help="non-secret literal. Secrets use --text-env or --text-file and are redacted")
    act.add_argument("--text-env", default=None, help="read the action value from this environment variable")
    act.add_argument("--text-file", default=None, help="read the action value from this UTF-8 file")
    act.add_argument("--to", default=None, help="destination locator for drag")
    act.add_argument("--timeout-ms", type=_bounded(120000), default=5000)
    act.add_argument("--viewport", type=_viewport_arg, default=None, help="WIDTHxHEIGHT size. Not a physical device")
    act.add_argument("--touch", action="store_true", help="set hasTouch on the context. Not a physical device")
    act.add_argument("--dialog-policy", choices=("dismiss", "accept"), default="dismiss")
    act.add_argument("--browser", choices=("chromium", "firefox", "webkit"), default="chromium")
    act.add_argument("--profile", choices=tuple(PROFILES), default="desktop")
    act.add_argument("--channel", help="branded browser channel, for example chrome")
    act.add_argument("--headed", action="store_true")
    act.add_argument("--routes", metavar="FILE", help="JSON {route: emoji} from btk.py pages; lets goto take an emoji")
    pages_parser = sub.add_parser("pages", parents=[common], help="discover same-origin pages and give each an emoji", allow_abbrev=False)
    pages_parser.add_argument("target", help="loopback start URL")
    pages_parser.add_argument("--browser", choices=("chromium", "firefox", "webkit"), default="chromium")
    pages_parser.add_argument("--profile", choices=tuple(PROFILES), default="desktop")
    pages_parser.add_argument("--channel", help="branded browser channel, for example chrome")
    pages_parser.add_argument("--headed", action="store_true")
    pages_parser.add_argument("--max-pages", type=_bounded(len(ROUTE_POOL)), default=20)
    pages_parser.add_argument("--routes-out", metavar="FILE", help="write the {route: emoji} JSON here")
    locate_parser = sub.add_parser("locate", parents=[common], help="rank controls in a snapshot", allow_abbrev=False)
    locate_parser.add_argument("snapshot")
    locate_parser.add_argument("--query", default="")
    locate_parser.add_argument("--role", default="")
    locate_parser.add_argument("--threshold", type=_threshold, default=THRESHOLD_DEFAULT)
    locate_parser.add_argument("--start", type=_bounded(100000), default=0)
    locate_parser.add_argument("--limit", type=_bounded(PAGE_LIMIT_MAX), default=PAGE_LIMIT_DEFAULT)
    locate_parser.add_argument("--unique", action="store_true", help="fail when the top score is shared")
    count_parser = sub.add_parser("count", parents=[common], help="count controls without listing them", allow_abbrev=False)
    count_parser.add_argument("snapshot")
    count_parser.add_argument("--query", default="")
    count_parser.add_argument("--role", default="")
    count_parser.add_argument("--threshold", type=_threshold, default=THRESHOLD_DEFAULT)
    describe_parser = sub.add_parser("describe", parents=[common], help="one control and neighbor lines", allow_abbrev=False)
    describe_parser.add_argument("snapshot")
    describe_parser.add_argument("--target", required=True)
    describe_parser.add_argument("--context", type=_bounded(CONTEXT_MAX), default=CONTEXT_DEFAULT)
    compare_parser = sub.add_parser("compare", parents=[common], help="compare two observe snapshots", allow_abbrev=False)
    compare_parser.add_argument("left")
    compare_parser.add_argument("right")
    reduce_parser = sub.add_parser("reduce", parents=[common], help="reduce a recorded observe run to replayable steps", allow_abbrev=False)
    reduce_parser.add_argument("run", help="btk-page-observe-run/1 file written by observe --step")
    replay_parser = sub.add_parser("replay", parents=[common], help="replay the reduced steps of a recorded observe run", allow_abbrev=False)
    replay_parser.add_argument("run", help="btk-page-observe-run/1 file written by observe --step")
    replay_parser.add_argument("target", nargs="?", help="loopback URL; the recorded URL is used when omitted")
    replay_parser.add_argument("--timeout-ms", type=_bounded(120000), default=5000)
    sub.add_parser("operations", parents=[common], help="list commands", allow_abbrev=False)
    return parser


def parse_after_action(spec: str) -> dict:
    """Parse --after-action into one step. The same performer runs --step."""
    text = (spec or "").strip()
    if not text:
        raise InspectError("after-action is empty", "use click:, hover:, scroll:, or scroll-into:")
    lowered = text.lower()
    if lowered.startswith("click:"):
        return {"kind": "click", "locator": _require_locator(text[6:])}
    if lowered.startswith("hover:"):
        return {"kind": "hover", "locator": _require_locator(text[6:])}
    if lowered.startswith("scroll-into:"):
        return {"kind": "scroll_into", "locator": _require_locator(text[12:])}
    if lowered.startswith("scroll:"):
        body = text[7:]
        if _frame_prefix(body)[1].startswith(("id:", "testid:", "role:", "css:")):
            return {"kind": "scroll_into", "locator": _require_locator(body)}
        step = parse_step(f"scroll:{body}")
        return {"kind": "scroll", "dx": step["dx"], "dy": step["dy"]}
    raise InspectError(
        "after-action must start with click:, hover:, scroll:, or scroll-into:",
        "example: --after-action hover:id:menu",
    )


def after_action_to_step(parsed: dict) -> dict:
    kind = parsed["kind"]
    if kind == "scroll":
        return parse_step(f"scroll:{parsed['dx']},{parsed['dy']}")
    if kind == "scroll_into":
        step = parse_step(f"scroll-into-view:{parsed['locator']}")
        step["action"] = "scroll_into"
        return step
    return parse_step(f"{kind}:{parsed['locator']}")


def _check_sequence_args(args: argparse.Namespace, after_action: dict | None) -> None:
    if after_action is None or args.after_out is None or not args.out:
        raise InspectError(
            "after-action needs --out for the first snapshot and --after-out for the second",
            "pass both file paths; each file is a btk-page-observe/1 snapshot",
        )
    if Path(args.out).resolve() == Path(args.after_out).resolve():
        raise InspectError("--out and --after-out must be different files", "give each snapshot its own path")
    for path in (args.out, args.after_out):
        if not Path(path).parent.is_dir():
            raise InspectError(f"directory does not exist: {Path(path).parent}", "create the directory before --out or --after-out")


# Emoji routes. A routes file maps each route to one emoji (the format of
# fixtures/route_trail_registry.json). Ordered trails belong to route_trail.py.
ROUTE_POOL = ("🏠", "🗺", "🌍", "🕒", "🔎", "📄", "📁", "💬", "🔔", "⭐",
              "🧭", "🧪", "📊", "🛒", "👤", "🔑", "📝", "🎯", "🚪", "🧩",
              "💡", "🔗", "🎨", "🧾", "🗓", "🔐", "📣", "📷", "🎵", "🏆")
MAX_ROUTES_FILE_BYTES = 64 * 1024


def emoji_key(text: str) -> str:
    """Compare emoji without spaces or variation selectors (U+FE0E, U+FE0F)."""
    return re.sub(r"[\s\ufe0e\ufe0f]", "", text)


def load_routes(path: str) -> dict:
    """Read {route: emoji} and return {emoji key: route}. One emoji per route, no collisions."""
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise InspectError(f"cannot read routes file: {exc}", "pass the JSON file that btk.py pages wrote") from exc
    if len(raw) > MAX_ROUTES_FILE_BYTES:
        raise InspectError("routes file is too large", f"keep at most {len(ROUTE_POOL)} routes")
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise InspectError("routes file is not JSON", 'write a JSON object such as {"/": "🏠"}') from exc
    if not isinstance(data, dict) or not 1 <= len(data) <= len(ROUTE_POOL):
        raise InspectError("routes file must map 1 to %d routes to emoji" % len(ROUTE_POOL), 'write a JSON object such as {"/": "🏠"}')
    routes: dict = {}
    for route, emoji in data.items():
        if not isinstance(route, str) or not route.startswith("/") or len(route) > 512 or any(c.isspace() or c == "#" for c in route):
            raise InspectError(f"bad route {route!r}", "routes start with / and contain no spaces or #")
        key = emoji_key(emoji) if isinstance(emoji, str) else ""
        if not key:
            raise InspectError(f"route {route} needs one emoji as its value", 'write {"/": "🏠"}')
        if key in routes:
            raise InspectError(f"emoji {emoji} is used by two routes", "give each route its own emoji")
        routes[key] = route
    return routes


def origin_of(target: str) -> str:
    parts = urllib.parse.urlsplit(loopback_target(target))
    return f"{parts.scheme}://{parts.netloc}"


def route_url(emoji: str, origin: str, routes: dict | None) -> str:
    if routes is None:
        raise InspectError(f"{emoji} is not a URL", "pass a loopback URL, or --routes FILE to use an emoji")
    route = routes.get(emoji_key(emoji))
    if route is None:
        raise InspectError(f"no route for emoji {emoji}", "run btk.py pages to list the pages and their emoji")
    return loopback_target(origin + route)


def goto_target(text: str, origin: str, routes: dict | None) -> str:
    """A goto target is a loopback URL, or a page emoji from --routes."""
    if text.startswith(("http://", "https://")):
        return loopback_target(text)
    return route_url(text, origin, routes)


PAGE_LINK_LIMIT = 256
TOTAL_LINK_LIMIT = 2048


def discover_pages(*, url: str, browser_name: str, profile: str, headed: bool, channel: str | None, max_pages: int) -> dict:
    """Breadth-first walk of same-origin links from a loopback start page; emoji are assigned afterwards."""
    start = loopback_target(url)
    origin = origin_of(start)
    start_route = urllib.parse.urlsplit(start).path or "/"
    playwright, browser, page, _has_touch = _with_browser(start, browser_name, profile, headed, channel)
    failure = None
    result = None
    try:
        queue = [start_route]
        seen = {start_route}
        found: list = []
        skipped = 0
        inspected = 0
        limited = False
        queue_peak = 1
        index = 0
        while index < len(queue) and len(found) < max_pages:
            route = queue[index]
            index += 1
            try:
                page.goto(origin + route, wait_until="load", timeout=30000)
            except Exception as exc:
                raise InspectError(
                    f"{type(exc).__name__}: {exc}",
                    "check that the loopback server is up",
                    stage="navigate",
                ) from exc
            found.append(route)
            anchors = page.locator("a[href]")
            link_count = anchors.count()
            budget = min(PAGE_LINK_LIMIT, TOTAL_LINK_LIMIT - inspected)
            if link_count > budget:
                limited = True
            for number in range(min(link_count, budget)):
                anchor = anchors.nth(number)
                inspected += 1
                # Attribute reads only: pages never runs page script, so observe's one-evaluate rule holds.
                link = urllib.parse.urlsplit(urllib.parse.urljoin(page.url, anchor.get_attribute("href") or ""))
                if f"{link.scheme}://{link.netloc}" != origin:
                    skipped += 1
                    continue
                path = link.path or "/"
                if path not in seen:
                    if len(queue) >= max_pages:
                        limited = True
                        continue
                    seen.add(path)
                    queue.append(path)
                    queue_peak = max(queue_peak, len(queue))
        routes = {route: ROUTE_POOL[number] for number, route in enumerate(found)}
        result = {
            "schema": "btk-page-routes/1",
            "ok": True,
            "origin": origin,
            "routes": routes,
            "pages": [{"route": route, "emoji": routes[route]} for route in found],
            "truncated": limited or index < len(queue),
            "links_inspected": inspected,
            "link_limits": {"per_page": PAGE_LINK_LIMIT, "total": TOTAL_LINK_LIMIT},
            "queue_peak": queue_peak,
            "skipped_external_links": skipped,
            "hint": "pass the routes file to observe --trail or act --action goto; link text is not recorded; query strings and fragments are ignored",
        }
    except InspectError as exc:
        failure = exc
    except Exception as exc:
        failure = InspectError(f"{type(exc).__name__}: {exc}", "run pages again", stage="inspect")
    return _finish(playwright, browser, failure, result)


def _write_snapshot(path: str, payload: dict) -> None:
    try:
        Path(path).write_text(dumps(payload), encoding="utf-8", newline="\n")
    except OSError as exc:
        raise InspectError(f"cannot write {path}: {exc}", "choose a writable file path") from exc


def dispatch(args: argparse.Namespace) -> tuple[dict, str, int]:
    if args.command == "operations":
        payload = operations()
        return payload, operations_text(payload), 0
    if args.command == "observe":
        if args.limit < 1:
            raise InspectError("limit must be at least 1", f"use 1..{SURVEY_LIMIT_MAX}")
        if args.timeout_ms < 1:
            raise InspectError("timeout-ms must be at least 1", "use 1..120000")
        steps: list = []
        want_run = False
        after_action = parse_after_action(args.after_action) if args.after_action is not None else None
        if args.step and (after_action is not None or args.after_out is not None):
            raise InspectError(
                "--step and --after-action cannot be combined",
                "pass --step for a sequence, or --after-action with --after-out for one step",
            )
        if args.out_dir and (not args.step or after_action is not None or args.after_out is not None):
            raise InspectError(
                "--out-dir is the per-step slice of an observe --step run",
                "pass --step. A single snapshot still uses --out. --after-action keeps --out and --after-out",
            )
        if args.out_dir and not Path(args.out_dir).is_dir():
            raise InspectError(
                f"directory does not exist: {args.out_dir}",
                "create the directory before --out-dir",
            )
        if after_action is not None or args.after_out is not None:
            _check_sequence_args(args, after_action)
            steps = [after_action_to_step(after_action)]
        elif args.step:
            if len(args.step) > MAX_STEPS:
                raise InspectError(f"at most {MAX_STEPS} steps", "split the session into shorter observe commands")
            steps = [parse_step(item) for item in args.step]
            want_run = True
        session = observe_page(
            url=args.target, browser_name=args.browser, profile=args.profile, headed=args.headed,
            channel=args.channel or None, include_hidden=args.include_hidden,
            include_storage_keys=args.include_storage_keys,
            include_storage_fingerprints=args.include_storage_fingerprints,
            role=args.role, start=args.start, limit=args.limit, steps=steps, want_run=want_run,
            dialog_policy=args.dialog_policy, timeout_ms=args.timeout_ms, viewport=args.viewport,
            touch=args.touch,
        )
        if want_run:
            payload = session["run"]
            if args.out_dir:
                payload = dict(payload)
                payload["files"] = write_observation_slices(args.out_dir, payload.get("observations") or [])
                payload["hint"] = (payload.get("hint") or "") + (
                    " files are the same btk-page-observe/1 objects as observations, one per snapshot. "
                    "The run envelope stays btk-page-observe-run/1; there is no second schema."
                )
            return payload, run_text(payload), 0 if payload.get("ok") else 2
        observations = session["observations"]
        payload = observations[0]
        text_out = observe_text(payload)
        if len(observations) == 2:
            _write_snapshot(args.after_out, observations[1])
            step = observations[1].get("step") or {}
            label = f"{step.get('action', 'step')}:{step.get('target', '')}"
            text_out += f"after-action {label}: second snapshot written to {args.after_out}\n"
        return payload, text_out, 0
    if args.command == "act":
        if args.timeout_ms < 1:
            raise InspectError("timeout-ms must be at least 1", "use 1..120000")
        if args.action == "goto":
            args.text = goto_target(args.text, origin_of(args.target), load_routes(args.routes) if args.routes else None)
        payload = act_page(
            url=args.target, browser_name=args.browser, profile=args.profile, headed=args.headed,
            channel=args.channel or None, action=args.action, locator=args.locator,
            text=args.text, timeout_ms=args.timeout_ms, text_env=args.text_env, text_file=args.text_file,
            to=args.to, touch=args.touch, viewport=args.viewport, dialog_policy=args.dialog_policy,
        )
        text_out = f"action={payload['action']} status={payload.get('status')} url={payload['url']}\nhint: {payload['hint']}\n"
        return payload, text_out, 0
    if args.command == "pages":
        if args.max_pages < 1:
            raise InspectError("max-pages must be at least 1", "use 1..%d" % len(ROUTE_POOL))
        if args.routes_out and not Path(args.routes_out).parent.is_dir():
            raise InspectError(f"directory does not exist: {Path(args.routes_out).parent}", "create the directory before --routes-out")
        payload = discover_pages(url=args.target, browser_name=args.browser, profile=args.profile, headed=args.headed,
                                 channel=args.channel or None, max_pages=args.max_pages)
        if args.routes_out:
            try:
                Path(args.routes_out).write_text(json.dumps(payload["routes"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except OSError as exc:
                raise InspectError(f"cannot write {args.routes_out}: {exc}", "choose a writable file path") from exc
            payload["routes_file"] = args.routes_out
        text_out = "".join(f"{page['emoji']} {page['route']}\n" for page in payload["pages"])
        return payload, text_out, 0
    if args.command == "compare":
        payload = compare_snapshots(read_snapshot(args.left), read_snapshot(args.right))
        return payload, compare_text(payload), 0
    if args.command == "reduce":
        payload = reduce_run(read_run(args.run))
        return payload, replay_text(payload), 0 if payload.get("ok") else 2
    if args.command == "replay":
        recorded = read_run(args.run)
        reduced = reduce_run(recorded)
        if not reduced.get("ok"):
            reduced["error"] = "recorded run cannot be reduced to replayable steps"
            return reduced, replay_text(reduced), 2
        target = args.target or reduced.get("url")
        if not isinstance(target, str) or not target:
            raise InspectError("replay needs a loopback URL", "pass the URL, or record one on the first observation")
        viewport = None
        recorded_viewport = reduced.get("viewport") if isinstance(reduced.get("viewport"), dict) else {}
        if reduced.get("viewport_source") == "flag" and type(recorded_viewport.get("width")) is int and type(recorded_viewport.get("height")) is int:
            viewport = {"width": recorded_viewport["width"], "height": recorded_viewport["height"]}
        steps = [parse_step(token) for token in reduced["steps"]]
        session = observe_page(
            url=target,
            browser_name=reduced.get("browser") or "chromium",
            profile=reduced.get("profile") or "desktop",
            headed=reduced.get("headless") is False,
            channel=None,
            include_hidden=False,
            include_storage_keys=False,
            include_storage_fingerprints=False,
            role="",
            start=0,
            limit=SURVEY_LIMIT_DEFAULT,
            steps=steps,
            want_run=True,
            dialog_policy=recorded.get("dialog_policy") or "dismiss",
            timeout_ms=args.timeout_ms,
            viewport=viewport,
            touch=bool(reduced.get("has_touch")),
        )
        replayed = session["run"]
        recorded_steps = recorded.get("steps") or []
        replay_steps = replayed.get("steps") or []
        steps_match = len(recorded_steps) == len(replay_steps) and all(
            left.get("action") == right.get("action")
            and (left.get("locator") or "") == (right.get("locator") or "")
            and left.get("status") == right.get("status")
            for left, right in zip(recorded_steps, replay_steps)
        )
        recorded_final = (recorded.get("observations") or [None])[-1]
        replay_final = (replayed.get("observations") or [None])[-1]
        relation = "unknown"
        if isinstance(recorded_final, dict) and isinstance(replay_final, dict):
            compared = compare_snapshots(recorded_final, replay_final)
            relations = [
                part.get("relation")
                for part in (compared.get("sections") or {}).values()
                if isinstance(part, dict)
            ]
            if relations and all(item == "same" for item in relations) and compared.get("same_environment"):
                relation = "same"
            elif any(item == "different" for item in relations):
                relation = "different"
            else:
                relation = "unknown"
        reduced["replay"] = {
            "ok": bool(replayed.get("ok")) and steps_match,
            "steps_match": steps_match,
            "final_relation": relation,
            "run": replayed,
        }
        reduced["ok"] = bool(reduced["replay"]["ok"])
        reduced["hint"] = (
            "replay re-runs the reduced --step tokens. "
            "steps_match compares action, locator, and status; ok reports execution, not state equivalence. "
            "final_relation reuses compare and stays unknown when a section is missing"
        )
        return reduced, replay_text(reduced), 0 if reduced.get("ok") else 2
    snapshot = read_snapshot(args.snapshot)
    elements = snapshot["elements"]
    if args.command == "count":
        payload = count_elements(elements, query=args.query, role=args.role, threshold=args.threshold)
        return payload, count_text(payload), 0
    if args.command == "locate":
        if args.limit < 1:
            raise InspectError("limit must be at least 1", f"use 1..{PAGE_LIMIT_MAX}")
        payload = locate(
            elements, query=args.query, role=args.role, threshold=args.threshold,
            start=args.start, limit=args.limit, unique=args.unique,
        )
        return payload, locate_text(payload), 0 if payload["ok"] else 1
    if args.context < 0:
        raise InspectError("context must be at least 0", f"use 0..{CONTEXT_MAX}")
    payload = describe_element(elements, args.target, context=args.context)
    return payload, describe_text(payload), 0 if payload["ok"] else 1


def observation_file_name(index: int, observation: dict) -> str:
    """00-initial.json, then NN-action.json. The index keeps repeated actions distinct."""
    if index == 0:
        return "00-initial.json"
    step = observation.get("step") if isinstance(observation, dict) else None
    action = step.get("action") if isinstance(step, dict) else None
    slug = re.sub(r"[^a-z0-9-]", "-", str(action or "step"))
    return f"{index:02d}-{slug}.json"


def write_observation_slices(directory: str, observations: list) -> list[str]:
    """Write each btk-page-observe/1 object already stored on the run. No second schema."""
    files = []
    for index, observation in enumerate(observations):
        if not isinstance(observation, dict) or observation.get("schema") != SCHEMA_OBSERVE:
            continue
        path = str(Path(directory) / observation_file_name(index, observation))
        _write_snapshot(path, observation)
        files.append(path)
    return files


def emit(payload: dict, text: str, code: int, args: argparse.Namespace) -> int:
    payload = redact_obj(payload)
    text = redact_text(text)
    raw = dumps(payload)
    if args.out:
        path = Path(args.out)
        if not path.parent.exists():
            sys.stderr.write(f"error: directory does not exist: {path.parent}\nhint: create the directory before --out\n")
            return 2
        try:
            path.write_text(raw, encoding="utf-8", newline="\n")
        except OSError as exc:
            sys.stderr.write(f"error: cannot write {path}: {exc}\nhint: choose a writable file path\n")
            return 2
    if args.json or not payload.get("ok", True):
        if args.json:
            sys.stdout.write(raw)
        else:
            sys.stderr.write(text)
    else:
        sys.stdout.write(text)
    return code


def page_main(argv: list[str] | None = None, *, parser=None, handler=None) -> int:
    """Run a page command with shared JSON, redaction and error handling."""
    parser = build_parser() if parser is None else parser
    handler = dispatch if handler is None else handler
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 0 if code is None else int(code)
    try:
        payload, text, code = handler(args)
    except InspectError as exc:
        payload = error_envelope(args.command, exc)
        return emit(payload, error_text(payload), exc.code, args)
    return emit(payload, text, code, args)


# ---- 📸 evidence: screenshot PNGs and their receipts -------------------------------------------------------------
# check-png, check-evidence (one PNG per project), check-capture-evidence / write-capture-evidence (multi-capture receipts)
# and probe-capture-rejections. These were tools/check_png.py, check_evidence.py, check_capture_evidence.py,
# write_capture_evidence.py and probe_capture_rejections.py; the commands keep their arguments and exit codes.

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def png_dimensions(data: bytes) -> tuple[int, int]:
    """Validate chunk framing, CRCs and required chunks; return positive IHDR dimensions.

    This is structural evidence validation, not pixel decoding or visual verification.
    Read chunk bodies through a memoryview, without copying large IDAT payloads.
    """
    if len(data) < 33 or data[:8] != PNG_SIGNATURE:
        raise ValueError("not a valid PNG header")
    if struct.unpack_from(">I", data, 8)[0] != 13 or data[12:16] != b"IHDR":
        raise ValueError("not a valid PNG IHDR")
    width, height = struct.unpack_from(">II", data, 16)
    if not width or not height:
        raise ValueError("invalid PNG dimensions")
    view = memoryview(data)
    offset = 8
    seen_idat = False
    while offset < len(view):
        if len(view) - offset < 12:
            raise ValueError("truncated PNG chunk")
        size, kind = struct.unpack_from(">I4s", view, offset)
        end = offset + 12 + size
        if end > len(view):
            raise ValueError("truncated PNG chunk")
        if binascii.crc32(view[offset + 4:end - 4]) != struct.unpack_from(">I", view, end - 4)[0]:
            raise ValueError("PNG chunk CRC mismatch")
        if kind == b"IHDR" and offset != 8:
            raise ValueError("duplicate PNG IHDR")
        if kind == b"IDAT":
            seen_idat = True
        if kind == b"IEND":
            if size or not seen_idat or end != len(view):
                raise ValueError("invalid PNG IEND or missing IDAT")
            return width, height
        offset = end
    raise ValueError("PNG has no terminal IEND")


def record_screenshot(engine: str, screenshot: Path, root: Path, *, run_id: str, head_sha: str) -> dict:
    """Record one engine's existing PNG; no browser launch or freshness claim.

    Preserve the established browser-screenshot-evidence/1 contract used by
    independent Playwright/Stagehand captures and Ironmate slide previews.
    """
    if engine not in ("playwright", "stagehand"):
        raise ValueError("unsupported browser engine")
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id is required")
    if not isinstance(head_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", head_sha):
        raise ValueError("head_sha must be a lowercase 40-character Git SHA")
    base = Path(root).resolve(strict=True)
    image = Path(screenshot).resolve(strict=True)
    if not base.is_dir() or not image.is_relative_to(base) or not image.is_file() or image.suffix.lower() != ".png":
        raise ValueError("screenshot must be a PNG file within the evidence root")
    data = image.read_bytes()
    png_dimensions(data)
    return {
        "schema": "browser-screenshot-evidence/1",
        "engine": engine,
        "run_id": run_id,
        "head_sha": head_sha,
        "screenshot": image.relative_to(base).as_posix(),
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def check_png_cli(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if len(argv) < 1:
        print("usage: btk.py check-png FILE [...]", file=sys.stderr)
        return 2
    if argv[0] in {"-h", "--help"}:
        print("usage: btk.py check-png FILE [...]\nValidate PNG framing, dimensions, required chunks, and CRCs; print dimensions.")
        return 0
    for raw in argv:
        path = Path(raw)
        try:
            data = path.read_bytes()
            width, height = png_dimensions(data)
        except (OSError, ValueError) as exc:                          # one line on stderr, not a traceback
            print(f"{path}: {getattr(exc, 'strerror', None) or exc}", file=sys.stderr)
            return 1
        print(f"{path}: png {width}x{height} {len(data)} bytes")
    return 0


def check_evidence(directory: Path, pattern: str, expected: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Validate screenshot evidence by project identity, not by file count.
    
    Each successful test attempt writes a metadata JSON file next to its PNG::
    
        {"runtime": "node", "project": "mobile-webkit", "stage": "complete", "artifact": "evidence.png"}
    
    ``artifact`` is a file name relative to the metadata file. This reads
    every metadata file under DIR that matches ``--pattern`` and fails unless each
    ``--expect`` project (exact name) has at least one ``complete`` record whose
    artifact is a valid PNG. Every ``complete`` record found is validated,
    including retry attempts (``SUCCESS_COUNT_VS_RETRY_ARTIFACTS``). A missing
    project is named even when the evidence of other projects exists. When the
    metadata records ``width``/``height``, they must match the PNG header.
    
    Stdlib only; runs under ``python -S``.
    
    Exit codes: 0 = every expected project has valid evidence; 1 = missing or
    invalid evidence; 2 = usage error.

    Returns ``(ok, notes, problems)`` lines; the evidence is valid when ``problems`` is empty."""
    ok: list[str] = []
    notes: list[str] = []
    problems: list[str] = []
    counts: dict[str, int] = {}
    if not directory.is_dir():
        problems.append(f"{directory}: no such directory")
    for meta in sorted(directory.glob(pattern)) if directory.is_dir() else []:
        if not meta.is_file():
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            problems.append(f"{meta}: unreadable metadata: {exc}")
            continue
        project = data.get("project") if isinstance(data, dict) else None
        if not isinstance(project, str) or not project:
            problems.append(f'{meta}: metadata has no "project"')
            continue
        if data.get("stage") != "complete":
            notes.append(f"{meta}: {project} attempt ended at stage {data.get('stage')!r}; not counted")
            continue
        artifact = data.get("artifact")
        if not isinstance(artifact, str) or not artifact:
            problems.append(f'{meta}: complete record for {project} has no "artifact"')
            continue
        png = meta.parent / artifact
        try:
            width, height = png_dimensions(png.read_bytes())
        except (OSError, ValueError) as exc:
            problems.append(f"{meta}: artifact {png} for {project}: {exc}")
            continue
        recorded = (data.get("width"), data.get("height"))
        if recorded != (None, None) and recorded != (width, height):
            problems.append(f"{png}: metadata says {recorded[0]}x{recorded[1]}, PNG header says {width}x{height}")
            continue
        counts[project] = counts.get(project, 0) + 1
        ok.append(f"ok {project}: {png} png {width}x{height}")
    missing = [project for project in expected if project not in counts]
    if missing:
        problems.append(f"missing complete evidence for project(s): {', '.join(missing)}")
    unexpected = sorted(set(counts) - set(expected))
    if unexpected:
        notes.append(f"evidence for project(s) not in --expect: {', '.join(unexpected)}")
    return ok, notes, problems


def check_evidence_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="btk.py check-evidence", description="Validate screenshot evidence by exact project identity.")
    parser.add_argument("directory", type=Path, help="directory that holds the evidence")
    parser.add_argument("--pattern", default="**/evidence.json", help="metadata glob under DIR (default: %(default)s)")
    parser.add_argument("--expect", required=True, help="comma-separated project names that must have evidence")
    args = parser.parse_args(argv)
    expected = [name.strip() for name in args.expect.split(",") if name.strip()]
    if not expected:
        parser.error("--expect needs at least one project name")
    ok, notes, problems = check_evidence(args.directory, args.pattern, expected)
    for line in ok:
        print(line)
    for line in notes:
        print(f"note: {line}", file=sys.stderr)
    for line in problems:
        print(f"error: {line}", file=sys.stderr)
    return 1 if problems else 0


def capture_names(raw: str) -> list[str]:
    names = raw.split(",")
    if any(not name or name != name.strip() for name in names) or len(set(names)) != len(names):
        raise argparse.ArgumentTypeError("use distinct, nonempty comma-separated names")
    return names


def full_sha(raw: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", raw):
        raise argparse.ArgumentTypeError("expected a full lowercase Git SHA")
    return raw


def check_capture_evidence(directory: Path, pattern: str, expected: list[str], captures: list[str],
          sha: str, canonical=None, run_id=None, run_attempt=None) -> tuple[bool, list[str], list[str]]:
    """Multi-capture receipts (``captures[]`` with file, bytes, sha256[, width, height]): require a whole capture set per
    project; validate every matching receipt/retry. Returns ``(ok, notes, problems)``."""
    problems = []
    notes = []
    covered = set()
    if not expected or not captures or len(set(expected)) != len(expected) or len(set(captures)) != len(captures):
        return False, notes, ["expected projects and captures must be nonempty and distinct"]
    metadata = {}
    if canonical is not None:
        try:
            metadata = {"sha": canonical["head"]["sha"],
                        "committed_at": canonical["head"]["timestamp"],
                        "generated_at": canonical["generated_at"]}
            if metadata["sha"] != sha or any(not isinstance(v, str) or not v for v in metadata.values()):
                raise ValueError("canonical SHA/timestamps missing or inconsistent with expected SHA")
        except (KeyError, TypeError, ValueError) as exc:
            return False, notes, [f"invalid canonical metadata: {exc}"]
    if run_id is None or run_attempt is None:
        notes.append("run identity not fully checked; use a clean output directory for this attempt")
    try:
        receipts = sorted(directory.glob(pattern))
    except (ValueError, NotImplementedError) as exc:
        return False, notes, [f"invalid receipt pattern: {exc}"]
    root = directory.resolve()
    for path in receipts:
        try:
            path.resolve().relative_to(root)
            receipt = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(receipt, dict):
                raise ValueError("receipt must be an object")
            project = receipt.get("project")
            if not isinstance(project, str) or not project:
                raise ValueError("missing project")
            if receipt.get("stage", "complete") != "complete":
                notes.append(f"{path}: incomplete receipt ignored")
                continue
            if receipt.get("sha") != sha:
                raise ValueError("SHA does not match expected checkout")
            for key, value in metadata.items():
                if receipt.get(key) != value:
                    raise ValueError(f"{key} does not match canonical metadata")
            for key, value in (("run_id", run_id), ("run_attempt", run_attempt)):
                if value is not None and receipt.get(key) != value:
                    raise ValueError(f"{key} does not match expected identity")
            records = receipt.get("captures")
            if not isinstance(records, list) or not records:
                raise ValueError("captures must be a nonempty list")
            seen = set()
            for record in records:
                if not isinstance(record, dict):
                    raise ValueError("capture must be an object")
                filename = record.get("file")
                if not isinstance(filename, str) or not filename or filename in seen:
                    raise ValueError("capture file must be nonempty and unique")
                seen.add(filename)
                relative = Path(filename)
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("capture path must stay inside the receipt directory")
                image = (path.parent / relative).resolve()
                image.relative_to(path.parent.resolve())
                image.relative_to(root)
                data = image.read_bytes()
                width, height = png_dimensions(data)
                if type(record.get("bytes")) is not int or record["bytes"] != len(data):
                    raise ValueError(f"{filename}: byte count mismatch")
                if record.get("sha256") != hashlib.sha256(data).hexdigest():
                    raise ValueError(f"{filename}: SHA-256 mismatch")
                for key, value in (("width", width), ("height", height)):
                    if key in record and (type(record[key]) is not int or record[key] != value):
                        raise ValueError(f"{filename}: {key} mismatch")
            missing = set(captures) - seen
            if missing:
                raise ValueError("missing captures: " + ", ".join(sorted(missing)))
            covered.add(project)
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            problems.append(f"{path}: {exc}")
    for project in expected:
        if project not in covered:
            problems.append(f"missing complete capture set for project: {project}")
    extra = covered - set(expected)
    if extra:
        notes.append("additional validated projects: " + ", ".join(sorted(extra)))
    return not problems, notes, problems


def check_capture_evidence_cli(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="btk.py check-capture-evidence", description="Validate multi-capture receipts and provenance.")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--pattern", default="**/evidence.json")
    parser.add_argument("--expect", required=True, type=capture_names, help="required projects")
    parser.add_argument("--captures", required=True, type=capture_names, help="required capture file names")
    parser.add_argument("--sha", required=True, type=full_sha, help="tested checkout SHA")
    parser.add_argument("--canonical", type=Path, help="JSON with head.sha, head.timestamp, generated_at")
    parser.add_argument("--run-id", help="exact receipt run_id string")
    parser.add_argument("--run-attempt", help="exact receipt run_attempt string")
    args = parser.parse_args(argv)
    try:
        canonical = json.loads(args.canonical.read_text(encoding="utf-8")) if args.canonical else None
        if args.canonical and not isinstance(canonical, dict):
            raise ValueError("canonical metadata must be an object")
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"invalid canonical metadata: {exc}", file=sys.stderr)
        return 1
    ok, notes, problems = check_capture_evidence(args.directory, args.pattern, args.expect, args.captures,
                                args.sha, canonical, args.run_id, args.run_attempt)
    for note in notes[:20]:
        print("note: " + note)
    for problem in problems[:20]:
        print("error: " + problem, file=sys.stderr)
    if len(notes) > 20 or len(problems) > 20:
        print(f"{len(notes)} notes, {len(problems)} errors; output limited to 20 each")
    print("capture evidence: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def write_capture_evidence_cli(argv=None) -> int:
    """Seal a current-run capture bundle; failed/skipped bundles cannot cover success.
    
    Call only after the owning application's capture/assertion step. Clear old output
    before capture; this tool cannot tell whether an unchanged PNG was freshly taken."""
    parser = argparse.ArgumentParser(prog="btk.py write-capture-evidence", description="Seal a current-run capture bundle; failed/skipped bundles cannot cover success.")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--receipt", default="evidence.json")
    parser.add_argument("--project", required=True)
    parser.add_argument("--captures", required=True, type=capture_names)
    parser.add_argument("--sha", required=True, type=full_sha)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True)
    parser.add_argument("--stage", choices=("complete", "failed", "skipped"), required=True)
    parser.add_argument("--canonical", type=Path)
    args = parser.parse_args(argv)
    if Path(args.receipt).name != args.receipt or not args.run_id or not args.run_attempt or not args.project:
        parser.error("receipt must be a filename; project and run identity must be nonempty")
    args.directory.mkdir(parents=True, exist_ok=True)
    receipt = {"stage": args.stage, "project": args.project, "sha": args.sha,
               "run_id": args.run_id, "run_attempt": args.run_attempt, "captures": []}
    target = args.directory / args.receipt
    # Remove any previous complete receipt before reading this attempt's inputs.
    target.unlink(missing_ok=True)
    canonical = None
    try:
        if args.canonical:
            canonical = json.loads(args.canonical.read_text(encoding="utf-8"))
            receipt.update(committed_at=canonical["head"]["timestamp"], generated_at=canonical["generated_at"])
        for filename in args.captures:
            relative = Path(filename)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("capture must stay inside the receipt directory")
            image = (args.directory / relative).resolve()
            image.relative_to(args.directory.resolve())
            if args.stage != "complete" and not image.is_file():
                continue
            data = image.read_bytes()
            width, height = png_dimensions(data)
            receipt["captures"].append({"file": filename, "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(), "width": width, "height": height})
        target.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        if args.stage == "complete":
            ok, _, errors = check_capture_evidence(args.directory, args.receipt, [args.project], args.captures,
                args.sha, canonical, args.run_id, args.run_attempt)
            if not ok:
                raise ValueError("; ".join(errors))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        receipt.update(stage="failed", error=str(exc))
        target.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(str(exc), file=sys.stderr)
        return 1
    print(f"capture receipt: {args.stage} ({args.project})")
    return 0


def probe_capture_rejections_cli(argv=None) -> int:
    """Check a real capture bundle, then require four mutated copies to be rejected."""
    parser = argparse.ArgumentParser(prog="btk.py probe-capture-rejections", description="Check a real capture bundle, then require four mutated copies to be rejected.")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--pattern", default="**/evidence.json")
    parser.add_argument("--expect", required=True, type=capture_names)
    parser.add_argument("--captures", required=True, type=capture_names)
    parser.add_argument("--sha", required=True, type=full_sha)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True)
    args = parser.parse_args(argv)
    def check(root):
        return check_capture_evidence(root, args.pattern, args.expect, args.captures,
                               args.sha, run_id=args.run_id, run_attempt=args.run_attempt)
    ok, _, errors = check(args.directory)
    if not ok:
        raise SystemExit("baseline failed: " + "; ".join(errors))
    for mutation in ("missing-image", "wrong-hash", "stale-run", "failed-receipt"):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bundle"
            shutil.copytree(args.directory, root)
            paths = list(root.glob(args.pattern))
            for path in paths:
                receipt = json.loads(path.read_text(encoding="utf-8"))
                if receipt.get("stage") != "complete":
                    continue
                if mutation == "missing-image":
                    (path.parent / receipt["captures"][0]["file"]).unlink(missing_ok=True)
                elif mutation == "wrong-hash":
                    receipt["captures"][0]["sha256"] = "0" * 64
                elif mutation == "stale-run":
                    receipt["run_id"] = args.run_id + "-old"
                else:
                    receipt["stage"] = "failed"
                path.write_text(json.dumps(receipt), encoding="utf-8")
            if check(root)[0]:
                raise SystemExit("mutation unexpectedly accepted: " + mutation)
            print("correctly rejected: " + mutation)
    return 0


# ---- local JavaScript inventory --------------------------------------------------------

_JS_ESCAPE = r"\\(?:\r\n|[\s\S])"
_JS_QUOTE = rf"""(?:"(?:{_JS_ESCAPE}|[^"\\\n])*"|'(?:{_JS_ESCAPE}|[^'\\\n])*')"""
_JS_GAP = r"(?:\s|/\*[\s\S]*?\*/|//[^\n]*(?:\n|$))*"
_JS_TOKENS = re.compile(
    r"//[^\n]*|/\*[\s\S]*?\*/|" + _JS_QUOTE + r"|`(?:\\.|[^`\\])*`|"
    r"(?<![\w$.])(?:import|export|require)\b"
)
_JS_DYNAMIC = re.compile(_JS_GAP + r"\(" + _JS_GAP + "(" + _JS_QUOTE + ")" + _JS_GAP + r"(?=[,)])")
_JS_STATIC = re.compile(
    _JS_GAP + r"(?:(?:[\w$]+" + _JS_GAP + r"(?:," + _JS_GAP + r")?)?"
    r"(?:\{[^{};]*\}|\*(?:" + _JS_GAP + r"as\s+[\w$]+)?)?" + _JS_GAP + r"\bfrom\b" + _JS_GAP + r")?"
    + "(" + _JS_QUOTE + ")"
)


def _js_references(source, first_line=1):
    from bisect import bisect_left
    newlines = [m.start() for m in re.finditer("\n", source)]
    for token in _JS_TOKENS.finditer(source):
        if token.group() not in ("import", "export", "require"):
            continue
        if token.group() == "require":
            match = _JS_DYNAMIC.match(source, token.end())
            kind = "require"
        else:
            match = _JS_DYNAMIC.match(source, token.end()) if token.group() == "import" else None
            kind = "dynamic-import" if match else "static-import"
            match = match or _JS_STATIC.match(source, token.end())
        if match:
            yield first_line + bisect_left(newlines, token.start()), kind, match[1][1:-1]


class _ScriptTags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []
        self.inline = False

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "link" and "modulepreload" in (attr.get("rel") or "").lower().split() and attr.get("href"):
            self.refs.append((self.getpos()[0], "modulepreload", attr["href"]))
        if tag == "script":
            mime = (attr.get("type") or "").lower().split(";")[0].strip()
            executable = mime in ("", "module", "text/javascript", "application/javascript", "text/ecmascript", "application/ecmascript")
            self.inline = executable and "src" not in attr
            if executable and attr.get("src"):
                self.refs.append((self.getpos()[0], "script-src", attr["src"]))

    def handle_data(self, data):
        if self.inline:
            self.refs.extend(_js_references(data, self.getpos()[0]))

    def handle_endtag(self, tag):
        if tag == "script":
            self.inline = False


def _js_rows(root, needle, *, inventory):
    def raise_error(error):
        raise error

    for directory, dirs, names in os.walk(root, onerror=raise_error):
        dirs[:] = sorted(d for d in dirs if d not in (".git", "node_modules", ".venv", "venv", "__pycache__"))
        for name in sorted(names):
            path = Path(directory, name)
            ext = path.suffix.lower()
            if ext not in (".js", ".mjs", ".cjs", ".html", ".htm") or path.is_symlink() or not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            data = path.read_bytes()
            source = data.decode("utf-8-sig", errors="replace")
            if ext in (".html", ".htm"):
                parser = _ScriptTags()
                parser.feed(source)
                parser.close()
                refs = parser.refs
            else:
                if inventory and needle in rel.casefold():
                    yield "files", {"path": rel, "bytes": len(data)}
                if inventory and needle:
                    for line, value in enumerate(source.splitlines(), 1):
                        if needle in value.casefold():
                            yield "matches", {"path": rel, "line": line}
                refs = _js_references(source)
            for line, kind, target in refs:
                if needle in rel.casefold() or needle in target.casefold():
                    yield "references", {"path": rel, "line": line, "kind": kind, "target": target}


def js_search(root, query="", *, limit=100):
    """Inventory local JS files and literal loading references. The search is case-insensitive."""
    root = Path(root)
    if not root.is_dir() or limit < 1:
        raise ValueError("root must be a directory and limit must be positive")
    groups = {"files": [], "references": [], "matches": []}
    counts = dict.fromkeys(groups, 0)
    for group, row in _js_rows(root, query.casefold(), inventory=True):
        counts[group] += 1
        if len(groups[group]) < limit:
            groups[group].append(row)
    return {"counts": counts, "limit": limit, **groups}


def shared_js(roots, query="", *, limit=100):
    """Find identical literal external browser script URLs in distinct project directories."""
    projects = [Path(entry) for entry in roots]
    resolved = [project.resolve() for project in projects]
    if len(projects) < 2 or limit < 1:
        raise ValueError("provide at least two project directories and a positive limit")
    for index, path in enumerate(resolved):
        if not path.is_dir():
            raise ValueError(f"not a directory: {projects[index]}")
        if any(path.is_relative_to(other) or other.is_relative_to(path) for other in resolved[:index]):
            raise ValueError("project directories must be distinct and must not overlap")

    urls = {}
    for project in projects:
        for _, ref in _js_rows(project, query.casefold(), inventory=False):
            url = ref["target"]
            if ref["kind"] == "require" or not re.match(r"^(?:https?:)?//[^/?#\s]+", url, re.I):
                continue
            uses = urls.setdefault(url, {})
            entry = uses.setdefault(str(project), {"count": 0, "locations": []})
            entry["count"] += 1
            if len(entry["locations"]) < limit:
                entry["locations"].append({k: ref[k] for k in ("path", "line", "kind")})

    shared = [{"url": url, "projects": uses} for url, uses in urls.items() if len(uses) > 1]
    shared.sort(key=lambda row: (-len(row["projects"]), row["url"]))
    return {"shared_count": len(shared), "shared": shared[:limit], "limit": limit}


def js_search_cli(argv):
    parser = argparse.ArgumentParser(prog="btk.py js-search", description=js_search.__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("query", nargs="?", default="")
    parser.add_argument("--limit", type=int, default=100, help="maximum returned rows per category")
    parser.add_argument("--shared-with", type=Path, action="append", metavar="PROJECT",
                        help="compare literal external script URLs with another project (repeatable)")
    args = parser.parse_args(argv)
    try:
        if args.shared_with:
            report = shared_js([args.root, *args.shared_with], args.query, limit=args.limit)
        else:
            report = js_search(args.root, args.query, limit=args.limit)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


# ---- 🌐 headless Chromium slices (no Playwright required) -------------------------------

def resolve_chromium(executable: str | Path | None = None) -> dict:
    if executable is not None:
        exe = Path(executable)
        if not exe.is_file():
            raise FileNotFoundError(f"chromium executable not found: {exe}")
        return {"source": "explicit", "path": str(exe.resolve())}
    found = find_browser("chromium", None)
    if found["path"]:
        return found
    for root in browser_roots():
        for pattern, sub in (("chromium_headless_shell-*", "*/chrome-headless-shell"),
                             ("chromium_headless_shell-*", "*/chrome-headless-shell.exe"),
                             ("chromium-*", "*/chrome"), ("chromium-*", "*/chrome.exe")):
            candidates = sorted(root.glob(f"{pattern}/{sub}"), reverse=True)
            for cand in candidates:
                if cand.is_file():
                    return {"source": "cache", "path": str(cand)}
    raise FileNotFoundError("no Chromium / chrome-headless-shell executable found")


def _chromium_target(target: str) -> str:
    if re.match(r"^(?:https?|file|data|about):", target, re.I):
        return target
    path = Path(target)
    if not path.exists():
        raise FileNotFoundError(f"target file not found: {target}")
    return path.resolve().as_uri()


def _chromium_base_flags(*, no_sandbox: bool = False) -> list[str]:
    flags = [
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-sync",
    ]
    if no_sandbox or os.environ.get("BTK_CHROMIUM_NO_SANDBOX") == "1":
        flags.append("--no-sandbox")
    return flags


@contextlib.contextmanager
def _chromium_profile():
    directory = Path(tempfile.mkdtemp(prefix="btk-chromium-"))
    try:
        yield directory
    finally:
        for attempt in range(10):
            try:
                shutil.rmtree(directory)
                break
            except FileNotFoundError:
                break
            except OSError:
                if attempt == 9:
                    raise
                time.sleep(0.05 * (attempt + 1))


def _stop_chromium(proc) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    except OSError:
        proc.terminate()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except OSError:
            proc.kill()
        proc.wait(timeout=2)


def _run_chromium(args: list[str], *, executable: Path | None = None, timeout_s: float = 30.0) -> tuple[dict, subprocess.CompletedProcess]:
    resolved = resolve_chromium(executable)
    with _chromium_profile() as profile_dir:
        cmd = [resolved["path"], f"--user-data-dir={profile_dir}", *args]
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout_s)
    return resolved, proc


def chrome_which(executable: Path | None = None, *, timeout_s: float = 10.0) -> dict:
    """Locate an available Chromium / chrome-headless-shell executable and read its version."""
    resolved = resolve_chromium(executable)
    proc = subprocess.run([resolved["path"], "--version"], capture_output=True, text=True, errors="replace", timeout=timeout_s)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"chromium --version exited with {proc.returncode}")
    return {**resolved, "version": proc.stdout.strip()}


def chrome_dump_dom(
    target: str,
    *,
    out: Path | None = None,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Run Chromium headless ``--dump-dom`` on a URL or local file without Playwright."""
    url = _chromium_target(target)
    flags = [*_chromium_base_flags(no_sandbox=no_sandbox), "--dump-dom"]
    if budget_ms is not None:
        flags.append(f"--virtual-time-budget={int(budget_ms)}")
    flags.append(url)
    resolved, proc = _run_chromium(flags, executable=executable, timeout_s=timeout_s)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"chromium --dump-dom exited with {proc.returncode}")
    html = proc.stdout
    if out is not None:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html, encoding="utf-8")
    return {**resolved, "target": url, "bytes": len(html.encode("utf-8")), "html": html}


def check_pdf(data: bytes) -> None:
    """Reject incomplete PDF evidence using its header and terminal EOF marker."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("PDF data must be bytes")
    raw = bytes(data)
    if len(raw) < 16 or not raw.startswith(b"%PDF"):
        raise ValueError("not a PDF header")
    if b"%%EOF" not in raw:
        raise ValueError("PDF missing %%EOF trailer")
    if not raw.rstrip(b"\0\r\n\t ").endswith(b"%%EOF"):
        raise ValueError("PDF %%EOF is not at the end")


def _chromium_artifact_complete(kind: str, data: bytes) -> bool:
    try:
        if kind == "png":
            png_dimensions(data)
            return True
        if kind == "pdf":
            check_pdf(data)
            return True
    except ValueError:
        return False
    raise ValueError(f"unknown artifact kind: {kind}")


def _wait_chromium_artifact(path: Path, kind: str, *, timeout: float, proc) -> None:
    """Wait for a structurally complete file, stable across two reads while writing."""
    deadline = time.monotonic() + timeout
    previous = None
    while time.monotonic() < deadline:
        try:
            data = path.read_bytes()
        except OSError:
            data = b""
        complete = _chromium_artifact_complete(kind, data)
        if proc.poll() is not None:
            if complete and proc.returncode == 0:
                return
            raise RuntimeError(f"chromium exited {proc.returncode}; artifact incomplete or command failed: {path}")
        if complete and data == previous:
            return
        previous = data if complete else None
        time.sleep(0.05)
    raise TimeoutError(f"chromium did not write a complete {path.name} within {timeout:.0f}s")


def _capture_chromium(target: str, out: Path, *, kind: str, viewport=None, budget_ms=None,
                      timeout_s=30.0, executable=None, no_sandbox=False) -> dict:
    if (type(no_sandbox) is not bool or not math.isfinite(timeout_s) or timeout_s <= 0
            or (budget_ms is not None and budget_ms < 0)):
        raise ValueError("explicit boolean sandbox option, positive finite timeout and nonnegative budget required")
    url = _chromium_target(target)
    resolved = resolve_chromium(executable)
    out = Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    flags = [*_chromium_base_flags(no_sandbox=no_sandbox), "--disable-dev-shm-usage"]
    if kind == "png":
        width, height = viewport
        flags.extend(["--hide-scrollbars", f"--window-size={width},{height}", f"--screenshot={out}"])
    else:
        flags.extend([f"--print-to-pdf={out}", "--no-pdf-header-footer"])
    if budget_ms is not None:
        flags.append(f"--virtual-time-budget={int(budget_ms)}")
    with _chromium_profile() as profile_dir:
        cmd = [resolved["path"], f"--user-data-dir={profile_dir}", *flags, url]
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=os.name == "posix")
        try:
            _wait_chromium_artifact(out, kind, timeout=timeout_s, proc=proc)
        finally:
            _stop_chromium(proc)
    data = out.read_bytes()
    if not _chromium_artifact_complete(kind, data):
        raise RuntimeError(f"chromium artifact became incomplete: {out}")
    result = {"kind": "screenshot" if kind == "png" else "pdf", "url": url, "path": str(out),
              "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
              "executable": resolved, "argv": cmd}
    if kind == "png":
        actual_width, actual_height = png_dimensions(data)
        result.update(width=actual_width, height=actual_height, viewport={"width": width, "height": height})
    return result


def chrome_screenshot(
    target: str,
    *,
    out: Path,
    width: int = 1280,
    height: int = 720,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Capture a complete PNG with dimensions measured from the file."""
    if type(width) is not int or type(height) is not int or min(width, height) < 1:
        raise ValueError("width and height must be positive integers")
    return _capture_chromium(target, out, kind="png", viewport=(width, height), budget_ms=budget_ms,
                             timeout_s=timeout_s, executable=executable, no_sandbox=no_sandbox)


def chrome_pdf(
    target: str,
    *,
    out: Path,
    budget_ms: int | None = None,
    timeout_s: float = 45.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Capture a complete PDF from Chromium's print path."""
    return _capture_chromium(target, out, kind="pdf", budget_ms=budget_ms, timeout_s=timeout_s,
                             executable=executable, no_sandbox=no_sandbox)


class _CdpLiteClient:
    """Minimal RFC 6455 loopback WebSocket client for single-page CDP commands (stdlib only)."""

    def __init__(self, ws_url: str, *, timeout_s: float = 30.0) -> None:
        parsed = urllib.parse.urlparse(ws_url)
        self.ws_url = ws_url
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        self._sock = socket.create_connection((host, port), timeout=timeout_s)
        self._sock.settimeout(timeout_s)
        self._buf = bytearray()
        self._message_chunks: list[bytes] = []
        self._next_id = 0
        self.events: list[dict] = []

        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
            self._sock.sendall(req)
            while b"\r\n\r\n" not in self._buf:
                chunk = self._sock.recv(4096)
                if not chunk:
                    raise RuntimeError("CDP WebSocket handshake closed unexpectedly")
                self._buf.extend(chunk)
            header_end = self._buf.index(b"\r\n\r\n") + 4
            header = bytes(self._buf[:header_end]).decode("latin-1")
            del self._buf[:header_end]
            if "101" not in header.splitlines()[0]:
                raise RuntimeError(f"CDP WebSocket handshake failed: {header.splitlines()[0]}")

        except BaseException:
            self._sock.close()
            raise

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._send_frame(0x8, b"")
        with contextlib.suppress(OSError):
            self._sock.close()

    def _fill(self, n: int) -> None:
        while len(self._buf) < n:
            chunk = self._sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise RuntimeError("CDP WebSocket connection closed")
            self._buf.extend(chunk)

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        length = len(payload)
        mask = os.urandom(4)
        header = bytearray([0x80 | opcode])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + masked)

    def _recv_message(self) -> str:
        while True:
            # A bounded event drain may time out in the middle of a frame.
            # Consume nothing until the entire frame is buffered, and retain
            # completed fragments across calls until FIN arrives.
            self._fill(2)
            b1, b2 = self._buf[:2]
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            length = b2 & 0x7F
            offset = 2
            if length == 126:
                offset += 2
                self._fill(offset)
                (length,) = struct.unpack("!H", self._buf[2:offset])
            elif length == 127:
                offset += 8
                self._fill(offset)
                (length,) = struct.unpack("!Q", self._buf[2:offset])
            mask = None
            if b2 & 0x80:
                self._fill(offset + 4)
                mask = bytes(self._buf[offset:offset + 4])
                offset += 4
            self._fill(offset + length)
            data = bytes(self._buf[offset:offset + length])
            del self._buf[:offset + length]
            if mask is not None:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if opcode == 0x8:
                raise RuntimeError("CDP WebSocket closed by Chromium")
            if opcode == 0x9:
                self._send_frame(0xA, data)
                continue
            if opcode == 0xA:
                continue
            self._message_chunks.append(data)
            if fin:
                message = b"".join(self._message_chunks)
                self._message_chunks.clear()
                return message.decode("utf-8", errors="replace")

    def call(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        msg_id = self._next_id
        self._send_frame(0x1, json.dumps({"id": msg_id, "method": method, "params": params or {}}).encode("utf-8"))
        while True:
            msg = json.loads(self._recv_message())
            if msg.get("id") == msg_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method}: {msg['error']}")
                return msg.get("result", {})
            if "method" in msg:
                self.events.append(msg)

    def drain_events(self, wait_s: float) -> None:
        deadline = time.monotonic() + wait_s
        prev_timeout = self._sock.gettimeout()
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    break
                self._sock.settimeout(remaining)
                try:
                    msg = json.loads(self._recv_message())
                except TimeoutError:
                    break
                if "method" in msg:
                    self.events.append(msg)
        finally:
            self._sock.settimeout(prev_timeout)

    def wait_for_event(self, event_name: str, *, timeout_s: float, predicate=None) -> dict | None:
        def matches(ev):
            return ev.get("method") == event_name and (predicate is None or predicate(ev.get("params", {})))

        for ev in self.events:
            if matches(ev):
                return ev
        deadline = time.monotonic() + timeout_s
        prev_timeout = self._sock.gettimeout()
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    return None
                self._sock.settimeout(remaining)
                try:
                    msg = json.loads(self._recv_message())
                except TimeoutError:
                    return None
                if "method" in msg:
                    self.events.append(msg)
                    if matches(msg):
                        return msg
        finally:
            self._sock.settimeout(prev_timeout)


@contextlib.contextmanager
def _open_cdp_page(*, executable: Path | None = None, no_sandbox: bool = False, timeout_s: float = 30.0,
                   browser: bool = False):
    resolved = resolve_chromium(executable)
    with _chromium_profile() as profile_dir:
        cmd = [
            resolved["path"],
            *_chromium_base_flags(no_sandbox=no_sandbox),
            "--remote-debugging-port=0",
            f"--user-data-dir={profile_dir}",
            "about:blank",
        ]
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as stderr:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=stderr, text=True, errors="replace",
                                    start_new_session=os.name == "posix")
            client = None
            try:
                port_file = Path(profile_dir) / "DevToolsActivePort"
                deadline = time.monotonic() + min(timeout_s, 15.0)
                port = None
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        stderr.seek(0)
                        err = stderr.read()
                        raise RuntimeError(err.strip() or f"chromium exited early ({proc.returncode})")
                    if port_file.is_file():
                        lines = port_file.read_text(encoding="utf-8", errors="replace").splitlines()
                        if lines and lines[0].strip().isdigit():
                            port = int(lines[0].strip())
                            break
                    time.sleep(0.05)
                if port is None:
                    raise RuntimeError("timed out waiting for Chromium DevToolsActivePort")
                ws_url = None
                while time.monotonic() < deadline and ws_url is None:
                    with contextlib.suppress(OSError):
                        endpoint = "version" if browser else "list"
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/{endpoint}", timeout=2.0) as resp:
                            targets = json.loads(resp.read().decode("utf-8"))
                            if browser:
                                ws_url = targets.get("webSocketDebuggerUrl")
                            else:
                                for item in targets:
                                    if item.get("type") == "page" and item.get("webSocketDebuggerUrl"):
                                        ws_url = item["webSocketDebuggerUrl"]
                                        break
                    if ws_url is None:
                        time.sleep(0.05)
                if ws_url is None:
                    raise RuntimeError("no page target found on Chromium DevTools endpoint")
                client = _CdpLiteClient(ws_url, timeout_s=timeout_s)
                yield resolved, client
            finally:
                if client is not None:
                    client.close()
                _stop_chromium(proc)


def _cdp_navigate(client: _CdpLiteClient, url: str, *, budget_ms: int | None = None, timeout_s: float = 30.0) -> dict:
    client.call("Page.enable")
    client.call("Page.setLifecycleEventsEnabled", {"enabled": True})
    # Exclude about:blank events replayed before the requested navigation.
    client.events.clear()
    navigation = client.call("Page.navigate", {"url": url})
    if navigation.get("errorText"):
        raise RuntimeError(f"Chromium navigation failed: {navigation['errorText']}")
    if navigation.get("isDownload"):
        raise RuntimeError("Chromium navigation started a download, not a document")
    frame_id, loader_id = navigation.get("frameId"), navigation.get("loaderId")
    if not frame_id:
        raise RuntimeError("Chromium navigation returned no frame ID")
    # A same-document navigation legitimately has no loaderId. For a new
    # document, only its own main-frame load event establishes readiness.
    if loader_id and client.wait_for_event(
        "Page.lifecycleEvent", timeout_s=min(timeout_s, 15.0),
        predicate=lambda params: (params.get("frameId") == frame_id
                                  and params.get("loaderId") == loader_id
                                  and params.get("name") == "load"),
    ) is None:
        raise RuntimeError("timed out waiting for Chromium document load")
    if budget_ms is not None and budget_ms > 0:
        client.drain_events(budget_ms / 1000.0)
    return navigation


def _cdp_viewport(client, width, height) -> None:
    client.call("Emulation.setDeviceMetricsOverride", {
        "width": int(width), "height": int(height), "deviceScaleFactor": 1, "mobile": False,
    })


def _cdp_png(client, out: Path) -> dict:
    data = base64.b64decode(client.call("Page.captureScreenshot", {"format": "png"})["data"], validate=True)
    width, height = png_dimensions(data)
    out = Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    return {"path": str(out), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "width": width, "height": height}


def _observe_console(resolved, client, url) -> dict:
    messages: list[dict] = []
    errors: list[dict] = []
    for ev in client.events:
        method = ev.get("method")
        params = ev.get("params", {})
        if method == "Runtime.consoleAPICalled":
            args = [a.get("value", a.get("description", "")) for a in params.get("args", [])]
            entry = {"level": params.get("type", "log"), "text": " ".join(str(x) for x in args)}
            messages.append(entry)
            if entry["level"] == "error":
                errors.append(entry)
        elif method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails", {})
            desc = details.get("exception", {}).get("description") or details.get("text", "uncaught exception")
            entry = {"level": "exception", "text": str(desc)}
            messages.append(entry)
            errors.append(entry)
        elif method == "Log.entryAdded":
            log_entry = params.get("entry", {})
            entry = {"level": log_entry.get("level", "info"), "text": log_entry.get("text", ""),
                     "source": log_entry.get("source", "")}
            messages.append(entry)
            if entry["level"] == "error":
                errors.append(entry)
    return {**resolved, "target": url, "messages": messages, "errors": errors, "error_count": len(errors)}


def _observe_net(resolved, client, url) -> dict:
    by_id: dict[str, dict] = {}
    order: list[str] = []
    for ev in client.events:
        method = ev.get("method")
        params = ev.get("params", {})
        req_id = params.get("requestId")
        if not req_id:
            continue
        if method == "Network.requestWillBeSent":
            req = params.get("request", {})
            if req_id not in by_id:
                order.append(req_id)
            by_id[req_id] = {
                "url": req.get("url", ""),
                "method": req.get("method", "GET"),
                "type": params.get("type", ""),
                "status": None,
                "mime_type": "",
                "failed": False,
                "error": "",
            }
        elif method == "Network.responseReceived" and req_id in by_id:
            resp = params.get("response", {})
            by_id[req_id]["status"] = resp.get("status")
            by_id[req_id]["mime_type"] = resp.get("mimeType", "")
        elif method == "Network.loadingFailed" and req_id in by_id:
            by_id[req_id]["failed"] = True
            by_id[req_id]["error"] = params.get("errorText", "failed")
    records = [by_id[rid] for rid in order]
    errors = [r for r in records if r["failed"] or (isinstance(r["status"], int) and r["status"] >= 400)]
    return {**resolved, "target": url, "request_count": len(records), "error_count": len(errors),
            "requests": records, "errors": errors}


def _observe_security(resolved, client, url, navigation) -> dict:
    visible_state = None
    response = {}
    frame_id = navigation.get("frameId")
    loader_id = navigation.get("loaderId")
    for ev in client.events:
        method = ev.get("method")
        params = ev.get("params", {})
        if method == "Security.visibleSecurityStateChanged":
            visible_state = params.get("visibleSecurityState", {}).get("securityState")
        elif method == "Network.responseReceived" and params.get("type") == "Document":
            candidate = params.get("response", {})
            same_frame = params.get("frameId") == frame_id if frame_id else candidate.get("url") == url
            if same_frame and (not loader_id or params.get("loaderId") == loader_id):
                response = candidate
    sd = response.get("securityDetails")
    cert = None
    if isinstance(sd, dict) and sd:
        cert = {"protocol": sd.get("protocol", ""), "cipher": sd.get("cipher", ""),
                "subject": sd.get("subjectName", ""), "issuer": sd.get("issuer", ""),
                "san_list": sd.get("sanList", []), "valid_from": sd.get("validFrom"),
                "valid_to": sd.get("validTo")}
    # Modern Chromium sends visibleSecurityStateChanged; headless shell can
    # instead expose only the document response's securityState. Do not use a
    # subresource's certificate or equate a trustworthy loopback with TLS.
    source = ("Security.visibleSecurityStateChanged" if visible_state and visible_state != "unknown"
              else "Network.responseReceived" if response.get("securityState") else None)
    state = visible_state if source == "Security.visibleSecurityStateChanged" else response.get("securityState", "unknown")
    return {**resolved, "target": url, "security_state": state, "security_state_source": source,
            "document_url": strip_userinfo(response["url"]) if response.get("url") else None, "certificate": cert}


def _cdp_geometry(client, width, height) -> dict:
    layout = client.call("Page.getLayoutMetrics")
    content = layout.get("cssContentSize") or layout.get("contentSize", {})
    viewport = layout.get("cssLayoutViewport") or layout.get("layoutViewport", {})
    content_w = float(content.get("width", 0.0))
    content_h = float(content.get("height", 0.0))
    client_w = float(viewport.get("clientWidth", width))
    return {
        "viewport": {"width": int(width), "height": int(height)},
        "content_size": {"width": content_w, "height": content_h},
        "horizontal_overflow": content_w > min(float(width), client_w),
    }


def _observe_layout(resolved, client, url, width, height) -> dict:
    geometry = _cdp_geometry(client, width, height)
    perf = {m["name"]: m["value"] for m in client.call("Performance.getMetrics").get("metrics", [])}
    return {
        **resolved,
        "target": url,
        **geometry,
        "nodes": int(perf.get("Nodes", 0)),
        "js_heap_used_bytes": int(perf.get("JSHeapUsedSize", 0)),
    }


def _observe_a11y(resolved, client, url, role_filter, limit) -> dict:
    raw_nodes = client.call("Accessibility.getFullAXTree").get("nodes", [])
    items: list[dict] = []
    for node in raw_nodes:
        if node.get("ignored"):
            continue
        node_role = str(node.get("role", {}).get("value", ""))
        name = str(node.get("name", {}).get("value", "")).strip()
        if not node_role or node_role in ("none", "generic", "StaticText", "InlineTextBox"):
            continue
        if role_filter and node_role.casefold() != role_filter:
            continue
        if not name and node_role != "RootWebArea":
            continue
        entry: dict = {"role": node_role, "name": name}
        if "value" in node and "value" in node["value"]:
            entry["value"] = node["value"]["value"]
        items.append(entry)
    return {**resolved, "target": url, "total_nodes": len(raw_nodes), "count": len(items), "nodes": items[:limit]}


def _observe_storage(resolved, client, url) -> dict:
    js = (
        "(() => {"
        "const safe = (fn) => { try { return fn(); } catch (e) { return { error: String(e) }; } };"
        "return {"
        "  url: location.href,"
        "  localStorage: safe(() => Object.keys(window.localStorage)),"
        "  sessionStorage: safe(() => Object.keys(window.sessionStorage))"
        "}; })()"
    )
    storage_val = _cdp_eval(client, js) or {}
    document_url = storage_val.get("url", url)
    raw_cookies = client.call("Network.getCookies", {"urls": [document_url]}).get("cookies", [])
    cookies = [
        {
            "name": c.get("name", ""),
            "domain": c.get("domain", ""),
            "path": c.get("path", ""),
            "http_only": bool(c.get("httpOnly")),
            "secure": bool(c.get("secure")),
            "same_site": c.get("sameSite", ""),
            "value_bytes": len(str(c.get("value", "")).encode("utf-8")),
        }
        for c in raw_cookies
    ]
    return {
        **resolved,
        "target": url,
        "document_url": document_url,
        "cookie_count": len(cookies),
        "cookies": cookies,
        "local_storage_keys": storage_val.get("localStorage", []),
        "session_storage_keys": storage_val.get("sessionStorage", []),
    }


def _cdp_eval(client, expression):
    res = client.call("Runtime.evaluate", {
        "expression": expression,
        "returnByValue": True,
        "awaitPromise": True,
    })
    if "exceptionDetails" in res:
        desc = res["exceptionDetails"].get("exception", {}).get("description") or res["exceptionDetails"].get("text")
        raise RuntimeError(f"JS exception: {desc}")
    return res.get("result", {}).get("value")


def _observe_eval(resolved, client, url, expression) -> dict:
    return {**resolved, "target": url, "expression": expression, "value": _cdp_eval(client, expression)}


def _observe_frames(resolved, client, url) -> dict:
    """Use the existing observe frame-row projection without entering documents."""
    tree = client.call("Page.getFrameTree")["frameTree"]
    frame = tree["frame"]
    items, truncated = frame_rows(tree)
    return {
        **resolved,
        "target": url,
        "document_url": strip_userinfo(frame["url"]),
        "child_frames": max(0, _frame_count(tree) - 1),
        "contents": "not_entered",
        "items": items,
        "truncated": truncated,
    }


# Passive event views precede CDP queries, and arbitrary JavaScript is always last.
_CHROME_DEFAULT_CHECKS = ("console", "net", "security", "layout", "a11y", "storage")
_CHROME_CHECKS = (*_CHROME_DEFAULT_CHECKS, "frames", "eval")
_CHROME_DOMAINS = {
    "console": ("Runtime", "Log"),
    "net": ("Network",),
    "security": ("Security", "Network"),
    "layout": ("Performance",),
    "a11y": ("Accessibility",),
    "storage": ("Network", "Runtime"),
    "frames": (),  # Page is enabled by _cdp_navigate.
    "eval": ("Runtime",),
}


def _chrome_observations(target, checks, *, viewport=None, expression=None, role="", limit=200,
                         budget_ms=None, timeout_s=30.0, executable=None, no_sandbox=False) -> dict:
    """One fresh profile, page and navigation for all selected observations."""
    checks = tuple(checks)
    if not checks or len(set(checks)) != len(checks) or set(checks) - set(_CHROME_CHECKS):
        raise ValueError("checks must be a nonempty selection of distinct Chromium observations")
    if ("eval" in checks) != (expression is not None):
        raise ValueError("eval requires an expression and an expression requires eval")
    if not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("timeout-s must be finite and positive")
    if budget_ms is not None and budget_ms < 0:
        raise ValueError("budget-ms must be nonnegative")
    if "a11y" in checks and limit < 1:
        raise ValueError("limit must be positive")
    if viewport is not None and min(viewport) < 1:
        raise ValueError("width and height must be positive")

    url = _chromium_target(target)
    selected = [name for name in _CHROME_CHECKS if name in checks]
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        if viewport is not None:
            width, height = viewport
            _cdp_viewport(client, width, height)
        for domain in dict.fromkeys(domain for name in selected for domain in _CHROME_DOMAINS[name]):
            client.call(f"{domain}.enable")
        navigation = _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        observers = {
            "console": _observe_console, "net": _observe_net, "security": _observe_security,
            "layout": _observe_layout, "a11y": _observe_a11y, "storage": _observe_storage,
            "frames": _observe_frames, "eval": _observe_eval,
        }
        extra = {"security": (navigation,), "layout": viewport, "a11y": (role.strip().casefold(), limit), "eval": (expression,)}
        result = {name: observers[name](resolved, client, url, *(extra.get(name) or ())) for name in selected}
        return result


def chrome_inspect(
    target: str,
    *,
    checks: tuple[str, ...] | None = None,
    expression: str | None = None,
    width: int = 1280,
    height: int = 720,
    role: str = "",
    limit: int = 200,
    budget_ms: int = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Observe one document at one viewport and budget, evaluating optional JS last.

    Default: console, net, security, layout, a11y and storage, plus optional eval.
    Select frames explicitly for the currently attached page frame tree.
    Use independent calls for different URLs, viewports or observation budgets.
    Heap and timing counters describe the chosen measurement, and may vary by domain.
    """
    if checks is None:
        checks = (*_CHROME_DEFAULT_CHECKS, "eval") if expression is not None else _CHROME_DEFAULT_CHECKS
    return _chrome_observations(target, checks, viewport=(width, height), expression=expression,
                                role=role, limit=limit, budget_ms=budget_ms, timeout_s=timeout_s,
                                executable=executable, no_sandbox=no_sandbox)


def chrome_console(
    target: str,
    *,
    budget_ms: int = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Collect ``console.*`` calls, browser log entries, and uncaught JS exceptions via CDP."""
    return _chrome_observations(target, ("console",), budget_ms=budget_ms, timeout_s=timeout_s,
                                executable=executable, no_sandbox=no_sandbox)["console"]


def chrome_net(
    target: str,
    *,
    budget_ms: int = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect network requests, HTTP statuses, and failed loads via CDP ``Network``."""
    return _chrome_observations(target, ("net",), budget_ms=budget_ms, timeout_s=timeout_s,
                                executable=executable, no_sandbox=no_sandbox)["net"]


def chrome_security(
    target: str,
    *,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect TLS certificate details and browser SecurityState via CDP without Playwright."""
    return _chrome_observations(target, ("security",), budget_ms=budget_ms, timeout_s=timeout_s,
                                executable=executable, no_sandbox=no_sandbox)["security"]


def chrome_layout(
    target: str,
    *,
    width: int = 1280,
    height: int = 720,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect viewport, content size, horizontal overflow, and Performance metrics via CDP."""
    return _chrome_observations(target, ("layout",), budget_ms=budget_ms, timeout_s=timeout_s,
                                executable=executable, no_sandbox=no_sandbox, viewport=(width, height))["layout"]


def chrome_a11y(
    target: str,
    *,
    role: str = "",
    limit: int = 200,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Extract named accessibility tree nodes via CDP ``Accessibility.getFullAXTree``."""
    return _chrome_observations(target, ("a11y",), budget_ms=budget_ms, timeout_s=timeout_s,
                                executable=executable, no_sandbox=no_sandbox, role=role, limit=limit)["a11y"]


def chrome_storage(
    target: str,
    *,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect cookie metadata (values redacted) and localStorage/sessionStorage keys via CDP."""
    return _chrome_observations(target, ("storage",), budget_ms=budget_ms, timeout_s=timeout_s,
                                executable=executable, no_sandbox=no_sandbox)["storage"]


def chrome_eval(
    target: str,
    expression: str,
    *,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Navigate to ``target`` and evaluate one JS expression via CDP ``Runtime.evaluate``."""
    return _chrome_observations(target, ("eval",), budget_ms=budget_ms, timeout_s=timeout_s,
                                executable=executable, no_sandbox=no_sandbox, expression=expression)["eval"]


def chrome_ext(path: Path) -> dict:
    """Validate a Chrome extension (add-on) directory or ``manifest.json`` and check referenced files."""
    target = Path(path)
    manifest_path = target / "manifest.json" if target.is_dir() else target
    if not manifest_path.is_file():
        raise FileNotFoundError(f"extension manifest not found: {manifest_path}")
    root = manifest_path.parent
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("manifest.json root must be a JSON object")

    refs: list[str] = []
    icons = data.get("icons")
    if isinstance(icons, dict):
        refs.extend(str(v) for v in icons.values())
    for key in ("action", "browser_action", "page_action"):
        act = data.get(key)
        if isinstance(act, dict):
            if "default_popup" in act:
                refs.append(str(act["default_popup"]))
            di = act.get("default_icon")
            if isinstance(di, str):
                refs.append(di)
            elif isinstance(di, dict):
                refs.extend(str(v) for v in di.values())
    bg = data.get("background")
    if isinstance(bg, dict):
        if "service_worker" in bg:
            refs.append(str(bg["service_worker"]))
        if "page" in bg:
            refs.append(str(bg["page"]))
        if isinstance(bg.get("scripts"), list):
            refs.extend(str(s) for s in bg["scripts"])
    for cs in data.get("content_scripts") or []:
        if isinstance(cs, dict):
            refs.extend(str(s) for s in cs.get("js") or [])
            refs.extend(str(s) for s in cs.get("css") or [])
    if isinstance(data.get("options_page"), str):
        refs.append(data["options_page"])
    if isinstance(data.get("options_ui"), dict) and isinstance(data["options_ui"].get("page"), str):
        refs.append(data["options_ui"]["page"])

    unique_refs = list(dict.fromkeys(r for r in refs if r))
    missing = [r for r in unique_refs if not (root / r).is_file()]
    return {
        "manifest": str(manifest_path.resolve()),
        "name": data.get("name", ""),
        "version": data.get("version", ""),
        "manifest_version": data.get("manifest_version"),
        "permissions": data.get("permissions", []),
        "host_permissions": data.get("host_permissions", []),
        "referenced_files": unique_refs,
        "missing_files": missing,
        "valid": data.get("manifest_version") in (2, 3) and bool(data.get("name")) and bool(data.get("version")) and not missing,
    }


def _parse_attr_pairs(items: list[str] | None) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in items or ():
        if "=" in item:
            k, v = item.split("=", 1)
        else:
            k, v = item, ""
        k = k.strip()
        if not k:
            raise ValueError(f"invalid attribute specification: {item!r}")
        parsed[k] = v
    return parsed


def chrome_patch(
    target: str,
    selector: str,
    *,
    attrs: list[str] | None = None,
    remove_attrs: list[str] | None = None,
    text: str | None = None,
    html: str | None = None,
    tag: str | None = None,
    shot: Path | None = None,
    width: int = 1280,
    height: int = 720,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Patch matching elements' tag/attributes/HTML in Chromium via CDP and optionally capture PNG/DOM."""
    if width < 1 or height < 1:
        raise ValueError("width and height must be positive")
    if tag is not None and not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", tag):
        raise ValueError(f"invalid HTML tag name: {tag!r}")
    set_attrs = _parse_attr_pairs(attrs)
    del_attrs = [a.strip() for a in (remove_attrs or ()) if a.strip()]
    url = _chromium_target(target)

    payload = json.dumps({
        "selector": selector,
        "setAttrs": set_attrs,
        "delAttrs": del_attrs,
        "text": text,
        "html": html,
        "tag": tag,
    })
    js = (
        f"(() => {{ const p = {payload};"
        "const els = Array.from(document.querySelectorAll(p.selector));"
        "for (let el of els) {"
        "  if (p.tag) {"
        "    const rep = document.createElement(p.tag);"
        "    for (const a of Array.from(el.attributes)) rep.setAttribute(a.name, a.value);"
        "    while (el.firstChild) rep.appendChild(el.firstChild);"
        "    el.replaceWith(rep);"
        "    el = rep;"
        "  }"
        "  for (const [k, v] of Object.entries(p.setAttrs)) el.setAttribute(k, v);"
        "  for (const k of p.delAttrs) el.removeAttribute(k);"
        "  if (p.html !== null) el.innerHTML = p.html;"
        "  if (p.text !== null) el.textContent = p.text;"
        "}"
        "return { matched: els.length, html: document.documentElement.outerHTML };"
        "})()"
    )
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        _cdp_viewport(client, width, height)
        client.call("Runtime.enable")
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        val = _cdp_eval(client, js) or {}
        geometry = _cdp_geometry(client, width, height)
        out_info = _cdp_png(client, shot) if shot is not None else None
        return {
            **resolved,
            "target": url,
            "selector": selector,
            "matched": int(val.get("matched", 0)),
            **geometry,
            "screenshot": out_info,
            "html": val.get("html", ""),
        }


def chrome_preview(
    target: str,
    *,
    out: Path | None = None,
    width: int = 1280,
    height: int = 720,
    budget_ms: int | None = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
    stdin_html: str | None = None,
) -> dict:
    """Preview a URL, local HTML file, or stdin HTML snippet (``-``) with layout, errors, and optional PNG."""
    if width < 1 or height < 1:
        raise ValueError("width and height must be positive")
    with contextlib.ExitStack() as stack:
        if target == "-":
            raw = sys.stdin.read() if stdin_html is None else stdin_html
            doc = raw if "<html" in raw.lower() else f"<!doctype html><html><head><meta charset=\"utf-8\"></head><body>{raw}</body></html>"
            tmp = stack.enter_context(tempfile.TemporaryDirectory(prefix="btk-preview-", ignore_cleanup_errors=True))
            html_file = Path(tmp) / "preview.html"
            html_file.write_text(doc, encoding="utf-8")
            url = html_file.resolve().as_uri()
        else:
            url = _chromium_target(target)
        resolved, client = stack.enter_context(
            _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s)
        )
        return _preview_document(resolved, client, url, out=out, width=width, height=height,
                                 budget_ms=budget_ms, timeout_s=timeout_s)


def _preview_document(resolved, client, url, *, out, width, height, budget_ms, timeout_s,
                      expression=None):
    _cdp_viewport(client, width, height)
    client.call("Runtime.enable")
    client.call("Log.enable")
    _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
    # Font loading is not necessarily complete at the load event.
    _cdp_eval(client, "document.fonts.ready.then(() => true)")
    title = _cdp_eval(client, "document.title")
    geometry = _cdp_geometry(client, width, height)
    shot_info = _cdp_png(client, out) if out is not None else None
    console = _observe_console(resolved, client, url)
    result = {**resolved, "target": url, "title": str(title), **geometry,
              "error_count": console["error_count"], "screenshot": shot_info}
    if expression is not None:
        result["observation"] = _cdp_eval(client, expression)
    return result


@contextlib.contextmanager
def _isolated_preview_page(browser, *, timeout_s):
    """A fresh browser context per input, without launching another Chromium."""
    context_id = browser.call("Target.createBrowserContext")["browserContextId"]
    try:
        target = browser.call("Target.createTarget", {
            "url": "about:blank", "browserContextId": context_id,
        })["targetId"]
        origin = urllib.parse.urlsplit(browser.ws_url)
        endpoint = urllib.parse.urlunsplit((origin.scheme, origin.netloc,
                                            "/devtools/page/" + target, "", ""))
        with contextlib.closing(_CdpLiteClient(endpoint, timeout_s=timeout_s)) as client:
            yield client
    finally:
        browser.call("Target.disposeBrowserContext", {"browserContextId": context_id})


def chrome_preview_batch(targets, *, site_root=None, site_roots=None, output_dir=None, width=1280, height=720,
                         budget_ms=200, timeout_s=30.0, executable=None, no_sandbox=False,
                         expressions=None):
    """Preview final HTML files/URLs in one Chromium, isolated per document.

    With site_root, serve unmodified build outputs over loopback so relative
    paths, modules, and root-relative assets resolve as in publication.
    Optional expressions run last; observation failures are not passed through
    as successful empty results. Screenshots are opt-in.
    """
    if isinstance(targets, (str, bytes)) or not isinstance(targets, (list, tuple)) or not targets:
        raise ValueError("provide a nonempty sequence of HTML files or URLs")
    if type(width) is not int or type(height) is not int or min(width, height) < 1:
        raise ValueError("width and height must be positive integers")
    if expressions is not None and (not isinstance(expressions, (tuple, list))
                                    or len(expressions) != len(targets)
                                    or any(e is not None and not isinstance(e, str) for e in expressions)):
        raise ValueError("expressions must align with targets")
    if site_roots is not None and (site_root is not None or not isinstance(site_roots, (list, tuple))
                                   or len(site_roots) != len(targets)):
        raise ValueError("site_roots must align with targets and replace site_root")
    prepared = []
    for i, target in enumerate(targets):
        if str(target) == "-":
            raise ValueError("batch inputs must be final files or URLs, not stdin")
        directory = site_roots[i] if site_roots is not None else site_root
        root = Path(directory).resolve(strict=True) if directory is not None else None
        if root is None:
            prepared.append((None, _chromium_target(str(target)), None))
        else:
            path = Path(target).resolve(strict=True)
            if not path.is_file():
                raise ValueError("preview target must be a regular file")
            prepared.append((root, urllib.parse.quote(path.relative_to(root).as_posix(), safe="/"), path))
    with contextlib.ExitStack() as stack:
        bases = {root: stack.enter_context(serve_static(root)) for root in dict.fromkeys(
            root for root, _, _ in prepared if root is not None)}
        resolved, browser = stack.enter_context(_open_cdp_page(
            executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s, browser=True))
        rows = []
        for i, (root, target, local_file) in enumerate(prepared):
            url = bases[root] + "/" + target if root is not None else target
            out = Path(output_dir) / f"{i:04d}.png" if output_dir is not None else None
            digest = hashlib.sha256(local_file.read_bytes()).hexdigest() if local_file is not None else None
            with _isolated_preview_page(browser, timeout_s=timeout_s) as client:
                row = _preview_document(
                    resolved, client, url, out=out, width=width, height=height,
                    budget_ms=budget_ms, timeout_s=timeout_s,
                    expression=expressions[i] if expressions is not None else None)
            if local_file is not None:
                if digest != hashlib.sha256(local_file.read_bytes()).hexdigest():
                    raise RuntimeError("preview input changed during observation")
                row.update(html_sha256=digest, html_path=str(local_file))
            rows.append(row)
        return rows


_DEFAULT_STYLE_PROPS = (
    "display", "position", "width", "height", "margin", "padding",
    "color", "backgroundColor", "fontSize", "fontFamily", "visibility", "opacity", "zIndex",
)


def chrome_query(
    target: str,
    selector: str,
    *,
    limit: int = 50,
    width: int = 1280,
    height: int = 720,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Query DOM elements matching ``selector`` via CDP with attributes, text, visibility, and rect."""
    if limit < 1:
        raise ValueError("limit must be positive")
    if min(width, height) < 1:
        raise ValueError("width and height must be positive")
    url = _chromium_target(target)
    js = (
        "(function(sel, lim){"
        " const all = Array.from(document.querySelectorAll(sel));"
        " const elements = all.slice(0, lim).map((el, index) => {"
        "  const r = el.getBoundingClientRect();"
        "  const attrs = {};"
        "  for (const a of Array.from(el.attributes)) { attrs[a.name] = a.value; }"
        "  const visible = !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);"
        "  return {"
        "   index,"
        "   tag: el.tagName.toLowerCase(),"
        "   id: el.id || '',"
        "   classes: Array.from(el.classList || []),"
        "   attrs,"
        "   text: (el.textContent || '').trim().slice(0, 200),"
        "   visible,"
        "   rect: {x: r.x, y: r.y, width: r.width, height: r.height}"
        "  };"
        " });"
        " return {matched: all.length, elements};"
        f"}})({json.dumps(selector)}, {int(limit)})"
    )
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        client.call("Emulation.setDeviceMetricsOverride", {
            "width": int(width), "height": int(height), "deviceScaleFactor": 1, "mobile": False,
        })
        client.call("Runtime.enable")
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        res = client.call("Runtime.evaluate", {"expression": js, "returnByValue": True})
        if "exceptionDetails" in res:
            desc = res["exceptionDetails"].get("exception", {}).get("description") or res["exceptionDetails"].get("text")
            raise RuntimeError(f"query failed: {desc}")
        val = res.get("result", {}).get("value") or {}
        return {
            **resolved,
            "target": url,
            "selector": selector,
            "matched": int(val.get("matched", 0)),
            "elements": val.get("elements", []),
        }


def chrome_style(
    target: str,
    selector: str,
    *,
    props: tuple[str, ...] | list[str] | None = None,
    limit: int = 20,
    width: int = 1280,
    height: int = 720,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect computed styles and bounding rects for elements matching ``selector`` via CDP."""
    if limit < 1:
        raise ValueError("limit must be positive")
    if min(width, height) < 1:
        raise ValueError("width and height must be positive")
    prop_list = [p.strip() for p in (props or _DEFAULT_STYLE_PROPS) if p and p.strip()]
    if not prop_list:
        prop_list = list(_DEFAULT_STYLE_PROPS)
    url = _chromium_target(target)
    js = (
        "(function(sel, propNames, lim){"
        " const all = Array.from(document.querySelectorAll(sel));"
        " const elements = all.slice(0, lim).map((el, index) => {"
        "  const cs = window.getComputedStyle(el);"
        "  const r = el.getBoundingClientRect();"
        "  const computed = {};"
        "  for (const p of propNames) { computed[p] = cs[p] !== undefined ? cs[p] : cs.getPropertyValue(p); }"
        "  return {"
        "   index,"
        "   tag: el.tagName.toLowerCase(),"
        "   id: el.id || '',"
        "   classes: Array.from(el.classList || []),"
        "   inline_style: el.getAttribute('style') || '',"
        "   rect: {x: r.x, y: r.y, width: r.width, height: r.height},"
        "   computed"
        "  };"
        " });"
        " return {matched: all.length, elements};"
        f"}})({json.dumps(selector)}, {json.dumps(prop_list)}, {int(limit)})"
    )
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        client.call("Emulation.setDeviceMetricsOverride", {
            "width": int(width), "height": int(height), "deviceScaleFactor": 1, "mobile": False,
        })
        client.call("Runtime.enable")
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        res = client.call("Runtime.evaluate", {"expression": js, "returnByValue": True})
        if "exceptionDetails" in res:
            desc = res["exceptionDetails"].get("exception", {}).get("description") or res["exceptionDetails"].get("text")
            raise RuntimeError(f"style failed: {desc}")
        val = res.get("result", {}).get("value") or {}
        return {
            **resolved,
            "target": url,
            "selector": selector,
            "properties": prop_list,
            "matched": int(val.get("matched", 0)),
            "elements": val.get("elements", []),
        }


def chrome_perf(
    target: str,
    *,
    budget_ms: int | None = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect CDP ``Performance.getMetrics`` and navigation/resource timing without Playwright."""
    url = _chromium_target(target)
    js = (
        "(function(){"
        " const nav = (performance.getEntriesByType('navigation') || [])[0];"
        " const resources = performance.getEntriesByType('resource') || [];"
        " return {"
        "  navigation: nav ? {"
        "   dom_interactive_ms: Math.round(nav.domInteractive * 100) / 100,"
        "   dom_content_loaded_ms: Math.round(nav.domContentLoadedEventEnd * 100) / 100,"
        "   load_event_ms: Math.round(nav.loadEventEnd * 100) / 100,"
        "   transfer_size: nav.transferSize || 0"
        "  } : null,"
        "  resource_count: resources.length"
        " };"
        "})()"
    )
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        client.call("Performance.enable")
        client.call("Runtime.enable")
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        metrics_raw = client.call("Performance.getMetrics").get("metrics", [])
        metrics = {m["name"]: m["value"] for m in metrics_raw if "name" in m and "value" in m}
        res = client.call("Runtime.evaluate", {"expression": js, "returnByValue": True})
        timing = res.get("result", {}).get("value") or {}
        return {
            **resolved,
            "target": url,
            "metrics": metrics,
            "navigation": timing.get("navigation"),
            "resource_count": int(timing.get("resource_count", 0)),
        }


def chrome_links(
    target: str,
    *,
    kind: str = "all",
    limit: int = 200,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Extract links and asset URLs (a, link, script, img) via CDP without Playwright."""
    if kind not in ("all", "a", "link", "script", "img"):
        raise ValueError("kind must be one of: all, a, link, script, img")
    if limit < 1:
        raise ValueError("limit must be positive")
    url = _chromium_target(target)
    js = (
        "(function(kind, lim){"
        " const origin = window.location.origin;"
        " const specs = ["
        "  ['a', 'a[href]', el => el.href || el.getAttribute('href') || '', el => (el.textContent || '').trim().slice(0, 120)],"
        "  ['link', 'link[href]', el => el.href || el.getAttribute('href') || '', el => el.rel || ''],"
        "  ['script', 'script[src]', el => el.src || el.getAttribute('src') || '', el => el.type || ''],"
        "  ['img', 'img[src]', el => el.src || el.getAttribute('src') || '', el => (el.alt || '').trim().slice(0, 120)]"
        " ];"
        " const items = [];"
        " for (const [k, sel, getUrl, getLabel] of specs) {"
        "  if (kind !== 'all' && kind !== k) continue;"
        "  for (const el of Array.from(document.querySelectorAll(sel))) {"
        "   const resolved = getUrl(el);"
        "   let external = false;"
        "   try { external = origin !== 'null' && resolved.startsWith('http') && new URL(resolved).origin !== origin; } catch (e) {}"
        "   items.push({kind: k, url: resolved, label: getLabel(el), external});"
        "  }"
        " }"
        " return {total: items.length, items: items.slice(0, lim)};"
        f"}})({json.dumps(kind)}, {int(limit)})"
    )
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        client.call("Runtime.enable")
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        res = client.call("Runtime.evaluate", {"expression": js, "returnByValue": True})
        if "exceptionDetails" in res:
            desc = res["exceptionDetails"].get("exception", {}).get("description") or res["exceptionDetails"].get("text")
            raise RuntimeError(f"links failed: {desc}")
        val = res.get("result", {}).get("value") or {}
        items = val.get("items", [])
        return {
            **resolved,
            "target": url,
            "kind": kind,
            "total": int(val.get("total", len(items))),
            "external_count": sum(1 for item in items if item.get("external")),
            "items": items,
        }


def chrome_forms(
    target: str,
    *,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect forms and input controls (labels, placeholders, required, disabled) via CDP."""
    url = _chromium_target(target)
    js = (
        "(function(){"
        " const labelFor = {};"
        " for (const lb of Array.from(document.querySelectorAll('label[for]'))) {"
        "  labelFor[lb.getAttribute('for')] = (lb.textContent || '').trim();"
        " }"
        " const fieldInfo = el => {"
        "  const tag = el.tagName.toLowerCase();"
        "  const id = el.id || '';"
        "  const wrapLabel = el.closest('label');"
        "  const label = (el.getAttribute('aria-label') || (id && labelFor[id]) || (wrapLabel ? wrapLabel.textContent : '') || '').trim();"
        "  const type = tag === 'input' ? (el.getAttribute('type') || 'text') : tag;"
        "  const placeholder = el.getAttribute('placeholder') || '';"
        "  return {"
        "   tag, type, id, name: el.getAttribute('name') || '',"
        "   placeholder, label, required: !!el.required, disabled: !!el.disabled,"
        "   missing_label: !label && !['hidden', 'submit', 'button', 'reset'].includes(type),"
        "   missing_placeholder: ['text', 'search', 'email', 'url', 'tel', 'password', 'number', 'textarea'].includes(type) && !placeholder"
        "  };"
        " };"
        " const forms = Array.from(document.querySelectorAll('form')).map((f, index) => ({"
        "  index, id: f.id || '', action: f.getAttribute('action') || '', method: (f.getAttribute('method') || 'get').toLowerCase(),"
        "  fields: Array.from(f.querySelectorAll('input, select, textarea, button')).map(fieldInfo)"
        " }));"
        " const allFields = Array.from(document.querySelectorAll('input, select, textarea, button')).map(fieldInfo);"
        " return {"
        "  form_count: forms.length, forms,"
        "  field_count: allFields.length, fields: allFields,"
        "  missing_label_count: allFields.filter(x => x.missing_label).length,"
        "  missing_placeholder_count: allFields.filter(x => x.missing_placeholder).length"
        " };"
        "})()"
    )
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        client.call("Runtime.enable")
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        res = client.call("Runtime.evaluate", {"expression": js, "returnByValue": True})
        if "exceptionDetails" in res:
            desc = res["exceptionDetails"].get("exception", {}).get("description") or res["exceptionDetails"].get("text")
            raise RuntimeError(f"forms failed: {desc}")
        val = res.get("result", {}).get("value") or {}
        return {**resolved, "target": url, **val}


def chrome_meta(
    target: str,
    *,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect document metadata (title, lang, meta tags, canonical, icon, heading outline) via CDP."""
    url = _chromium_target(target)
    js = (
        "(function(){"
        " const metas = {};"
        " for (const m of Array.from(document.querySelectorAll('meta'))) {"
        "  const k = m.getAttribute('name') || m.getAttribute('property') || m.getAttribute('http-equiv');"
        "  if (k) metas[k] = m.getAttribute('content') || '';"
        " }"
        " const canonical = (document.querySelector('link[rel=\"canonical\"]') || {}).href || '';"
        " const icon = (document.querySelector('link[rel~=\"icon\"]') || {}).href || '';"
        " const headings = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6')).slice(0, 100).map(h => ({"
        "  level: Number(h.tagName.slice(1)), text: (h.textContent || '').trim().slice(0, 160)"
        " }));"
        " return {"
        "  title: document.title || '',"
        "  lang: document.documentElement ? (document.documentElement.getAttribute('lang') || '') : '',"
        "  charset: document.characterSet || '',"
        "  canonical, icon, metas, headings"
        " };"
        "})()"
    )
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        client.call("Runtime.enable")
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        res = client.call("Runtime.evaluate", {"expression": js, "returnByValue": True})
        if "exceptionDetails" in res:
            desc = res["exceptionDetails"].get("exception", {}).get("description") or res["exceptionDetails"].get("text")
            raise RuntimeError(f"meta failed: {desc}")
        val = res.get("result", {}).get("value") or {}
        return {**resolved, "target": url, **val}


def chrome_media(
    target: str,
    *,
    limit: int = 100,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect images, SVGs, video/audio, and canvas elements (natural size, broken, missing alt) via CDP."""
    if limit < 1:
        raise ValueError("limit must be positive")
    url = _chromium_target(target)
    js = (
        "(function(lim){"
        " const imgs = Array.from(document.querySelectorAll('img')).map(im => {"
        "  const r = im.getBoundingClientRect();"
        "  const alt = im.getAttribute('alt');"
        "  return {"
        "   src: im.currentSrc || im.getAttribute('src') || '',"
        "   alt: alt || '', missing_alt: alt === null,"
        "   complete: !!im.complete,"
        "   natural_width: im.naturalWidth || 0, natural_height: im.naturalHeight || 0,"
        "   rendered_width: Math.round(r.width), rendered_height: Math.round(r.height),"
        "   broken: !!im.complete && im.naturalWidth === 0"
        "  };"
        " });"
        " const canvases = Array.from(document.querySelectorAll('canvas')).map(c => ({id: c.id || '', width: c.width, height: c.height}));"
        " return {"
        "  image_count: imgs.length,"
        "  broken_count: imgs.filter(x => x.broken).length,"
        "  missing_alt_count: imgs.filter(x => x.missing_alt).length,"
        "  svg_count: document.querySelectorAll('svg').length,"
        "  video_count: document.querySelectorAll('video').length,"
        "  audio_count: document.querySelectorAll('audio').length,"
        "  canvas_count: canvases.length,"
        "  images: imgs.slice(0, lim),"
        "  canvases: canvases.slice(0, lim)"
        " };"
        f"}})({int(limit)})"
    )
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        client.call("Runtime.enable")
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        res = client.call("Runtime.evaluate", {"expression": js, "returnByValue": True})
        if "exceptionDetails" in res:
            desc = res["exceptionDetails"].get("exception", {}).get("description") or res["exceptionDetails"].get("text")
            raise RuntimeError(f"media failed: {desc}")
        val = res.get("result", {}).get("value") or {}
        return {**resolved, "target": url, **val}


def chrome_fonts(
    target: str,
    *,
    budget_ms: int | None = None,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect ``document.fonts`` status and computed font-family usage via CDP."""
    url = _chromium_target(target)
    js = (
        "(async function(){"
        " if (document.fonts && document.fonts.ready) { try { await document.fonts.ready; } catch (e) {} }"
        " const faces = Array.from(document.fonts || []).map(f => ({"
        "  family: f.family, status: f.status, weight: f.weight, style: f.style"
        " }));"
        " const used = [];"
        " const seen = new Set();"
        " for (const el of Array.from(document.querySelectorAll('body,h1,h2,h3,p,a,button,input')).slice(0, 200)) {"
        "  const ff = window.getComputedStyle(el).fontFamily;"
        "  if (ff && !seen.has(ff)) { seen.add(ff); used.push(ff); }"
        " }"
        " return {"
        "  face_count: faces.length,"
        "  loaded_count: faces.filter(f => f.status === 'loaded').length,"
        "  faces, used_families: used"
        " };"
        "})()"
    )
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        client.call("Runtime.enable")
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        res = client.call("Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": True})
        if "exceptionDetails" in res:
            desc = res["exceptionDetails"].get("exception", {}).get("description") or res["exceptionDetails"].get("text")
            raise RuntimeError(f"fonts failed: {desc}")
        val = res.get("result", {}).get("value") or {}
        return {**resolved, "target": url, **val}


_PROBE_KINDS = ("card-heights", "glyphs", "fetch-failure", "hash-cycle")


def chrome_probe(
    target: str,
    kind: str,
    *,
    selector: str = ".ui-shelf-row > li",
    glyphs: tuple[str, ...] = ("✕", "☰"),
    fail_url: str = "",
    text: str = "Loading...",
    hashes: tuple[str, ...] = (),
    budget_ms: int | None = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """🧪 Runtime regression probes from the parent audit (#737 §2); measurements only, no verdict.

    - ``card-heights``: elements matching ``selector`` grouped by parent; per group the rendered heights of each
      match's first element child (the card), and ``spread`` = max - min.
    - ``glyphs``: each glyph drawn on a canvas in the body's computed font next to U+10FFFD (no font maps it, so it
      is the .notdef box); ``same_as_notdef`` / ``blank`` report tofu and missing ink.
    - ``fetch-failure``: ``window.fetch`` rejects for URLs containing ``fail_url`` (all when empty) from document
      start; after ``budget_ms``, every element of ``selector`` whose text still contains ``text`` is listed.
    - ``hash-cycle``: counts of script/style/canvas/img elements and duplicate ids after load and after each
      ``location.hash`` in ``hashes`` (each followed by ``budget_ms``), with the change from the first count.
    """
    if kind not in _PROBE_KINDS:
        raise ValueError(f"kind must be one of {', '.join(_PROBE_KINDS)}")
    if kind == "hash-cycle" and not hashes:
        raise ValueError("hash-cycle needs at least one hash")
    url = _chromium_target(target)
    wait = max(0, int(budget_ms or 0))
    args = json.dumps({"selector": selector, "glyphs": list(glyphs), "text": text,
                       "hashes": list(hashes), "wait": wait}, ensure_ascii=True)
    js = {
        "card-heights": (
            "(function(a){ const groups = new Map();"
            " for (const el of document.querySelectorAll(a.selector)) {"
            "  const card = el.firstElementChild || el; const h = card.getBoundingClientRect().height;"
            "  const key = el.parentElement; if (!groups.has(key)) groups.set(key, []); groups.get(key).push(h); }"
            " const rows = Array.from(groups.values()).map((hs, i) => ({group: i, count: hs.length,"
            "  heights: hs.map(h => Math.round(h * 100) / 100),"
            "  spread: Math.round((Math.max(...hs) - Math.min(...hs)) * 100) / 100}));"
            " return {matched: rows.reduce((n, r) => n + r.count, 0), groups: rows,"
            "  max_spread: rows.length ? Math.max(...rows.map(r => r.spread)) : null}; })"),
        "glyphs": (
            "(async function(a){ if (document.fonts && document.fonts.ready) { try { await document.fonts.ready } catch (e) {} }"
            " const font = getComputedStyle(document.body || document.documentElement).font || '16px sans-serif';"
            " const c = document.createElement('canvas'); c.width = 64; c.height = 64; const g = c.getContext('2d');"
            " const draw = s => { g.clearRect(0, 0, 64, 64); g.font = font.replace(/\\b\\d+(\\.\\d+)?px\\b/, '32px');"
            "  g.textBaseline = 'middle'; g.fillText(s, 8, 32); return Array.from(g.getImageData(0, 0, 64, 64).data); };"
            " const notdef = draw(String.fromCodePoint(0x10FFFD));"
            " return {font, glyphs: a.glyphs.map(s => { const px = draw(s); return {glyph: s,"
            "  same_as_notdef: px.every((v, i) => v === notdef[i]), blank: px.every((v, i) => i % 4 !== 3 || v === 0),"
            "  width: Math.round(g.measureText(s).width * 100) / 100}; })}; })"),
        "fetch-failure": (
            "(function(a){ const found = Array.from(document.querySelectorAll(a.selector))"
            "  .filter(el => (el.textContent || '').includes(a.text))"
            "  .map(el => ({tag: el.tagName.toLowerCase(), id: el.id || '', text: (el.textContent || '').trim().slice(0, 200)}));"
            " return {injected: window.__btkFetchFailures || [], residual_count: found.length, residual: found}; })"),
        "hash-cycle": (
            "(async function(a){ const count = () => { const ids = Array.from(document.querySelectorAll('[id]'), e => e.id);"
            "  const seen = new Set(); let dup = 0; for (const id of ids) { if (seen.has(id)) dup++; else seen.add(id); }"
            "  return {script: document.scripts.length, style: document.querySelectorAll('style').length,"
            "   canvas: document.querySelectorAll('canvas').length, img: document.images.length,"
            "   elements: document.getElementsByTagName('*').length, duplicate_ids: dup}; };"
            " const steps = [{hash: location.hash, counts: count()}];"
            " for (const h of a.hashes) { location.hash = h; await new Promise(r => setTimeout(r, a.wait));"
            "  steps.push({hash: location.hash, counts: count()}); }"
            " const first = steps[0].counts;"
            " for (const s of steps) s.delta = Object.fromEntries(Object.keys(first).map(k => [k, s.counts[k] - first[k]]));"
            " return {steps, final_delta: steps[steps.length - 1].delta}; })"),
    }[kind]
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        client.call("Runtime.enable")
        if kind == "fetch-failure":
            client.call("Page.enable")
            client.call("Page.addScriptToEvaluateOnNewDocument", {"source": (
                "(() => { const needle = " + json.dumps(fail_url) + "; const real = window.fetch;"
                " window.__btkFetchFailures = [];"
                " window.fetch = function(input, init) { const u = String((input && input.url) || input);"
                "  if (!needle || u.includes(needle)) { window.__btkFetchFailures.push(u);"
                "   return Promise.reject(new TypeError('btk: injected fetch failure')); }"
                "  return real.apply(this, arguments); }; })()")})
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        res = client.call("Runtime.evaluate", {"expression": f"{js}({args})", "returnByValue": True,
                                               "awaitPromise": True})
        if "exceptionDetails" in res:
            desc = res["exceptionDetails"].get("exception", {}).get("description") or res["exceptionDetails"].get("text")
            raise RuntimeError(f"{kind} failed: {desc}")
        val = res.get("result", {}).get("value") or {}
        return {**resolved, "target": url, "kind": kind, **val}


def chrome_headers(
    target: str,
    *,
    budget_ms: int | None = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Inspect main document HTTP status, protocol, and response headers via CDP."""
    url = _chromium_target(target)
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        client.call("Network.enable")
        nav = _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
        doc_ev = None
        for ev in client.events:
            if ev.get("method") != "Network.responseReceived":
                continue
            p = ev.get("params", {})
            if p.get("type") == "Document" and p.get("frameId") == nav.get("frameId"):
                doc_ev = p
        if doc_ev is None:
            for ev in client.events:
                if ev.get("method") == "Network.responseReceived" and ev.get("params", {}).get("type") == "Document":
                    doc_ev = ev.get("params", {})
                    break
        resp = (doc_ev or {}).get("response") or {}
        headers = {str(k).lower(): str(v) for k, v in (resp.get("headers") or {}).items()}
        return {
            **resolved,
            "target": url,
            "document_url": resp.get("url", url),
            "status": resp.get("status"),
            "status_text": resp.get("statusText", ""),
            "mime_type": resp.get("mimeType", ""),
            "protocol": resp.get("protocol", ""),
            "headers": headers,
        }


def _v8_script_coverage(functions: list[dict]) -> tuple[int, int]:
    """Compute (total_bytes, used_bytes) from nested laminar V8 ScriptCoverage ranges."""
    raw = [
        (int(r["startOffset"]), int(r["endOffset"]), int(r.get("count", 0)))
        for fn in (functions or ())
        for r in (fn.get("ranges") or ())
        if int(r["endOffset"]) > int(r["startOffset"]) >= 0
    ]
    if not raw:
        return (0, 0)
    total = max(end for _, end, _ in raw)
    raw.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    pts = sorted({0, total} | {s for s, _, _ in raw} | {e for _, e, _ in raw})
    used = 0
    stack: list[tuple[int, int]] = []
    idx = 0
    n = len(raw)
    for a, b in zip(pts, pts[1:]):
        while stack and stack[-1][0] <= a:
            stack.pop()
        while idx < n and raw[idx][0] == a:
            stack.append((raw[idx][1], raw[idx][2]))
            idx += 1
        if stack and stack[-1][1] > 0:
            used += b - a
    return (total, used)


def _merge_used_spans(spans: list[tuple[int, int]], total: int) -> int:
    """Clip and merge half-open [start, end) spans within [0, total] to return used byte length."""
    if total <= 0:
        return 0
    clipped = sorted(
        (max(0, min(total, int(s))), max(0, min(total, int(e))))
        for s, e in spans
        if min(total, int(e)) > max(0, int(s))
    )
    if not clipped:
        return 0
    used = 0
    cur_s, cur_e = clipped[0]
    for s, e in clipped[1:]:
        if s <= cur_e:
            if e > cur_e:
                cur_e = e
        else:
            used += cur_e - cur_s
            cur_s, cur_e = s, e
    used += cur_e - cur_s
    return used


def chrome_coverage(
    target: str,
    *,
    kind: str = "all",
    min_js: float | None = None,
    min_css: float | None = None,
    budget_ms: int | None = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Measure live JS and CSS code coverage via CDP ``Profiler`` and ``CSS`` without Playwright."""
    if kind not in ("all", "js", "css"):
        raise ValueError("kind must be one of: all, js, css")
    if type(timeout_s) is bool or not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("timeout-s must be finite and positive")
    if budget_ms is not None and budget_ms < 0:
        raise ValueError("budget-ms must be nonnegative")
    want_js = kind in ("all", "js")
    want_css = kind in ("all", "css")
    for label, threshold, enabled in (
        ("min_js", min_js, want_js),
        ("min_css", min_css, want_css),
    ):
        if threshold is not None:
            if not enabled:
                raise ValueError(f"{label} requires {label[4:]} coverage")
            if type(threshold) is bool or not math.isfinite(threshold) or not (0.0 <= threshold <= 100.0):
                raise ValueError(f"{label} must be between 0 and 100")

    url = _chromium_target(target)
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        if want_css:
            client.call("DOM.enable")
            client.call("CSS.enable")
            client.call("CSS.startRuleUsageTracking")
        if want_js:
            client.call("Profiler.enable")
            client.call("Profiler.startPreciseCoverage", {"callCount": False, "detailed": True})
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)

        js_summary: dict | None = None
        if want_js:
            raw_scripts = client.call("Profiler.takePreciseCoverage").get("result", [])
            client.call("Profiler.stopPreciseCoverage")
            scripts = []
            for script in raw_scripts:
                s_url = str(script.get("url") or "")
                if not s_url or s_url.startswith(("extensions::", "chrome-error://")):
                    continue
                total, used = _v8_script_coverage(script.get("functions") or [])
                scripts.append({
                    "url": strip_userinfo(s_url),
                    "total_bytes": total,
                    "used_bytes": used,
                    "unused_bytes": max(0, total - used),
                    "used_pct": round(used * 100.0 / total, 2) if total > 0 else None,
                })
            js_total = sum(item["total_bytes"] for item in scripts)
            js_used = sum(item["used_bytes"] for item in scripts)
            js_summary = {
                "script_count": len(scripts),
                "total_bytes": js_total,
                "used_bytes": js_used,
                "unused_bytes": max(0, js_total - js_used),
                "used_pct": round(js_used * 100.0 / js_total, 2) if js_total > 0 else None,
                "scripts": scripts,
            }

        css_summary: dict | None = None
        if want_css:
            rule_usage = client.call("CSS.stopRuleUsageTracking").get("ruleUsage", [])
            headers_by_id: dict[str, dict] = {}
            ua_ids: set[str] = set()
            for ev in client.events:
                if ev.get("method") != "CSS.styleSheetAdded":
                    continue
                hdr = ev.get("params", {}).get("header") or {}
                sid = hdr.get("styleSheetId")
                if not sid:
                    continue
                if hdr.get("origin") == "user-agent":
                    ua_ids.add(sid)
                else:
                    headers_by_id[sid] = hdr
            max_end_by_id: dict[str, int] = {}
            used_spans_by_id: dict[str, list[tuple[int, int]]] = {}
            for ru in rule_usage:
                sid = ru.get("styleSheetId")
                if not sid or sid in ua_ids:
                    continue
                start = int(ru.get("startOffset", 0))
                end = int(ru.get("endOffset", 0))
                if end > max_end_by_id.get(sid, 0):
                    max_end_by_id[sid] = end
                if ru.get("used"):
                    used_spans_by_id.setdefault(sid, []).append((start, end))
            sheets = []
            for sid in dict.fromkeys([*headers_by_id.keys(), *max_end_by_id.keys()]):
                hdr = headers_by_id.get(sid, {})
                total = max(int(hdr.get("length", 0)), max_end_by_id.get(sid, 0))
                used = _merge_used_spans(used_spans_by_id.get(sid, []), total)
                s_url = str(hdr.get("sourceURL") or url)
                sheets.append({
                    "url": strip_userinfo(s_url),
                    "is_inline": bool(hdr.get("isInline", False)),
                    "total_bytes": total,
                    "used_bytes": used,
                    "unused_bytes": max(0, total - used),
                    "used_pct": round(used * 100.0 / total, 2) if total > 0 else None,
                })
            css_total = sum(item["total_bytes"] for item in sheets)
            css_used = sum(item["used_bytes"] for item in sheets)
            css_summary = {
                "stylesheet_count": len(sheets),
                "total_bytes": css_total,
                "used_bytes": css_used,
                "unused_bytes": max(0, css_total - css_used),
                "used_pct": round(css_used * 100.0 / css_total, 2) if css_total > 0 else None,
                "stylesheets": sheets,
            }

        failed: list[str] = []
        if min_js is not None and (js_summary is None or js_summary["used_pct"] is None or js_summary["used_pct"] < min_js):
            failed.append("min_js")
        if min_css is not None and (css_summary is None or css_summary["used_pct"] is None or css_summary["used_pct"] < min_css):
            failed.append("min_css")
        return {
            **resolved,
            "target": url,
            "kind": kind,
            "ok": not failed,
            "failed": failed,
            "js": js_summary,
            "css": css_summary,
        }


_CHROME_DEVICE_PRESETS: dict[str, dict] = {
    "desktop": {
        "width": 1280, "height": 720, "scale": 1.0, "mobile": False,
        "user_agent": "",
    },
    "pixel": {
        "width": 412, "height": 915, "scale": 2.625, "mobile": True,
        "user_agent": "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
    },
    "iphone": {
        "width": 390, "height": 844, "scale": 3.0, "mobile": True,
        "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
    },
    "ipad": {
        "width": 768, "height": 1024, "scale": 2.0, "mobile": True,
        "user_agent": "Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
    },
}


def _resolve_emulate_profile(
    device: str = "",
    width: int | None = None,
    height: int | None = None,
    scale: float | None = None,
    mobile: bool | None = None,
    user_agent: str | None = None,
) -> tuple[str | None, int, int, float, bool, str]:
    dev_name = device.strip().lower()
    if dev_name and dev_name not in _CHROME_DEVICE_PRESETS:
        raise ValueError(f"unknown device preset {device!r}; expected one of {tuple(_CHROME_DEVICE_PRESETS)}")
    preset = _CHROME_DEVICE_PRESETS.get(dev_name, _CHROME_DEVICE_PRESETS["desktop"])
    eff_w = preset["width"] if width is None else width
    eff_h = preset["height"] if height is None else height
    eff_scale = preset["scale"] if scale is None else scale
    eff_mobile = preset["mobile"] if mobile is None else bool(mobile)
    eff_ua = preset["user_agent"] if user_agent is None else user_agent
    if min(eff_w, eff_h) < 1:
        raise ValueError("width and height must be positive")
    if type(eff_scale) is bool or not math.isfinite(eff_scale) or eff_scale <= 0:
        raise ValueError("scale must be finite and positive")
    return (dev_name or None, int(eff_w), int(eff_h), float(eff_scale), bool(eff_mobile), str(eff_ua))


def _emulate_document(
    resolved,
    client,
    url: str,
    *,
    device_name: str | None,
    width: int,
    height: int,
    scale: float,
    mobile: bool,
    user_agent: str,
    color_scheme: str,
    reduced_motion: str,
    contrast: str,
    media: str,
    features: list[dict[str, str]],
    expression: str | None,
    out: Path | None,
    budget_ms: int | None,
    timeout_s: float,
) -> dict:
    js = (
        "(() => {"
        " const mm = q => !!(window.matchMedia && window.matchMedia(q).matches);"
        " const rs = document.documentElement ? getComputedStyle(document.documentElement) : null;"
        " const bs = document.body ? getComputedStyle(document.body) : null;"
        " return {"
        "  matched: {"
        "   dark: mm('(prefers-color-scheme: dark)'),"
        "   light: mm('(prefers-color-scheme: light)'),"
        "   reduced_motion: mm('(prefers-reduced-motion: reduce)'),"
        "   more_contrast: mm('(prefers-contrast: more)'),"
        "   print: mm('print')"
        "  },"
        "  root_style: {"
        "   color_scheme: rs ? rs.colorScheme : '',"
        "   color: (bs || rs) ? (bs || rs).color : '',"
        "   background_color: (bs || rs) ? (bs || rs).backgroundColor : ''"
        "  }"
        " };"
        "})()"
    )
    client.call("Emulation.setDeviceMetricsOverride", {
        "width": int(width),
        "height": int(height),
        "deviceScaleFactor": float(scale),
        "mobile": bool(mobile),
    })
    if mobile:
        client.call("Emulation.setTouchEmulationEnabled", {"enabled": True})
    if user_agent:
        client.call("Emulation.setUserAgentOverride", {"userAgent": user_agent})
    if media or features:
        client.call("Emulation.setEmulatedMedia", {"media": media, "features": features})
    client.call("Runtime.enable")
    client.call("Log.enable")
    _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)
    obs = _cdp_eval(client, js) or {}
    geometry = _cdp_geometry(client, width, height)
    value = _cdp_eval(client, expression) if expression is not None else None
    shot_info = _cdp_png(client, out) if out is not None else None
    console = _observe_console(resolved, client, url)
    return {
        **resolved,
        "target": url,
        "emulation": {
            "device": device_name,
            "media": media or "screen",
            "color_scheme": color_scheme or None,
            "reduced_motion": reduced_motion or None,
            "contrast": contrast or None,
            "scale": float(scale),
            "mobile": bool(mobile),
        },
        **geometry,
        "matched": obs.get("matched", {}),
        "root_style": obs.get("root_style", {}),
        "error_count": console["error_count"],
        "errors": console["errors"],
        "screenshot": shot_info,
        **({"value": value} if expression is not None else {}),
    }


def chrome_emulate(
    target: str,
    *,
    device: str = "",
    color_scheme: str = "",
    reduced_motion: str = "",
    contrast: str = "",
    media: str = "",
    width: int | None = None,
    height: int | None = None,
    scale: float | None = None,
    mobile: bool | None = None,
    user_agent: str | None = None,
    expression: str | None = None,
    out: Path | None = None,
    budget_ms: int | None = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Test CSS media features, preset devices, color-scheme, motion, print, and mobile metrics via CDP."""
    if color_scheme not in ("", "light", "dark"):
        raise ValueError("color-scheme must be light or dark")
    if reduced_motion not in ("", "no-preference", "reduce"):
        raise ValueError("reduced-motion must be no-preference or reduce")
    if contrast not in ("", "no-preference", "more", "less"):
        raise ValueError("contrast must be no-preference, more, or less")
    if media not in ("", "screen", "print"):
        raise ValueError("media must be screen or print")
    if type(timeout_s) is bool or not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("timeout-s must be finite and positive")
    if budget_ms is not None and budget_ms < 0:
        raise ValueError("budget-ms must be nonnegative")

    dev_name, eff_w, eff_h, eff_scale, eff_mobile, eff_ua = _resolve_emulate_profile(
        device, width, height, scale, mobile, user_agent
    )
    url = _chromium_target(target)
    features: list[dict[str, str]] = []
    if color_scheme:
        features.append({"name": "prefers-color-scheme", "value": color_scheme})
    if reduced_motion:
        features.append({"name": "prefers-reduced-motion", "value": reduced_motion})
    if contrast:
        features.append({"name": "prefers-contrast", "value": contrast})

    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        return _emulate_document(
            resolved, client, url,
            device_name=dev_name, width=eff_w, height=eff_h, scale=eff_scale,
            mobile=eff_mobile, user_agent=eff_ua,
            color_scheme=color_scheme, reduced_motion=reduced_motion, contrast=contrast,
            media=media, features=features, expression=expression, out=out,
            budget_ms=budget_ms, timeout_s=timeout_s,
        )


def chrome_emulate_batch(
    target: str,
    devices: tuple[str, ...] | list[str] = ("desktop", "pixel"),
    *,
    color_scheme: str = "",
    reduced_motion: str = "",
    contrast: str = "",
    media: str = "",
    expression: str | None = None,
    output_dir: Path | None = None,
    budget_ms: int | None = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Compare multiple device presets (e.g. desktop and pixel) in one Chromium launch."""
    if color_scheme not in ("", "light", "dark"):
        raise ValueError("color-scheme must be light or dark")
    if reduced_motion not in ("", "no-preference", "reduce"):
        raise ValueError("reduced-motion must be no-preference or reduce")
    if contrast not in ("", "no-preference", "more", "less"):
        raise ValueError("contrast must be no-preference, more, or less")
    if media not in ("", "screen", "print"):
        raise ValueError("media must be screen or print")
    if type(timeout_s) is bool or not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("timeout-s must be finite and positive")
    if budget_ms is not None and budget_ms < 0:
        raise ValueError("budget-ms must be nonnegative")
    if isinstance(devices, (str, bytes)) or not isinstance(devices, (list, tuple)) or not devices:
        raise ValueError("devices must be a nonempty sequence of preset names")

    profiles = [_resolve_emulate_profile(d) for d in devices]
    url = _chromium_target(target)
    features: list[dict[str, str]] = []
    if color_scheme:
        features.append({"name": "prefers-color-scheme", "value": color_scheme})
    if reduced_motion:
        features.append({"name": "prefers-reduced-motion", "value": reduced_motion})
    if contrast:
        features.append({"name": "prefers-contrast", "value": contrast})

    rows: list[dict] = []
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s, browser=True) as (resolved, browser):
        for i, (dev_name, eff_w, eff_h, eff_scale, eff_mobile, eff_ua) in enumerate(profiles):
            out = Path(output_dir) / f"{i:02d}-{dev_name}.png" if output_dir is not None else None
            with _isolated_preview_page(browser, timeout_s=timeout_s) as client:
                rows.append(_emulate_document(
                    resolved, client, url,
                    device_name=dev_name, width=eff_w, height=eff_h, scale=eff_scale,
                    mobile=eff_mobile, user_agent=eff_ua,
                    color_scheme=color_scheme, reduced_motion=reduced_motion, contrast=contrast,
                    media=media, features=features, expression=expression, out=out,
                    budget_ms=budget_ms, timeout_s=timeout_s,
                ))
    return {
        **resolved,
        "target": url,
        "devices": [p[0] for p in profiles],
        "overflow_count": sum(1 for r in rows if r["horizontal_overflow"]),
        "error_count": sum(r["error_count"] for r in rows),
        "results": rows,
    }


_CDP_KEYS: dict[str, tuple[str, str, int, str]] = {
    "Enter": ("Enter", "Enter", 13, "\r"),
    "Tab": ("Tab", "Tab", 9, ""),
    "Escape": ("Escape", "Escape", 27, ""),
    "Space": (" ", "Space", 32, " "),
    "Backspace": ("Backspace", "Backspace", 8, ""),
    "Delete": ("Delete", "Delete", 46, ""),
    "ArrowUp": ("ArrowUp", "ArrowUp", 38, ""),
    "ArrowDown": ("ArrowDown", "ArrowDown", 40, ""),
    "ArrowLeft": ("ArrowLeft", "ArrowLeft", 37, ""),
    "ArrowRight": ("ArrowRight", "ArrowRight", 39, ""),
}


def _resolve_cdp_key(name: str) -> tuple[str, str, int, str]:
    if name in _CDP_KEYS:
        return _CDP_KEYS[name]
    if len(name) == 1:
        return (name, "", ord(name.upper()), name)
    raise ValueError(f"unsupported key name: {name!r}")


def chrome_act(
    target: str,
    *,
    steps: list[tuple[str, str]] | tuple[tuple[str, str], ...] = (),
    expect_visible: list[str] | tuple[str, ...] = (),
    expect_text: list[str] | tuple[str, ...] = (),
    expression: str | None = None,
    out: Path | None = None,
    width: int = 1280,
    height: int = 720,
    settle_ms: int = 100,
    budget_ms: int | None = 200,
    timeout_s: float = 30.0,
    executable: Path | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Run Playwright-free click/fill/key interactions, hit-target checks, and assertions via CDP."""
    if min(width, height) < 1:
        raise ValueError("width and height must be positive")
    if settle_ms < 0:
        raise ValueError("settle-ms must be nonnegative")
    if type(timeout_s) is bool or not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("timeout-s must be finite and positive")
    if budget_ms is not None and budget_ms < 0:
        raise ValueError("budget-ms must be nonnegative")
    if not steps and not expect_visible and not expect_text and expression is None:
        raise ValueError("chrome act requires at least one step or assertion")

    parsed_steps: list[tuple] = []
    for action, spec in steps:
        if action == "click":
            if not isinstance(spec, str) or not spec.strip():
                raise ValueError("click requires a nonempty CSS selector")
            parsed_steps.append(("click", spec))
        elif action == "fill":
            if not isinstance(spec, str) or "=" not in spec:
                raise ValueError(f"fill requires SELECTOR=VALUE: {spec!r}")
            sel, val = spec.split("=", 1)
            if not sel.strip():
                raise ValueError(f"fill requires SELECTOR=VALUE: {spec!r}")
            parsed_steps.append(("fill", sel, val))
        elif action == "key":
            if not isinstance(spec, str):
                raise ValueError("key must be a string")
            parsed_steps.append(("key", spec, _resolve_cdp_key(spec)))
        else:
            raise ValueError(f"unknown chrome act step: {action!r}")

    parsed_visible: list[str] = []
    for sel in expect_visible:
        if not isinstance(sel, str) or not sel.strip():
            raise ValueError("expect-visible requires a nonempty CSS selector")
        parsed_visible.append(sel)

    parsed_text: list[tuple[str, str]] = []
    for spec in expect_text:
        if not isinstance(spec, str) or "=" not in spec:
            raise ValueError(f"expect-text requires SELECTOR=SUBSTR: {spec!r}")
        sel, expected = spec.split("=", 1)
        if not sel.strip():
            raise ValueError(f"expect-text requires SELECTOR=SUBSTR: {spec!r}")
        parsed_text.append((sel, expected))

    url = _chromium_target(target)
    with _open_cdp_page(executable=executable, no_sandbox=no_sandbox, timeout_s=timeout_s) as (resolved, client):
        _cdp_viewport(client, width, height)
        client.call("Runtime.enable")
        client.call("Log.enable")
        _cdp_navigate(client, url, budget_ms=budget_ms, timeout_s=timeout_s)

        step_results: list[dict] = []
        failed: list[str] = []
        for step in parsed_steps:
            kind = step[0]
            if kind == "click":
                sel = step[1]
                probe_js = (
                    "(function(sel){"
                    " let found;"
                    " try { found = document.querySelectorAll(sel); }"
                    " catch (e) { return {ok: false, reason: 'invalid_selector', error: String(e)}; }"
                    " if (found.length === 0) return {ok: false, reason: 'missing', count: 0};"
                    " if (found.length > 1) return {ok: false, reason: 'ambiguous', count: found.length};"
                    " const el = found[0];"
                    " if (el.disabled) return {ok: false, reason: 'disabled'};"
                    " el.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});"
                    " const r = el.getBoundingClientRect();"
                    " const visible = r.width > 0 && r.height > 0 && (!el.checkVisibility || el.checkVisibility({opacityProperty: true, visibilityProperty: true}));"
                    " if (!visible) return {ok: false, reason: 'invisible'};"
                    " const x = Math.floor(r.x + r.width / 2), y = Math.floor(r.y + r.height / 2);"
                    " if (x < 0 || y < 0 || x >= window.innerWidth || y >= window.innerHeight)"
                    "  return {ok: false, reason: 'outside_viewport', point: [x, y]};"
                    " const hit = document.elementFromPoint(x, y);"
                    " if (!hit || !el.contains(hit)) {"
                    "  const blocker = hit ? (hit.id ? '#' + hit.id : hit.tagName.toLowerCase()) : null;"
                    "  return {ok: false, reason: 'occluded', point: [x, y], blocker};"
                    " }"
                    " return {ok: true, point: [x, y], tag: el.tagName.toLowerCase()};"
                    f"}})({json.dumps(sel)})"
                )
                probe = _cdp_eval(client, probe_js) or {"ok": False, "reason": "unobserved"}
                step_results.append({"action": "click", "selector": sel, **probe})
                if not probe.get("ok"):
                    failed.append(f"click:{sel}:{probe.get('reason', 'failed')}")
                    break
                px, py = probe["point"]
                client.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": px, "y": py})
                client.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": px, "y": py, "button": "left", "clickCount": 1})
                client.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": px, "y": py, "button": "left", "clickCount": 1})
            elif kind == "fill":
                _, sel, val = step
                fill_js = (
                    "(function(sel, val){"
                    " let found;"
                    " try { found = document.querySelectorAll(sel); }"
                    " catch (e) { return {ok: false, reason: 'invalid_selector', error: String(e)}; }"
                    " if (found.length === 0) return {ok: false, reason: 'missing', count: 0};"
                    " if (found.length > 1) return {ok: false, reason: 'ambiguous', count: found.length};"
                    " const el = found[0];"
                    " if (el.disabled) return {ok: false, reason: 'disabled'};"
                    " if (el.readOnly) return {ok: false, reason: 'readonly'};"
                    " el.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});"
                    " const r = el.getBoundingClientRect();"
                    " const visible = r.width > 0 && r.height > 0 && (!el.checkVisibility || el.checkVisibility({opacityProperty: true, visibilityProperty: true}));"
                    " if (!visible) return {ok: false, reason: 'invisible'};"
                    " el.focus();"
                    " const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype"
                    "  : el instanceof HTMLSelectElement ? HTMLSelectElement.prototype"
                    "  : el instanceof HTMLInputElement ? HTMLInputElement.prototype : null;"
                    " const desc = proto ? Object.getOwnPropertyDescriptor(proto, 'value') : null;"
                    " if (desc && desc.set) desc.set.call(el, val);"
                    " else el.value = val;"
                    " el.dispatchEvent(new Event('input', {bubbles: true}));"
                    " el.dispatchEvent(new Event('change', {bubbles: true}));"
                    " return {ok: true, tag: el.tagName.toLowerCase(), value_length: String(el.value ?? val).length};"
                    f"}})({json.dumps(sel)}, {json.dumps(val)})"
                )
                probe = _cdp_eval(client, fill_js) or {"ok": False, "reason": "unobserved"}
                step_results.append({"action": "fill", "selector": sel, **probe})
                if not probe.get("ok"):
                    failed.append(f"fill:{sel}:{probe.get('reason', 'failed')}")
                    break
            else:
                _, raw_key, (k_val, code, vk, txt) = step
                down_params: dict = {"type": "keyDown", "key": k_val, "windowsVirtualKeyCode": vk}
                if code:
                    down_params["code"] = code
                if txt:
                    down_params["text"] = txt
                client.call("Input.dispatchKeyEvent", down_params)
                up_params: dict = {"type": "keyUp", "key": k_val, "windowsVirtualKeyCode": vk}
                if code:
                    up_params["code"] = code
                client.call("Input.dispatchKeyEvent", up_params)
                step_results.append({"action": "key", "key": raw_key, "ok": True})

        if settle_ms > 0:
            client.drain_events(settle_ms / 1000.0)

        check_results: list[dict] = []
        for sel in parsed_visible:
            vis_js = (
                "(function(sel){"
                " let found;"
                " try { found = document.querySelectorAll(sel); }"
                " catch (e) { return {ok: false, reason: 'invalid_selector', error: String(e)}; }"
                " if (found.length !== 1) return {ok: false, reason: found.length ? 'ambiguous' : 'missing', count: found.length};"
                " const el = found[0], r = el.getBoundingClientRect();"
                " const visible = r.width > 0 && r.height > 0 && (!el.checkVisibility || el.checkVisibility({opacityProperty: true, visibilityProperty: true}));"
                " return {ok: visible, reason: visible ? null : 'invisible'};"
                f"}})({json.dumps(sel)})"
            )
            chk = _cdp_eval(client, vis_js) or {"ok": False, "reason": "unobserved"}
            check_results.append({"kind": "expect_visible", "selector": sel, **chk})
            if not chk.get("ok"):
                failed.append(f"expect_visible:{sel}")

        for sel, expected in parsed_text:
            txt_js = (
                "(function(sel, expected){"
                " let found;"
                " try { found = document.querySelectorAll(sel); }"
                " catch (e) { return {ok: false, reason: 'invalid_selector', error: String(e)}; }"
                " if (found.length !== 1) return {ok: false, reason: found.length ? 'ambiguous' : 'missing', count: found.length};"
                " const actual = (found[0].textContent || '').trim();"
                " const ok = actual.includes(expected);"
                " return {ok, actual: actual.slice(0, 200), reason: ok ? null : 'mismatch'};"
                f"}})({json.dumps(sel)}, {json.dumps(expected)})"
            )
            chk = _cdp_eval(client, txt_js) or {"ok": False, "reason": "unobserved"}
            check_results.append({"kind": "expect_text", "selector": sel, "expected": expected, **chk})
            if not chk.get("ok"):
                failed.append(f"expect_text:{sel}")

        geometry = _cdp_geometry(client, width, height)
        console = _observe_console(resolved, client, url)
        value = _cdp_eval(client, expression) if expression is not None else None
        shot_info = _cdp_png(client, out) if out is not None else None
        return {
            **resolved,
            "target": url,
            "ok": not failed,
            "failed": failed,
            "steps": step_results,
            "checks": check_results,
            **geometry,
            "error_count": console["error_count"],
            "errors": console["errors"],
            "screenshot": shot_info,
            **({"value": value} if expression is not None else {}),
        }


def chrome_cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="btk.py chrome", description="Headless Chromium observations (no Playwright)")
    sub = parser.add_subparsers(dest="action", required=True)

    p_which = sub.add_parser("which", help="locate Chromium / chrome-headless-shell and print its version")
    p_which.add_argument("--executable", type=Path)
    p_which.add_argument("--json", action="store_true")

    for name, need_out in (("dom", False), ("shot", True), ("pdf", True)):
        p = sub.add_parser(name, help=f"run Chromium --{'dump-dom' if name == 'dom' else 'screenshot' if name == 'shot' else 'print-to-pdf'}")
        p.add_argument("target", help="URL or local HTML file path")
        p.add_argument("--out", type=Path, required=need_out, help="output file path")
        if name == "shot":
            p.add_argument("--width", type=int, default=1280)
            p.add_argument("--height", type=int, default=720)
        p.add_argument("--budget-ms", type=int, help="virtual time budget in milliseconds")
        p.add_argument("--timeout-s", type=float, default=30.0)
        p.add_argument("--executable", type=Path)
        p.add_argument("--no-sandbox", action="store_true")
        if name != "dom":
            p.add_argument("--json", action="store_true")

    p_eval = sub.add_parser("eval", help="evaluate one JS expression in Chromium via CDP without Playwright")
    p_eval.add_argument("target", help="URL or local HTML file path")
    p_eval.add_argument("expression", help="JavaScript expression to evaluate")
    p_eval.add_argument("--budget-ms", type=int)
    p_eval.add_argument("--timeout-s", type=float, default=30.0)
    p_eval.add_argument("--executable", type=Path)
    p_eval.add_argument("--no-sandbox", action="store_true")
    p_eval.add_argument("--json", action="store_true")

    p_con = sub.add_parser("console", help="collect console logs and uncaught JS exceptions via CDP without Playwright")
    p_con.add_argument("target", help="URL or local HTML file path")
    p_con.add_argument("--budget-ms", type=int, default=200)
    p_con.add_argument("--timeout-s", type=float, default=30.0)
    p_con.add_argument("--executable", type=Path)
    p_con.add_argument("--no-sandbox", action="store_true")
    p_con.add_argument("--fail-on-error", action="store_true")
    p_con.add_argument("--json", action="store_true")

    p_lay = sub.add_parser("layout", help="inspect layout size, overflow, and metrics via CDP without Playwright")
    p_lay.add_argument("target", help="URL or local HTML file path")
    p_lay.add_argument("--width", type=int, default=1280)
    p_lay.add_argument("--height", type=int, default=720)
    p_lay.add_argument("--budget-ms", type=int)
    p_lay.add_argument("--timeout-s", type=float, default=30.0)
    p_lay.add_argument("--executable", type=Path)
    p_lay.add_argument("--no-sandbox", action="store_true")
    p_lay.add_argument("--json", action="store_true")

    p_a11y = sub.add_parser("a11y", help="extract named accessibility tree nodes via CDP without Playwright")
    p_a11y.add_argument("target", help="URL or local HTML file path")
    p_a11y.add_argument("--role", default="", help="filter by ARIA role (e.g. button, link, heading)")
    p_a11y.add_argument("--limit", type=int, default=200)
    p_a11y.add_argument("--budget-ms", type=int)
    p_a11y.add_argument("--timeout-s", type=float, default=30.0)
    p_a11y.add_argument("--executable", type=Path)
    p_a11y.add_argument("--no-sandbox", action="store_true")
    p_a11y.add_argument("--json", action="store_true")

    p_net = sub.add_parser("net", help="inspect network requests, statuses, and load failures via CDP without Playwright")
    p_net.add_argument("target", help="URL or local HTML file path")
    p_net.add_argument("--budget-ms", type=int, default=200)
    p_net.add_argument("--timeout-s", type=float, default=30.0)
    p_net.add_argument("--executable", type=Path)
    p_net.add_argument("--no-sandbox", action="store_true")
    p_net.add_argument("--fail-on-error", action="store_true")
    p_net.add_argument("--json", action="store_true")

    p_sec = sub.add_parser("security", help="inspect TLS certificate details and SecurityState via CDP without Playwright")
    p_sec.add_argument("target", help="URL or local HTML file path")
    p_sec.add_argument("--budget-ms", type=int)
    p_sec.add_argument("--timeout-s", type=float, default=30.0)
    p_sec.add_argument("--executable", type=Path)
    p_sec.add_argument("--no-sandbox", action="store_true")
    p_sec.add_argument("--json", action="store_true")

    p_stg = sub.add_parser("storage", help="inspect cookie metadata (values redacted) and storage keys via CDP")
    p_stg.add_argument("target", help="URL or local HTML file path")
    p_stg.add_argument("--budget-ms", type=int)
    p_stg.add_argument("--timeout-s", type=float, default=30.0)
    p_stg.add_argument("--executable", type=Path)
    p_stg.add_argument("--no-sandbox", action="store_true")
    p_stg.add_argument("--json", action="store_true")

    p_inspect = sub.add_parser("inspect", help="share one Chromium navigation across selected CDP observations")
    p_inspect.add_argument("target", help="URL or local HTML file path")
    p_inspect.add_argument("--checks", nargs="+", choices=_CHROME_CHECKS)
    p_inspect.add_argument("--expression", help="JavaScript expression (evaluated last)")
    p_inspect.add_argument("--width", type=int, default=1280)
    p_inspect.add_argument("--height", type=int, default=720)
    p_inspect.add_argument("--role", default="")
    p_inspect.add_argument("--limit", type=int, default=200)
    p_inspect.add_argument("--budget-ms", type=int, default=200)
    p_inspect.add_argument("--timeout-s", type=float, default=30.0)
    p_inspect.add_argument("--executable", type=Path)
    p_inspect.add_argument("--no-sandbox", action="store_true")
    p_inspect.add_argument("--fail-on-error", action="store_true", help="fail on observed console or network errors")

    p_ext = sub.add_parser("ext", help="validate a Chrome extension manifest.json and referenced files")
    p_ext.add_argument("path", type=Path, help="extension directory or manifest.json path")
    p_ext.add_argument("--json", action="store_true")

    p_patch = sub.add_parser("patch", help="patch element tag/attributes/HTML via CDP and preview DOM/PNG/layout")
    p_patch.add_argument("target", help="URL or local HTML file path")
    p_patch.add_argument("selector", help="CSS selector for target element(s)")
    p_patch.add_argument("--attr", action="append", default=[], help="set attribute KEY=VALUE (repeatable)")
    p_patch.add_argument("--remove-attr", action="append", default=[], help="remove attribute KEY (repeatable)")
    p_patch.add_argument("--text", help="replace textContent")
    p_patch.add_argument("--html", help="replace innerHTML")
    p_patch.add_argument("--tag", help="replace element tag name preserving attributes and children")
    p_patch.add_argument("--shot", type=Path, help="save PNG preview after patching")
    p_patch.add_argument("--dom", action="store_true", help="print patched outerHTML")
    p_patch.add_argument("--width", type=int, default=1280)
    p_patch.add_argument("--height", type=int, default=720)
    p_patch.add_argument("--budget-ms", type=int)
    p_patch.add_argument("--timeout-s", type=float, default=30.0)
    p_patch.add_argument("--executable", type=Path)
    p_patch.add_argument("--no-sandbox", action="store_true")
    p_patch.add_argument("--json", action="store_true")

    p_prev = sub.add_parser("preview", help="preview a URL, HTML file, or stdin snippet (-) with layout, errors, and PNG")
    p_prev.add_argument("target", nargs="+", help="URLs or local HTML files; '-' for single stdin HTML")
    p_prev.add_argument("--out", type=Path, help="optional PNG screenshot output path (single preview)")
    p_prev.add_argument("--site-root", type=Path, help="serve finished HTML files from this publication root in batch mode")
    p_prev.add_argument("--output-dir", type=Path, help="optional directory for numbered batch PNGs")
    p_prev.add_argument("--width", type=int, default=1280)
    p_prev.add_argument("--height", type=int, default=720)
    p_prev.add_argument("--budget-ms", type=int, default=200)
    p_prev.add_argument("--timeout-s", type=float, default=30.0)
    p_prev.add_argument("--executable", type=Path)
    p_prev.add_argument("--no-sandbox", action="store_true")
    p_prev.add_argument("--json", action="store_true")

    p_query = sub.add_parser("query", help="query DOM elements by CSS selector via CDP (tags, attrs, visibility, rect)")
    p_query.add_argument("target", help="URL or local HTML file path")
    p_query.add_argument("selector", help="CSS selector")
    p_query.add_argument("--limit", type=int, default=50)
    p_query.add_argument("--width", type=int, default=1280)
    p_query.add_argument("--height", type=int, default=720)
    p_query.add_argument("--budget-ms", type=int)
    p_query.add_argument("--timeout-s", type=float, default=30.0)
    p_query.add_argument("--executable", type=Path)
    p_query.add_argument("--no-sandbox", action="store_true")
    p_query.add_argument("--json", action="store_true")

    p_style = sub.add_parser("style", help="inspect computed styles and bounding rects for a CSS selector via CDP")
    p_style.add_argument("target", help="URL or local HTML file path")
    p_style.add_argument("selector", help="CSS selector")
    p_style.add_argument("--prop", action="append", default=[], help="CSS property name (repeatable)")
    p_style.add_argument("--limit", type=int, default=20)
    p_style.add_argument("--width", type=int, default=1280)
    p_style.add_argument("--height", type=int, default=720)
    p_style.add_argument("--budget-ms", type=int)
    p_style.add_argument("--timeout-s", type=float, default=30.0)
    p_style.add_argument("--executable", type=Path)
    p_style.add_argument("--no-sandbox", action="store_true")
    p_style.add_argument("--json", action="store_true")

    p_perf = sub.add_parser("perf", help="inspect CDP Performance.getMetrics and navigation timing without Playwright")
    p_perf.add_argument("target", help="URL or local HTML file path")
    p_perf.add_argument("--budget-ms", type=int, default=200)
    p_perf.add_argument("--timeout-s", type=float, default=30.0)
    p_perf.add_argument("--executable", type=Path)
    p_perf.add_argument("--no-sandbox", action="store_true")
    p_perf.add_argument("--json", action="store_true")

    p_links = sub.add_parser("links", help="extract links and asset URLs (a, link, script, img) via CDP")
    p_links.add_argument("target", help="URL or local HTML file path")
    p_links.add_argument("--kind", choices=("all", "a", "link", "script", "img"), default="all")
    p_links.add_argument("--limit", type=int, default=200)
    p_links.add_argument("--budget-ms", type=int)
    p_links.add_argument("--timeout-s", type=float, default=30.0)
    p_links.add_argument("--executable", type=Path)
    p_links.add_argument("--no-sandbox", action="store_true")
    p_links.add_argument("--json", action="store_true")

    p_forms = sub.add_parser("forms", help="inspect forms and input controls (labels, placeholders, required) via CDP")
    p_forms.add_argument("target", help="URL or local HTML file path")
    p_forms.add_argument("--budget-ms", type=int)
    p_forms.add_argument("--timeout-s", type=float, default=30.0)
    p_forms.add_argument("--executable", type=Path)
    p_forms.add_argument("--no-sandbox", action="store_true")
    p_forms.add_argument("--json", action="store_true")

    p_meta = sub.add_parser("meta", help="inspect document metadata (title, lang, meta tags, canonical, headings) via CDP")
    p_meta.add_argument("target", help="URL or local HTML file path")
    p_meta.add_argument("--budget-ms", type=int)
    p_meta.add_argument("--timeout-s", type=float, default=30.0)
    p_meta.add_argument("--executable", type=Path)
    p_meta.add_argument("--no-sandbox", action="store_true")
    p_meta.add_argument("--json", action="store_true")

    p_media = sub.add_parser("media", help="inspect images, SVGs, video/audio, and canvas elements via CDP")
    p_media.add_argument("target", help="URL or local HTML file path")
    p_media.add_argument("--limit", type=int, default=100)
    p_media.add_argument("--budget-ms", type=int)
    p_media.add_argument("--timeout-s", type=float, default=30.0)
    p_media.add_argument("--executable", type=Path)
    p_media.add_argument("--no-sandbox", action="store_true")
    p_media.add_argument("--json", action="store_true")

    p_fonts = sub.add_parser("fonts", help="inspect document.fonts status and computed font-family usage via CDP")
    p_fonts.add_argument("target", help="URL or local HTML file path")
    p_fonts.add_argument("--budget-ms", type=int)
    p_fonts.add_argument("--timeout-s", type=float, default=30.0)
    p_fonts.add_argument("--executable", type=Path)
    p_fonts.add_argument("--no-sandbox", action="store_true")
    p_fonts.add_argument("--json", action="store_true")

    p_probe = sub.add_parser("probe", help="🧪 runtime regression probes: card heights, glyph tofu, fetch-failure residue, hash-cycle DOM growth")
    p_probe.add_argument("kind", choices=_PROBE_KINDS)
    p_probe.add_argument("target", help="URL or local HTML file path")
    p_probe.add_argument("--selector", default=".ui-shelf-row > li", help="card-heights cards / fetch-failure residue elements")
    p_probe.add_argument("--glyph", action="append", help="glyphs: one glyph to draw (repeatable; default ✕ ☰)")
    p_probe.add_argument("--fail-url", default="", help="fetch-failure: reject fetch URLs containing this (default all)")
    p_probe.add_argument("--text", default="Loading...", help="fetch-failure: residual text to look for")
    p_probe.add_argument("--hash", action="append", help="hash-cycle: next location.hash (repeatable, in order)")
    p_probe.add_argument("--budget-ms", type=int, default=200)
    p_probe.add_argument("--timeout-s", type=float, default=30.0)
    p_probe.add_argument("--executable", type=Path)
    p_probe.add_argument("--no-sandbox", action="store_true")
    p_probe.add_argument("--json", action="store_true")

    p_hdr = sub.add_parser("headers", help="inspect main document HTTP status, protocol, and response headers via CDP")
    p_hdr.add_argument("target", help="URL or local HTML file path")
    p_hdr.add_argument("--budget-ms", type=int, default=200)
    p_hdr.add_argument("--timeout-s", type=float, default=30.0)
    p_hdr.add_argument("--executable", type=Path)
    p_hdr.add_argument("--no-sandbox", action="store_true")
    p_hdr.add_argument("--json", action="store_true")

    p_cov = sub.add_parser("coverage", help="measure live JS and CSS code usage via CDP Profiler and CSS domains")
    p_cov.add_argument("target", help="URL or local HTML file path")
    p_cov.add_argument("--kind", choices=("all", "js", "css"), default="all")
    p_cov.add_argument("--min-js", type=float, help="minimum JS byte usage percentage (0-100)")
    p_cov.add_argument("--min-css", type=float, help="minimum CSS byte usage percentage (0-100)")
    p_cov.add_argument("--budget-ms", type=int, default=200)
    p_cov.add_argument("--timeout-s", type=float, default=30.0)
    p_cov.add_argument("--executable", type=Path)
    p_cov.add_argument("--no-sandbox", action="store_true")
    p_cov.add_argument("--json", action="store_true")

    p_emul = sub.add_parser("emulate", help="test dark mode, reduced-motion, print media, or device presets via CDP Emulation")
    p_emul.add_argument("target", help="URL or local HTML file path")
    p_emul.add_argument("--device", default="", help="preset device (desktop, pixel, iphone, ipad)")
    p_emul.add_argument("--devices", nargs="+", choices=tuple(_CHROME_DEVICE_PRESETS), help="compare multiple presets in one Chromium launch")
    p_emul.add_argument("--color-scheme", choices=("light", "dark"), default="")
    p_emul.add_argument("--reduced-motion", choices=("no-preference", "reduce"), default="")
    p_emul.add_argument("--contrast", choices=("no-preference", "more", "less"), default="")
    p_emul.add_argument("--media", choices=("screen", "print"), default="")
    p_emul.add_argument("--width", type=int, default=None)
    p_emul.add_argument("--height", type=int, default=None)
    p_emul.add_argument("--scale", type=float, default=None)
    p_emul.add_argument("--mobile", action="store_true", default=None)
    p_emul.add_argument("--user-agent", default=None)
    p_emul.add_argument("--expression", help="optional JS expression evaluated after navigation")
    p_emul.add_argument("--out", type=Path, help="optional PNG screenshot output path (single device)")
    p_emul.add_argument("--output-dir", type=Path, help="optional PNG directory for --devices batch mode")
    p_emul.add_argument("--budget-ms", type=int, default=200)
    p_emul.add_argument("--timeout-s", type=float, default=30.0)
    p_emul.add_argument("--executable", type=Path)
    p_emul.add_argument("--no-sandbox", action="store_true")
    p_emul.add_argument("--fail-on-error", action="store_true")
    p_emul.add_argument("--fail-on-overflow", action="store_true")
    p_emul.add_argument("--json", action="store_true")

    class _OrderedStepAction(argparse.Action):
        def __call__(self, parser_obj, namespace, values, option_string=None):
            steps = getattr(namespace, self.dest, None)
            if steps is None:
                steps = []
                setattr(namespace, self.dest, steps)
            steps.append((option_string.lstrip("-"), values))

    p_act = sub.add_parser("act", help="run Playwright-free click/fill/key steps, hit-checks, and assertions via CDP")
    p_act.add_argument("target", help="URL or local HTML file path")
    p_act.add_argument("--click", action=_OrderedStepAction, dest="steps", metavar="SELECTOR", help="click unique visible element via CDP Input")
    p_act.add_argument("--fill", action=_OrderedStepAction, dest="steps", metavar="SELECTOR=VALUE", help="focus and fill input/textarea/select")
    p_act.add_argument("--key", action=_OrderedStepAction, dest="steps", metavar="KEY", help="dispatch keyDown/keyUp via CDP Input")
    p_act.add_argument("--expect-visible", action="append", default=[], metavar="SELECTOR")
    p_act.add_argument("--expect-text", action="append", default=[], metavar="SELECTOR=SUBSTR")
    p_act.add_argument("--expression", help="optional JS expression evaluated after steps")
    p_act.add_argument("--out", type=Path, help="optional PNG screenshot output path after steps")
    p_act.add_argument("--width", type=int, default=1280)
    p_act.add_argument("--height", type=int, default=720)
    p_act.add_argument("--settle-ms", type=int, default=100)
    p_act.add_argument("--budget-ms", type=int, default=200)
    p_act.add_argument("--timeout-s", type=float, default=30.0)
    p_act.add_argument("--executable", type=Path)
    p_act.add_argument("--no-sandbox", action="store_true")
    p_act.add_argument("--fail-on-error", action="store_true")
    p_act.add_argument("--fail-on-overflow", action="store_true")
    p_act.add_argument("--json", action="store_true")
    p_act.set_defaults(steps=[])

    args = parser.parse_args(argv)
    try:
        if args.action == "which":
            info = chrome_which(args.executable)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"{info['path']} ({info['source']}) - {info['version']}")
            return 0
        if args.action == "dom":
            info = chrome_dump_dom(args.target, out=args.out, budget_ms=args.budget_ms,
                                   timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.out is None:
                sys.stdout.write(info["html"])
            else:
                print(f"{args.out} ({info['bytes']} B)")
            return 0
        if args.action == "inspect":
            info = chrome_inspect(args.target, checks=tuple(args.checks) if args.checks is not None else None, expression=args.expression,
                                  width=args.width, height=args.height, role=args.role, limit=args.limit,
                                  budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                                  executable=args.executable, no_sandbox=args.no_sandbox)
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return int(args.fail_on_error and any(info.get(name, {}).get("error_count", 0)
                                                 for name in ("console", "net")))
        if args.action == "eval":
            info = chrome_eval(args.target, args.expression, budget_ms=args.budget_ms,
                               timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            print(json.dumps(info if args.json else info["value"], ensure_ascii=False, indent=2 if args.json else None))
            return 0
        if args.action == "console":
            info = chrome_console(args.target, budget_ms=args.budget_ms,
                                  timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                for msg in info["messages"]:
                    print(f"[{msg['level']}] {msg['text']}")
            return 1 if (args.fail_on_error and info["error_count"] > 0) else 0
        if args.action == "layout":
            info = chrome_layout(args.target, width=args.width, height=args.height, budget_ms=args.budget_ms,
                                 timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                cs = info["content_size"]
                print(f"{cs['width']}x{cs['height']} overflow={info['horizontal_overflow']} nodes={info['nodes']}")
            return 0
        if args.action == "a11y":
            info = chrome_a11y(args.target, role=args.role, limit=args.limit, budget_ms=args.budget_ms,
                               timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                for n in info["nodes"]:
                    print(f"{n['role']}: {n['name']}")
            return 0
        if args.action == "net":
            info = chrome_net(args.target, budget_ms=args.budget_ms,
                              timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                for r in info["requests"]:
                    st = "FAILED" if r["failed"] else r["status"]
                    print(f"{st} {r['method']} {r['url']}")
            return 1 if (args.fail_on_error and info["error_count"] > 0) else 0
        if args.action == "security":
            info = chrome_security(args.target, budget_ms=args.budget_ms,
                                   timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                cert = info["certificate"]
                extra = f" {cert['protocol']} {cert['issuer']}" if cert else ""
                print(f"{info['security_state']}{extra}")
            return 0
        if args.action == "storage":
            info = chrome_storage(args.target, budget_ms=args.budget_ms,
                                  timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"cookies={info['cookie_count']} localStorage={info['local_storage_keys']} sessionStorage={info['session_storage_keys']}")
            return 0
        if args.action == "ext":
            info = chrome_ext(args.path)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"{info['name']} v{info['version']} (mv{info['manifest_version']}) valid={info['valid']} missing={len(info['missing_files'])}")
            return 0 if info["valid"] else 1
        if args.action == "patch":
            info = chrome_patch(args.target, args.selector, attrs=args.attr, remove_attrs=args.remove_attr,
                                text=args.text, html=args.html, tag=args.tag, shot=args.shot,
                                width=args.width, height=args.height, budget_ms=args.budget_ms,
                                timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            elif args.dom:
                sys.stdout.write(info["html"])
            else:
                cs = info["content_size"]
                print(f"matched={info['matched']} {cs['width']}x{cs['height']} overflow={info['horizontal_overflow']}")
            return 0
        if args.action == "preview":
            if len(args.target) > 1 or args.site_root is not None or args.output_dir is not None:
                if args.out is not None:
                    raise ValueError("batch preview uses --output-dir, not --out")
                rows = chrome_preview_batch(args.target, site_root=args.site_root, output_dir=args.output_dir,
                                            width=args.width, height=args.height, budget_ms=args.budget_ms,
                                            timeout_s=args.timeout_s, executable=args.executable,
                                            no_sandbox=args.no_sandbox)
                if args.json:
                    print(json.dumps(rows, ensure_ascii=False, indent=2))
                else:
                    for row in rows:
                        cs = row["content_size"]
                        print(f"{row['target']} title={row['title']!r} {cs['width']}x{cs['height']} overflow={row['horizontal_overflow']} errors={row['error_count']}")
                return 0
            info = chrome_preview(args.target[0], out=args.out, width=args.width, height=args.height,
                                  budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                                  executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                cs = info["content_size"]
                print(f"title={info['title']!r} {cs['width']}x{cs['height']} overflow={info['horizontal_overflow']} errors={info['error_count']}")
            return 0
        if args.action == "query":
            info = chrome_query(args.target, args.selector, limit=args.limit, width=args.width, height=args.height,
                                budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                                executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"matched={info['matched']}")
                for el in info["elements"]:
                    ident = f"#{el['id']}" if el["id"] else ""
                    print(f"[{el['index']}] <{el['tag']}{ident}> visible={el['visible']} {el['text']!r}")
            return 0
        if args.action == "style":
            info = chrome_style(args.target, args.selector, props=args.prop or None, limit=args.limit,
                                width=args.width, height=args.height, budget_ms=args.budget_ms,
                                timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"matched={info['matched']}")
                for el in info["elements"]:
                    ident = f"#{el['id']}" if el["id"] else ""
                    props_str = " ".join(f"{k}={v}" for k, v in el["computed"].items())
                    print(f"[{el['index']}] <{el['tag']}{ident}> {props_str}")
            return 0
        if args.action == "perf":
            info = chrome_perf(args.target, budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                               executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                nav = info.get("navigation") or {}
                print(f"dcl={nav.get('dom_content_loaded_ms')}ms load={nav.get('load_event_ms')}ms resources={info['resource_count']} nodes={info['metrics'].get('Nodes')}")
            return 0
        if args.action == "links":
            info = chrome_links(args.target, kind=args.kind, limit=args.limit, budget_ms=args.budget_ms,
                                timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"total={info['total']} external={info['external_count']}")
                for it in info["items"]:
                    print(f"[{it['kind']}] {it['url']} ({it['label']})")
            return 0
        if args.action == "forms":
            info = chrome_forms(args.target, budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                                executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"forms={info['form_count']} fields={info['field_count']} missing_label={info['missing_label_count']} missing_placeholder={info['missing_placeholder_count']}")
            return 0
        if args.action == "meta":
            info = chrome_meta(args.target, budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                               executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"title={info['title']!r} lang={info['lang']!r} metas={len(info['metas'])} headings={len(info['headings'])}")
            return 0
        if args.action == "media":
            info = chrome_media(args.target, limit=args.limit, budget_ms=args.budget_ms,
                                timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"images={info['image_count']} broken={info['broken_count']} missing_alt={info['missing_alt_count']} svg={info['svg_count']} canvas={info['canvas_count']}")
            return 0
        if args.action == "fonts":
            info = chrome_fonts(args.target, budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                                executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"faces={info['face_count']} loaded={info['loaded_count']} used={len(info['used_families'])}")
            return 0
        if args.action == "probe":
            info = chrome_probe(args.target, args.kind, selector=args.selector,
                                glyphs=tuple(args.glyph or ("✕", "☰")), fail_url=args.fail_url, text=args.text,
                                hashes=tuple(args.hash or ()), budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                                executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                summary = {"card-heights": lambda: f"matched={info.get('matched')} max_spread={info.get('max_spread')}",
                           "glyphs": lambda: " ".join(f"{g['glyph']}:{'tofu' if g['same_as_notdef'] else 'blank' if g['blank'] else 'ink'}"
                                                      for g in info.get("glyphs", [])),
                           "fetch-failure": lambda: f"injected={len(info.get('injected', []))} residual={info.get('residual_count')}",
                           "hash-cycle": lambda: f"steps={len(info.get('steps', []))} final_delta={info.get('final_delta')}"}
                print(f"{args.kind}: {summary[args.kind]()}")
            return 0
        if args.action == "headers":
            info = chrome_headers(args.target, budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                                  executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"status={info['status']} protocol={info['protocol']} headers={len(info['headers'])}")
            return 0
        if args.action == "coverage":
            info = chrome_coverage(args.target, kind=args.kind, min_js=args.min_js, min_css=args.min_css,
                                   budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                                   executable=args.executable, no_sandbox=args.no_sandbox)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                js_pct = info["js"]["used_pct"] if info["js"] else "-"
                css_pct = info["css"]["used_pct"] if info["css"] else "-"
                print(f"js={js_pct}% css={css_pct}% ok={info['ok']} failed={info['failed']}")
            return 0 if info["ok"] else 1
        if args.action == "emulate":
            if args.devices:
                if args.out is not None:
                    raise ValueError("--devices batch mode uses --output-dir, not --out")
                info = chrome_emulate_batch(
                    args.target, devices=args.devices, color_scheme=args.color_scheme,
                    reduced_motion=args.reduced_motion, contrast=args.contrast,
                    media=args.media, expression=args.expression, output_dir=args.output_dir,
                    budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                    executable=args.executable, no_sandbox=args.no_sandbox,
                )
                ok = not (args.fail_on_error and info["error_count"] > 0) and not (
                    args.fail_on_overflow and info["overflow_count"] > 0)
                if args.json:
                    print(json.dumps(info, ensure_ascii=False, indent=2))
                else:
                    for row in info["results"]:
                        cs = row["content_size"]
                        dev = row["emulation"]["device"] or "custom"
                        print(f"[{dev}] {cs['width']}x{cs['height']} overflow={row['horizontal_overflow']} errors={row['error_count']}")
                return 0 if ok else 1
            info = chrome_emulate(args.target, device=args.device, color_scheme=args.color_scheme,
                                  reduced_motion=args.reduced_motion, contrast=args.contrast,
                                  media=args.media, width=args.width, height=args.height,
                                  scale=args.scale, mobile=args.mobile, user_agent=args.user_agent,
                                  expression=args.expression, out=args.out,
                                  budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                                  executable=args.executable, no_sandbox=args.no_sandbox)
            ok = not (args.fail_on_error and info["error_count"] > 0) and not (
                args.fail_on_overflow and info["horizontal_overflow"])
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                cs = info["content_size"]
                print(f"media={info['emulation']['media']} dark={info['matched'].get('dark')} {cs['width']}x{cs['height']} overflow={info['horizontal_overflow']} errors={info['error_count']}")
            return 0 if ok else 1
        if args.action == "act":
            info = chrome_act(args.target, steps=args.steps, expect_visible=args.expect_visible,
                              expect_text=args.expect_text, expression=args.expression, out=args.out,
                              width=args.width, height=args.height, settle_ms=args.settle_ms,
                              budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                              executable=args.executable, no_sandbox=args.no_sandbox)
            if args.fail_on_error and info["error_count"] > 0:
                info["failed"].append("console_error")
            if args.fail_on_overflow and info["horizontal_overflow"]:
                info["failed"].append("horizontal_overflow")
            info["ok"] = not info["failed"]
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                print(f"ok={info['ok']} steps={len(info['steps'])} checks={len(info['checks'])} errors={info['error_count']} failed={info['failed']}")
            return 0 if info["ok"] else 1
        if args.action == "shot":
            info = chrome_screenshot(args.target, out=args.out, width=args.width, height=args.height,
                                     budget_ms=args.budget_ms, timeout_s=args.timeout_s,
                                     executable=args.executable, no_sandbox=args.no_sandbox)
        else:
            info = chrome_pdf(args.target, out=args.out, budget_ms=args.budget_ms,
                              timeout_s=args.timeout_s, executable=args.executable, no_sandbox=args.no_sandbox)
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(f"{info['path']} ({info['bytes']} B)")
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        sys.stderr.write(f"btk.py chrome: {exc}\n")
        return 1


# ---- command line ----------------------------------------------------------------------

FETCH_COMMANDS = ("fetch",)
PLAN_COMMANDS = ("plan",)
PAGE_COMMANDS = ("observe", "act", "pages", "locate", "count", "describe", "compare", "reduce", "replay", "operations")
EVIDENCE_COMMANDS = {"check-png": check_png_cli, "check-evidence": check_evidence_cli, "check-capture-evidence": check_capture_evidence_cli,
                     "write-capture-evidence": write_capture_evidence_cli, "probe-capture-rejections": probe_capture_rejections_cli}
COMMANDS = FETCH_COMMANDS + PLAN_COMMANDS + PAGE_COMMANDS + tuple(EVIDENCE_COMMANDS) + ("chrome", "js-search", "pw-test")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        sys.stdout.write("usage: btk.py {" + ",".join(COMMANDS) + "} ...\n")
        return 0 if argv else 2
    if argv[0] in FETCH_COMMANDS:
        return fetch_cli(argv[1:])
    if argv[0] in PLAN_COMMANDS:
        return plan_cli(argv[1:])
    if argv[0] in PAGE_COMMANDS:
        return page_main(argv)
    if argv[0] in EVIDENCE_COMMANDS:
        return EVIDENCE_COMMANDS[argv[0]](argv[1:])
    if argv[0] == "chrome":
        return chrome_cli(argv[1:])
    if argv[0] == "js-search":
        return js_search_cli(argv[1:])
    if argv[0] == "pw-test":
        return pw_test_cli(argv[1:])
    sys.stderr.write(f"btk.py: unknown command {argv[0]!r}; expected one of {COMMANDS}\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
