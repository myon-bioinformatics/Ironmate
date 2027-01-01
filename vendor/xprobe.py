"""Stdlib-only search and failure probes; copy this file to vendor it.

Importing this module performs no I/O. Probes execute only caller-supplied
callables, and are not a sandbox or a timeout mechanism.
"""

import ast, codecs, fnmatch, json, os, random, re, stat, unicodedata, xml.etree.ElementTree as ET
from pathlib import Path

__version__ = "0.4.0"
__all__ = ["search_text", "search_files", "boundary_cases", "run_cases", "timed_call", "resource_probe",
           "planned_order", "measure_sample",
           "known_bad_cases", "generate_cases", "corpus_to_json",
           "corpus_from_json", "merge_cases", "cases_from_junit", "main",
           "pytest_receipt", "case_factor_matrix", "generate_factor_cases",
           "explain_outcome", "pattern_presets", "normalize_text",
           "load_toml", "load_yaml", "junit_annotations", "portability_findings",
           "emoji_sequences", "emoji_identity", "emoji_name", "emoji_find", "emoji_inventory",
           "load_emoji_names", "hidden_text", "hidden_text_rules", "strip_hidden", "hidden_text_scan",
           "mojibake_text", "restore_mojibake", "mojibake_scan", "decode_text", "readable_text",
           "python_symbols", "python_definition_collisions", "discover_files", "discover_python",
           "python_import_references", "discover_import_references", "duplicate_python_symbols",
           "python_call_references", "discover_call_references",
           "probe_reference_mutations", "verify_reference_mutation_receipt", "relocation_probe", "rename_python_names",
           "python_scope_bindings", "relocation_factor_cases", "relocation_probe_batch",
           "python_ast_mutation_catalog", "identifier_collision_groups"]



def _python_scope_table(source):
    import symtable

    return symtable.symtable(source, "<xprobe-scope>", "exec")


def python_scope_bindings(source, *, max_bytes=32 * 1024 * 1024,
                          max_scopes=10000, max_symbols=100000):
    """Inspect compiler-classified lexical bindings without executing source.

    Scope IDs are child-index paths for this source and interpreter only;
    they are not persistent IDs or resolved cross-module references.
    """
    for name, value in (("max_bytes", max_bytes), ("max_scopes", max_scopes),
                        ("max_symbols", max_symbols)):
        _limit(value, name)
    if not isinstance(source, (str, bytes)):
        raise TypeError("source must be str or bytes")
    if len(source.encode("utf-8") if isinstance(source, str) else source) > max_bytes:
        raise ValueError("source exceeds max_bytes")
    flags = ("local", "global", "declared_global", "nonlocal", "free", "parameter",
             "imported", "assigned", "referenced", "annotated", "namespace")
    rows, pending, total = [], [(_python_scope_table(source), "0", None)], 0
    while pending:
        scope, identity, parent = pending.pop()
        symbols = sorted(scope.get_symbols(), key=lambda item: item.get_name())
        total += len(symbols)
        if len(rows) >= max_scopes or total > max_symbols:
            raise ValueError("scope inventory exceeds declared bounds")
        kind = scope.get_type()
        rows.append({"id": identity, "parent": parent, "name": scope.get_name(),
                     "kind": getattr(kind, "value", kind), "line": scope.get_lineno(),
                     "symbols": [{"name": symbol.get_name(),
                                  "flags": [flag for flag in flags
                                            if getattr(symbol, "is_" + flag)()]}
                                 for symbol in symbols]})
        children = scope.get_children()
        pending.extend((child, identity + "." + str(index), identity)
                       for index, child in reversed(list(enumerate(children))))
    return rows


def _local_rename_sites(source, tree, original, names, scope):
    """Select only ordinary local Name nodes in a unique top-level function."""
    if not isinstance(scope, str) or not scope.isidentifier():
        raise ValueError("scope must name one top-level function")
    definitions = (ast.FunctionDef, ast.AsyncFunctionDef)
    matches = [node for node in tree.body
               if isinstance(node, definitions) and node.name == scope]
    tables = [child for child in _python_scope_table(source).get_children()
              if child.get_name() == scope and child.get_type() == "function"]
    if (len(matches) != 1 or len(tables) != 1
            or tables[0].get_lineno() != matches[0].lineno):
        raise ValueError("scope must name one unambiguous top-level function")
    node, table = matches[0], tables[0]
    if getattr(node, "type_params", ()) or table.get_children():
        raise ValueError("scoped rename does not support nested or generic scopes")
    nested = (*definitions, ast.ClassDef, ast.Lambda, ast.ListComp, ast.SetComp,
              ast.DictComp, ast.GeneratorExp, getattr(ast, "TypeAlias", ()))
    parts = [part for statement in node.body for part in ast.walk(statement)]
    if any(isinstance(part, nested) for part in parts):
        raise ValueError("scoped rename does not support nested or generic scopes")
    for name in names:
        try:
            symbol = table.lookup(name)
        except KeyError as exc:
            raise ValueError("scope has no binding: " + name) from exc
        if (not symbol.is_local() or not symbol.is_assigned() or symbol.is_parameter()
                or symbol.is_imported() or symbol.is_global() or symbol.is_nonlocal()
                or symbol.is_free() or symbol.is_namespace()):
            raise ValueError("scope rename requires an ordinary assigned local: " + name)
    for part in parts:
        if ((isinstance(part, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar))
             and part.name in names)
                or (isinstance(part, ast.MatchMapping) and part.rest in names)
                or (isinstance(part, ast.AnnAssign) and any(
                    isinstance(child, ast.Name) and child.id in names
                    for child in ast.walk(part.annotation)))):
            raise ValueError("scope rename cannot rewrite this binding or annotation")
    lines = original.split("\n")
    # AST columns are UTF-8 byte offsets; tokenizer columns are characters.
    # Visit byte offsets in physical order so a long generated line is
    # encoded once and each UTF-8 prefix segment is decoded at most once.
    positions = sorted({(part.lineno, part.col_offset) for part in parts
                        if isinstance(part, ast.Name) and part.id in names})
    sites = set()
    previous_line = 0
    for line, offset in positions:
        if line != previous_line:
            encoded = lines[line - 1].encode("utf-8")
            previous_line, previous_offset, column = line, 0, 0
        column += len(encoded[previous_offset:offset].decode("utf-8"))
        sites.add((line, column))
        previous_offset = offset
    return sites


def _decode_mutation_source(source):
    """Reject encodings that would silently rewrite unedited source bytes."""
    import io
    import tokenize

    encoding, _ = tokenize.detect_encoding(io.BytesIO(source).readline)
    original = source.decode(encoding)
    try:
        round_trip = original.encode(encoding)
    except UnicodeError as exc:
        raise ValueError("mutation source encoding is not byte-round-trippable") from exc
    if round_trip != source:
        raise ValueError("mutation source encoding is not byte-round-trippable")
    return original, encoding


def rename_python_names(source, names, *, max_bytes=32 * 1024 * 1024, scope=None):
    """Rename explicit Python NAME tokens without rewriting strings or comments.

    Without scope, this is an explicit file-wide lexical mutation. With scope,
    select only ordinary assigned local names inside one unique top-level
    function; parameters, nested scopes and special binders are not rewritten.
    Dynamic strings and attributes are not renamed in scoped mode. Target
    collisions (even outside the selected function) and unmatched AST sites
    fail closed. Only LF and CRLF physical line endings are supported.
    Bare CR is rejected because tokenizer and AST line handling can differ.
    Source encodings must round-trip the original bytes without normalization.
    Both the source and candidate must compile without execution; invalid
    rename configurations are rejected before any relocation observation.
    This is not a general-purpose refactoring engine.
    """
    import io
    import keyword
    import tokenize

    _limit(max_bytes, "max_bytes")
    if not isinstance(source, bytes):
        raise TypeError("source must be bytes")
    if len(source) > max_bytes:
        raise ValueError("source exceeds max_bytes")
    if not isinstance(names, dict) or not names:
        raise ValueError("names must be a nonempty mapping")

    def identifier(name):
        return (isinstance(name, str) and len(name) <= 128 and name.isascii()
                and name.isidentifier() and not keyword.iskeyword(name)
                and not keyword.issoftkeyword(name))

    if any(not identifier(a) or not identifier(b) or a == b for a, b in names.items()):
        raise ValueError("expected distinct ASCII identifiers, not keywords")
    if len(set(names.values())) != len(names) or set(names) & set(names.values()):
        raise ValueError("overlapping or duplicate rename targets")

    try:
        tree = ast.parse(source)
        compile(tree, "<xprobe-rename-source>", "exec", dont_inherit=True)
    except SyntaxError as exc:
        raise ValueError("rename source does not compile") from exc
    original, encoding = _decode_mutation_source(source)
    # tokenize receives readline-delimited bytes, whereas ast.parse accepts
    # bare CR as a physical newline. A NAME just after bare CR can be missed
    # without making the edited source invalid. Reject before any edits.
    if "\r" in original.replace("\r\n", ""):
        raise ValueError("rename requires LF or CRLF source")
    selected = None if scope is None else _local_rename_sites(source, tree, original, names, scope)
    found = set()
    starts = [0]
    for line in original.split("\n")[:-1]:
        starts.append(starts[-1] + len(line) + 1)
    counts = dict.fromkeys(names, 0)
    targets = set(names.values())
    edits = []
    for token in tokenize.tokenize(io.BytesIO(source).readline):
        if token.type != tokenize.NAME:
            continue
        spelling = token.string
        normalized = unicodedata.normalize("NFKC", spelling)
        if normalized in targets:
            raise ValueError("rename target already appears in source")
        if selected is not None and token.start not in selected:
            continue
        if normalized in names and spelling not in names:
            raise ValueError("ambiguous normalized identifier")
        if spelling in names:
            if selected is not None:
                found.add(token.start)
            line, start = token.start
            end_line, end = token.end
            if line != end_line:
                raise ValueError("unexpected multiline identifier")
            edits.append((starts[line - 1] + start, starts[line - 1] + end, names[spelling]))
            counts[spelling] += 1
    if selected is not None and found != selected:
        raise ValueError("not all scoped AST name sites can be rewritten")
    if not all(counts.values()):
        raise ValueError("rename source identifier not found")
    if len(source) + sum((len(names[name]) - len(name)) * n for name, n in counts.items()) > max_bytes:
        raise ValueError("mutated source exceeds max_bytes")
    pieces = []
    cursor = 0
    for start, end, replacement in edits:
        pieces.extend((original[cursor:start], replacement))
        cursor = end
    pieces.append(original[cursor:])
    result = "".join(pieces).encode(encoding)
    if len(result) > max_bytes:
        raise ValueError("mutated source exceeds max_bytes")
    # AST parsing alone accepts some compiler-invalid names (e.g. an
    # assignment to __debug__) and unknown __future__ features.
    try:
        compile(result, "<xprobe-rename-candidate>", "exec", dont_inherit=True)
    except SyntaxError as exc:
        raise ValueError("rename candidate does not compile") from exc
    return result


def _delete_python_statements(source, definitions=None, imports=None):
    """Remove explicit unique top-level definitions and single-binding imports.

    Preserve physical line endings for diagnostic locations. Reject any edit
    that changes the remaining Python AST, including detached decorators,
    or promotes a remaining string to the module docstring.
    Both source and candidate must compile before observations, even if the
    caller's observer would not import the edited file.
    Source encodings must round-trip the original bytes without normalization.
    This is not scope-aware dead-code analysis.
    """
    import io

    for names, kind in ((definitions, "definition"), (imports, "import binding")):
        if names is not None and (
                not isinstance(names, (list, tuple)) or not names
                or any(not isinstance(name, str) or not name.isascii()
                       or not name.isidentifier() for name in names)
                or len(set(names)) != len(names)):
            raise ValueError("expected unique explicit Python " + kind + " names")
    try:
        tree = ast.parse(source)
        compile(tree, "<xprobe-deletion-source>", "exec", dont_inherit=True)
    except SyntaxError as exc:
        raise ValueError("deletion source does not compile") from exc
    try:
        original, encoding = _decode_mutation_source(source)
        lines = list(io.StringIO(original, newline=""))
        # Index only requested names in one pass, retaining declaration order
        # for validation and one match per statement even for repeated aliases.
        definition_sites = {name: [] for name in definitions or ()}
        import_sites = {name: [] for name in imports or ()}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name in definition_sites:
                    definition_sites[node.name].append(node)
            elif import_sites and isinstance(node, (ast.Import, ast.ImportFrom)):
                for name in {alias.asname or alias.name.split(".", 1)[0] for alias in node.names}:
                    if name in import_sites:
                        import_sites[name].append(node)
        removed = []
        for name, matches in definition_sites.items():
            if len(matches) != 1:
                raise ValueError("expected one top-level definition: " + name)
            removed.append(matches[0])
        for name, matches in import_sites.items():
            if (len(matches) != 1 or len(matches[0].names) != 1
                    or (isinstance(matches[0], ast.ImportFrom)
                        and matches[0].level == 0
                        and matches[0].module == "__future__")):
                raise ValueError("expected one top-level single-binding ordinary import: " + name)
            removed.append(matches[0])
        for node in removed:
            start = node.lineno
            if getattr(node, "decorator_list", ()):
                name = node.name
                start = min(decorator.lineno for decorator in node.decorator_list)
                while start and not lines[start - 1].startswith("@"):
                    start -= 1
                if not start:
                    raise ValueError("cannot locate definition decorator: " + name)
            for index in range(start - 1, node.end_lineno):
                line = lines[index]
                lines[index] = line[len(line.rstrip("\r\n")):]
        candidate = "".join(lines).encode(encoding)
        removed_sites = set(removed)
        expected = ast.Module(body=[node for node in tree.body if node not in removed_sites],
                              type_ignores=tree.type_ignores)
        candidate_tree = ast.parse(candidate)
        if ast.dump(candidate_tree) != ast.dump(expected):
            raise ValueError("deletion changes unrelated Python statements")
        # Removing the first statement can promote an unrelated string to
        # the module docstring without changing the remaining AST nodes.
        if ast.get_docstring(tree, clean=False) != ast.get_docstring(candidate_tree, clean=False):
            raise ValueError("deletion changes module docstring")
        compile(candidate_tree, "<xprobe-deletion-candidate>", "exec", dont_inherit=True)
        return candidate
    except SyntaxError as exc:
        raise ValueError("deletion candidate does not compile") from exc


def relocation_factor_cases(factor_ids, *, seed=0, combination_count=32, max_order=2):
    """Plan single-factor trials then reproducibly select declared combinations.

    Factor IDs name caller-defined, internally coordinated changes; no
    names, paths or dependencies are guessed. The caller composes each
    plan and invokes relocation_probe. Selection completeness is not a
    statement about execution or mutation effectiveness.
    """
    from hashlib import sha256
    from heapq import nsmallest
    from itertools import combinations
    from math import comb

    if (not isinstance(factor_ids, (list, tuple)) or not 1 <= len(factor_ids) <= 12
            or any(not isinstance(name, str)
                   or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) is None
                   for name in factor_ids)
            or len(set(factor_ids)) != len(factor_ids)):
        raise ValueError("expected 1..12 unique explicit factor IDs")
    if type(seed) is not int or not -(2**63) <= seed < 2**63:
        raise ValueError("expected signed 64-bit integer seed")
    if type(combination_count) is not int or not 0 <= combination_count <= 4095:
        raise ValueError("combination_count must be an integer in 0..4095")
    if type(max_order) is not int or not 1 <= max_order <= 12:
        raise ValueError("max_order must be an integer in 1..12")
    names = sorted(factor_ids)
    sizes = range(2, min(max_order, len(names)) + 1)
    combo_total = sum(comb(len(names), size) for size in sizes)
    def order(group):
        # Rank a stable serialization, not an interpreter-specific shuffle.
        encoded = json.dumps([seed, *group], separators=(",", ":")).encode("ascii")
        return sha256(encoded).digest(), group

    selected = []
    if combination_count:
        combos = (group for size in sizes for group in combinations(names, size))
        # Sparse selection needs only the best requested ranks, not a full
        # sorted catalog. For dense selection keep the faster full sort.
        # Both paths use exactly the same stable key (including tie-breaks).
        if combination_count <= combo_total // 8:
            selected = nsmallest(combination_count, combos, key=order)
        else:
            selected = sorted(combos, key=order)[:combination_count]
    cases = [(name,) for name in names] + selected
    return {"schema": "xprobe-relocation-factors/1", "seed": seed,
            "max_order": max_order, "combination_count": combination_count,
            "candidate_total": len(names) + combo_total,
            "selected_count": len(cases),
            "all_candidates_selected": len(selected) == combo_total,
            "cases": [{"id": "+".join(group), "factors": list(group)} for group in cases]}


def relocation_probe(root, files, *, observe, max_bytes=32 * 1024 * 1024,
                     python_renames=None, delete_files=None, python_deletions=None,
                     python_rename_scopes=None, python_import_deletions=None):
    """Compare observations of a declared file set at two physical placements.

    files maps original portable POSIX-relative file names to relocated names.
    Windows device names, invalid characters (including Unicode surrogates),
    trailing dot/space components,
    and inconsistent case spellings of shared directories are rejected on
    every host before either observation. Declared source paths cannot
    traverse symbolic links or Windows directory junctions below the root.
    observe(workspace, placements) receives a fresh temporary directory and
    original-name -> absolute staged Path mapping; return comparable bytes.
    A raised Exception denotes a failed execution. A baseline failure is not
    evidence of relocation failure. The caller owns process/env isolation,
    timeouts, exit-code checks and domain-specific output normalization.
    Optional python_renames maps declared original Python files to explicit
    old -> new NAME tokens. Optional python_rename_scopes selects one unique
    top-level function per listed rename file for ordinary local bindings only.
    Only the relocated snapshot is rewritten.
    For an isolated deletion trial, use an identity layout and explicit
    delete_files (original file names) and/or python_deletions (original
    Python file -> unique top-level def/class names) and/or
    python_import_deletions (original Python file -> unique top-level
    single-binding ordinary import names, identified by their local binding).
    Grouped imports, future imports, star imports and ambiguous bindings are
    not supported. The baseline includes all declared files; the candidate
    excludes the selected files and statements. Deleted files are absent
    from placements. Deletion uses
    xprobe-deletion/1 with candidate_sha256 and deletion_failed; a passing
    observation is evidence only for the declared observer, not proof that
    no other consumer depends on the removed code. Do not combine deletion
    with relocation or renaming; run separate trials to isolate causes.
    The mutation plan counts actual relative-path, byte and deletion changes
    in the prepared snapshot. Both placements and receipt metadata are fixed
    before the baseline observer runs. Snapshot digests bind sorted relative
    paths, permission modes and file-byte SHA-256 values, not temporary roots,
    observer output or post-execution state. Both file layouts are staged before
    observation; filesystem setup errors propagate without observing either.
    The baseline workspace is cleaned before candidate observation.
    A root-only relocation is not evidence of a
    relative-path or name change. candidate_attempted distinguishes a plan
    from an attempted candidate observation after a successful baseline.
    This is not a sandbox. Only trusted source trees/callables are supported.
    """
    return _relocation_probe(
        root, files, observe=observe, max_bytes=max_bytes,
        python_renames=python_renames, delete_files=delete_files,
        python_deletions=python_deletions, python_rename_scopes=python_rename_scopes,
        python_import_deletions=python_import_deletions)


def relocation_probe_batch(root, trials, *, observe, max_bytes=32 * 1024 * 1024):
    """Run declared trials with one observation per identical successful baseline.

    Each trial is a mapping of relocation_probe options, including files.
    The same deterministic baseline observer and unchanged baseline contract
    must apply throughout this call. Each trial may explicitly supply
    observe_candidate(workspace, placements) to exercise different declared
    candidate conditions while returning bytes under the same comparison
    contract. Otherwise observe is used for both stages. Observations must
    not depend on temporary paths, execution count, prior candidates, external
    mutable state or observation side effects. For independent baseline
    observations or different baseline observers, use relocation_probe.
    The cache is local to this invocation; no caller-supplied digest or previous
    run can authorize reuse. Read and validate current source files and stage
    both layouts for every trial, even on a reuse hit. Only successful baseline
    observations are reused, keyed by prepared input identity and declaration
    order. Candidate observers always execute separately in fresh workspaces.
    Each receipt adds baseline_reused to distinguish actual observations.
    Configuration/staging errors still propagate at the offending trial.
    """
    if not isinstance(trials, (list, tuple)) or not trials:
        raise ValueError("trials must be a nonempty list or tuple")
    if not callable(observe):
        raise TypeError("observe must be callable")
    _limit(max_bytes, "max_bytes")
    allowed = {"files", "python_renames", "delete_files", "python_deletions",
               "python_rename_scopes", "python_import_deletions", "observe_candidate"}
    if any(not isinstance(trial, dict) or "files" not in trial
           or trial.keys() - allowed for trial in trials):
        raise ValueError("trials must declare files and supported mutation options")
    if any("observe_candidate" in trial and not callable(trial["observe_candidate"])
           for trial in trials):
        raise TypeError("observe_candidate must be callable")
    baselines = {}
    return [_relocation_probe(root, observe=observe, max_bytes=max_bytes,
                              baseline_cache=baselines, **trial) for trial in trials]


def _relocation_probe(root, files, *, observe, max_bytes,
                      python_renames=None, delete_files=None, python_deletions=None,
                      python_rename_scopes=None, python_import_deletions=None,
                      baseline_cache=None, observe_candidate=None):
    import hashlib
    import tempfile

    _limit(max_bytes, "max_bytes")
    if not isinstance(files, dict) or not files:
        raise ValueError("files must be a nonempty original-to-relocated mapping")
    if not callable(observe):
        raise TypeError("observe must be callable")

    # A portable subset of POSIX-relative paths: Win32 device names and
    # trailing dot/space aliases are not ordinary filesystem destinations.
    devices = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
        prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³"
    }

    def parts(name):
        if not isinstance(name, str):
            raise ValueError("expected POSIX-relative file name")
        result = tuple(name.split("/"))
        if any(part in ("", ".", "..") for part in result):
            raise ValueError("expected POSIX-relative file name")
        for part in result:
            if (part.endswith((".", " "))
                    or any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF
                           or char in '<>:"\\|?*' for char in part)
                    or part.partition(".")[0].rstrip(" ").upper() in devices):
                raise ValueError("nonportable file placement")
        return result

    def validate_layout(names):
        seen = set()
        directories = {}
        for name in names:
            spelling = parts(name)
            # Canonical equivalents can alias even on case-sensitive APFS.
            # Keep the caller's spelling in paths; normalize only for comparison.
            key = tuple(unicodedata.normalize("NFD", unicodedata.normalize("NFD", part).casefold())
                        for part in spelling)
            if key in seen:
                raise ValueError("duplicate file placement")
            seen.add(key)
            for i in range(1, len(key)):
                prefix = key[:i]
                if directories.setdefault(prefix, spelling[:i]) != spelling[:i]:
                    raise ValueError("ambiguous directory spelling")
        if seen & directories.keys():
            raise ValueError("file placement conflicts with a directory")

    validate_layout(files)
    validate_layout(files.values())
    if python_rename_scopes is not None:
        if (not isinstance(python_rename_scopes, dict) or not python_rename_scopes
                or not isinstance(python_renames, dict)
                or any(name not in python_renames or not isinstance(scope, str)
                       or not scope.isidentifier()
                       for name, scope in python_rename_scopes.items())):
            raise ValueError("python_rename_scopes must select declared rename files and functions")
    deletion = any(value is not None for value in
                   (delete_files, python_deletions, python_import_deletions))
    deleted = ()
    if deletion:
        if python_renames is not None or any(name != target for name, target in files.items()):
            raise ValueError("deletion requires an identity layout without renames")
        if delete_files is not None:
            if (not isinstance(delete_files, (list, tuple)) or not delete_files
                    or any(not isinstance(name, str) or name not in files for name in delete_files)
                    or len(set(delete_files)) != len(delete_files)):
                raise ValueError("delete_files must name unique declared files")
            deleted = tuple(delete_files)
        for rules, label in ((python_deletions, "python_deletions"),
                             (python_import_deletions, "python_import_deletions")):
            if rules is not None:
                if not isinstance(rules, dict) or not rules:
                    raise ValueError(label + " must be a nonempty mapping")
                if any(name not in files or name in deleted or not name.endswith(".py")
                       or names is None for name, names in rules.items()):
                    raise ValueError("statement deletion requires a retained declared Python file and names")
        if len(deleted) == len(files):
            raise ValueError("deletion must retain at least one declared file")
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("root must be a directory")
    snapshots = {}
    remaining = max_bytes
    for name in files:
        source = root
        for part in parts(name):
            source = source / part
            if source.is_symlink() or source.is_junction():
                raise ValueError("symlink or junction in declared source path")
        if not source.is_file():
            raise ValueError("declared source is not a regular file: " + name)
        with source.open("rb") as stream:
            data = stream.read(remaining + 1)
        if len(data) > remaining:
            raise ValueError("declared source bytes exceed max_bytes")
        remaining -= len(data)
        snapshots[name] = (data, stat.S_IMODE(source.stat().st_mode))

    mutated = {name: value for name, value in snapshots.items() if name not in deleted}
    definitions = python_deletions or {}
    imports = python_import_deletions or {}
    for name in sorted(definitions.keys() | imports.keys()):
        data, mode = mutated[name]
        mutated[name] = (_delete_python_statements(data, definitions.get(name), imports.get(name)), mode)
    if python_renames is not None:
        if not isinstance(python_renames, dict) or not python_renames:
            raise ValueError("python_renames must be a nonempty mapping")
        for name in python_renames:
            if name not in snapshots or not name.endswith(".py"):
                raise ValueError("rename file must be a declared Python source")
        # Unchanged files and completed renames form a monotone lower bound
        # on candidate size. Do not retain more oversized results or process
        # further files after that bound exceeds the declared aggregate limit.
        # Unprocessed originals are deliberately excluded: later renames can
        # shrink them enough to offset earlier growth.
        remaining_mutated = max_bytes - sum(
            len(data) for name, (data, _) in mutated.items() if name not in python_renames)
        for name, names in python_renames.items():
            data, mode = snapshots[name]
            scope = (python_rename_scopes or {}).get(name)
            mutated[name] = (rename_python_names(data, names, max_bytes=max_bytes, scope=scope), mode)
            remaining_mutated -= len(mutated[name][0])
            if remaining_mutated < 0:
                raise ValueError("mutated files exceed max_bytes")

    def stage(workspace, layout, contents):
        placements = {}
        for name, destination in layout.items():
            target = workspace.joinpath(*parts(destination))
            target.parent.mkdir(parents=True, exist_ok=True)
            data, mode = contents[name]
            # Refuse filesystem-specific aliases rather than overwrite a
            # previously staged declaration (e.g. a Windows short name).
            with target.open("xb") as stream:
                stream.write(data)
            target.chmod(mode)
            placements[name] = target
        return placements

    def run(workspace, placements, observer):
        try:
            value = observer(workspace, placements)
        except Exception as exc:
            return None, type(exc).__name__
        if not isinstance(value, bytes):
            raise TypeError("observe must return bytes")
        return hashlib.sha256(value).hexdigest(), None

    mutation_plan = {
        "workspace_root_changed": True,
        "relative_paths_changed": sum(name != files[name] for name in mutated),
        "contents_changed": sum(mutated[name][0] != snapshots[name][0] for name in mutated),
        "files_removed": len(deleted),
    }
    candidate_layout = {name: target for name, target in files.items() if name in mutated}
    # Bind the prepared inputs separately from the observer's output. A stable
    # output alone does not establish that separate trials used the same bytes.
    source_hashes = {name: hashlib.sha256(data).hexdigest()
                     for name, (data, _) in snapshots.items()}

    def snapshot_digest(layout, contents):
        rows = []
        for name, target in sorted(layout.items(), key=lambda item: item[1]):
            data, mode = contents[name]
            digest = (source_hashes[name] if data is snapshots[name][0]
                      else hashlib.sha256(data).hexdigest())
            rows.append([target, mode, digest])
        encoded = json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        return hashlib.sha256(encoded).hexdigest()

    result = {"schema": "xprobe-relocation/1", "status": "baseline_failed",
              "files": len(files), "baseline_sha256": None,
              "relocated_sha256": None, "error_type": None,
              "mutation_plan": mutation_plan, "candidate_attempted": False,
              "baseline_snapshot_sha256": snapshot_digest({name: name for name in files}, snapshots),
              "candidate_snapshot_sha256": snapshot_digest(candidate_layout, mutated)}
    if deletion:
        result["schema"] = "xprobe-deletion/1"
        del result["relocated_sha256"]
        result.update(candidate_sha256=None, deleted_files=sorted(deleted),
                      deleted_definitions={name: sorted(names)
                                           for name, names in sorted(definitions.items())})
        if python_import_deletions is not None:
            result["deleted_imports"] = {name: sorted(names) for name, names in sorted(imports.items())}
    if python_renames is not None:
        result["renamed_files"] = len(python_renames)
        result["rename_rules"] = sum(len(names) for names in python_renames.values())
    if python_rename_scopes is not None:
        result["rename_scopes"] = dict(sorted(python_rename_scopes.items()))
    # Stage both placements before observation so filesystem-specific setup
    # errors cannot leave a successful baseline as apparent mutation evidence.
    # A staging error propagates; it is not an observer execution failure.
    prefix = "xprobe-deleted-" if deletion else "xprobe-relocated 日本語 "
    with tempfile.TemporaryDirectory(prefix=prefix) as directory:
        candidate_root = Path(directory)
        candidate_paths = stage(candidate_root, candidate_layout, mutated)
        with tempfile.TemporaryDirectory(prefix="xprobe-baseline-") as directory:
            baseline_root = Path(directory)
            baseline_paths = stage(baseline_root, {name: name for name in files}, snapshots)
            if baseline_cache is None:
                baseline, error = run(baseline_root, baseline_paths, observe)
            else:
                key = (result["baseline_snapshot_sha256"], tuple(baseline_paths))
                result["baseline_reused"] = key in baseline_cache
                if result["baseline_reused"]:
                    baseline, error = baseline_cache[key], None
                else:
                    baseline, error = run(baseline_root, baseline_paths, observe)
                    if error is None:
                        baseline_cache[key] = baseline
            result.update(baseline_sha256=baseline, error_type=error)
            if error is not None:
                return result
        # The baseline workspace has been cleaned before candidate observation.
        result["candidate_attempted"] = True
        candidate, error = run(candidate_root, candidate_paths,
                               observe if observe_candidate is None else observe_candidate)
    result["candidate_sha256" if deletion else "relocated_sha256"] = candidate
    result["error_type"] = error
    result["status"] = (("deletion_failed" if deletion else "relocated_failed") if error is not None else
                        "pass" if baseline == candidate else "output_changed")
    return result



def _limit(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(name + " must be a positive integer")


_SCAN_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "build", "dist", ".tox"}


def _scan_roots(roots, **limits):
    """One root or several as a list, after checking each positive-integer limit."""
    roots = [roots] if isinstance(roots, (str, os.PathLike)) else list(roots)
    for label, value in limits.items():
        _limit(value, label)
    return roots


def _scan_files(roots, tally, *, max_files, max_bytes, decode):
    """Yield ``(label, decode(bytes))`` per file under ``roots`` (vendored/build trees skipped).

    ``tally`` counts ``files``, ``skipped`` (unreadable, over ``max_bytes`` or refused by
    ``decode`` with ValueError) and sets ``truncated`` once ``max_files`` files were read.
    """
    for root in roots:
        base = Path(root)
        paths = [base] if base.is_file() else sorted(
            p for p in base.rglob("*") if p.is_file()
            and not any(part in _SCAN_SKIP for part in p.relative_to(base).parts))
        for path in paths:
            if tally["files"] == max_files:
                tally["truncated"] = True
                break
            label = path.name if base.is_file() else path.relative_to(base).as_posix()
            if len(roots) > 1:
                label = os.fspath(root).rstrip("/") + "/" + label
            try:
                with path.open("rb") as stream:
                    data = stream.read(max_bytes + 1)  # never load more than the cap
                if len(data) > max_bytes:
                    raise ValueError
                value = decode(data)
            except (OSError, ValueError):
                tally["skipped"] += 1
                continue
            tally["files"] += 1
            yield label, value


def _utf8_text(data):
    """UTF-8 text, refusing NUL in the first 4 KiB (binary) like every scanner here."""
    if b"\0" in data[:4096]:
        raise ValueError
    return data.decode("utf-8")


def _add_finding(report, row, label, number, max_findings):
    """Count ``row`` by kind; keep it with path/line/column until ``max_findings`` (then truncate)."""
    report["counts"][row["kind"]] = report["counts"].get(row["kind"], 0) + 1
    if len(report["findings"]) == max_findings:
        report["truncated"] = True
        return
    row = {"path": label, "line": number, "column": row.pop("start") + 1, **row}
    row.pop("end")
    report["findings"].append(row)


# Named regexes gathered from sibling repositories (Err-o-RoadRunner triage /
# junit_redact, gh_identity, browser-test-kit). Line-local: ^ and $ are a line.
_PRESETS = {
    'git-sha': (r'\b[0-9a-f]{40}\b', 'full lowercase Git commit SHA'),
    'sha256': (r'\b[0-9a-fA-F]{64}\b', 'SHA-256 hex digest'),
    'iso-timestamp': (r'\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?',
                      'ISO 8601 date-time'),
    'url': (r'''\b[A-Za-z][A-Za-z0-9+.-]*://[^\s<>"']+''', 'scheme://... URL'),
    'python-frame': (r'^  File "(?P<file>[^"]+)", line (?P<line>\d+)(?:, in (?P<func>.*))?$',
                     'Python traceback frame line'),
    'python-exception': (r'^(?:E\s+|\s*)(?P<exc>(?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Error|Exception|Warning|Exit|Interrupt|Group))'
                         r'(?::\s*(?P<msg>.*))?$',
                         'Python exception summary line, also after pytest\'s "E   " prefix'),
    'node-error': (r'^(?P<head>(?:[A-Za-z_]\w*(?:Error|Warning|Rejection)|Unhandled\s+rejection(?:\s+\([^)]+\))?))'
                   r'\s*:\s*(?P<rest>.*)$', 'Node/JS error headline'),
    'npm-error': (r'^npm ERR!\s+(?P<rest>.+)$', 'npm ERR! line'),
    'compiler-error': (r'^(?:fatal )?error(?:\[[A-Za-z0-9]+\])?:\s+(?P<rest>.+)$',
                       'lowercase compiler error line (gcc, rustc, dart, ...)'),
    'credential': (r'gh[pousr]_[A-Za-z0-9]{36,}|ghs_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{22,}'
                   r'|(?:AKIA|ASIA)[A-Z0-9]{16}|(?i:aws_secret_access_key)\s*[=:]\s*[\'"]?[A-Za-z0-9/+=]{40,}'
                   r'|Bearer\s+[A-Za-z0-9._-]{8,}|sk-[A-Za-z0-9]{20,}',
                   'GitHub/AWS/Bearer/sk- credential-like token'),
    'ci-path': (r'/home/runner/work/[^/\s]+/[^/\s]+|/Users/[^/\s<"\']+|/opt/hostedtoolcache/|/tmp/pytest-of-[^/\s]+/',
                'CI runner or user-home path'),
    'hex-address': (r'\b0x[0-9a-fA-F]{8,}\b', 'memory address'),
    'ansi': (r'\x1b\[[\x30-\x3f]*[\x20-\x2f]*[\x40-\x7e]|\x9b[\x30-\x3f]*[\x20-\x2f]*[\x40-\x7e]'
             r'|\x1b\][^\x07\x1b\n]*(?:\x07|\x1b\\)?|\x1b[@-Z\\-_]', 'terminal escape sequence'),
}
_ANSI = re.compile(_PRESETS['ansi'][0])
NORMALIZE_STEPS = ('ansi', 'nfkc', 'casefold', 'spaces', 'vs16', 'mojibake')
_INVISIBLE = '\ufe0e\ufe0f\u200d'  # VS15, VS16, ZWJ (escaped: keep the source cp1252-readable)


def pattern_presets():
    """Return {name: {'regex', 'about'}} for the built-in named patterns."""
    return {name: {'regex': regex, 'about': about} for name, (regex, about) in _PRESETS.items()}


def _steps(normalize):
    if isinstance(normalize, str):
        normalize = [normalize]
    steps = tuple(normalize or ())
    unknown = [s for s in steps if s not in NORMALIZE_STEPS]
    if unknown:
        raise ValueError('unknown normalize step(s): ' + ', '.join(map(str, unknown)))
    return steps


def decode_text(data):
    """Read common Japanese text encodings without caller configuration.

    Return text, encoding, source, status, warnings and candidate metadata.
    BOMs take precedence; supported HTML/XML declarations are useful hints.
    A broken declared reading can yield to a more readable finite candidate;
    strong mojibake evidence can also favor valid UTF-8 over a legacy hint.
    Undecodable bytes become visible ``\\xHH`` escapes, never disappear. This
    is a reading view, not proof of the original encoding or a format parser.
    Keep the original bytes when exact reconstruction matters.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data must be bytes-like")
    data = bytes(data)
    warnings = []

    def candidate(raw, encoding):
        try:
            text = raw.decode(encoding)
            partial = False
        except UnicodeDecodeError:
            text = raw.decode(encoding, errors="backslashreplace")
            partial = True
        roundtrip = not partial and text.encode(encoding) == raw
        return {"encoding": encoding, "text": text, "partial": partial,
                "roundtrip": roundtrip}

    def finish(chosen, source, candidates):
        if chosen["partial"]:
            warnings.append("undecodable bytes are shown as \\xHH escapes")
        if "\ufffd" in chosen["text"]:
            warnings.append("input already contains Unicode replacement characters")
        if not chosen["partial"] and not chosen["roundtrip"]:
            warnings.append("codec has noncanonical byte mappings; original bytes retained in source_hex")
        return {"text": chosen["text"], "encoding": chosen["encoding"],
                "source": source,
                "source_hex": data.hex(), "roundtrip": chosen["roundtrip"],
                "status": "partial" if chosen["partial"] or "\ufffd" in chosen["text"] else "decoded",
                "warnings": warnings,
                "candidates": [{k: v for k, v in item.items() if k != "text"}
                               for item in candidates]}

    def score(encoding, penalize_errors=True):
        view = data.decode(encoding, errors="replace")
        value = 0
        for char in view:
            if "\u3041" <= char <= "\u3096" or "\u30a1" <= char <= "\u30fa":
                value += 4
            elif "\u4e00" <= char <= "\u9fff":
                value += 2
            elif "\uff61" <= char <= "\uff9f":
                value += 1
            elif char == "\ufffd":
                value -= 8 if penalize_errors else 0
            elif unicodedata.category(char) in ("Co", "Cs"):
                value -= 12
            elif unicodedata.category(char) == "Cc" and char not in "\t\n\r":
                value -= 12
        return value

    def utf8_alternative(item):
        alternate = candidate(data, "utf-8")
        if alternate["partial"] or not any(ord(c) >= 128 for c in alternate["text"]):
            return None
        suspicious = any("\uff61" <= c <= "\uff9f" or
                         unicodedata.category(c) == "Co" for c in item["text"])
        old_count = max(1, sum(ord(c) >= 128 for c in item["text"]))
        new_count = max(1, sum(ord(c) >= 128 for c in alternate["text"]))
        better = score("utf-8") * old_count > score(item["encoding"]) * new_count
        return alternate if item["partial"] or (suspicious and better) else None

    # Four-byte BOMs must precede their two-byte prefixes.
    for bom, encoding in ((b"\xff\xfe\x00\x00", "utf-32-le"),
                          (b"\x00\x00\xfe\xff", "utf-32-be"),
                          (b"\xef\xbb\xbf", "utf-8"),
                          (b"\xff\xfe", "utf-16-le"),
                          (b"\xfe\xff", "utf-16-be")):
        if data.startswith(bom):
            item = candidate(data[len(bom):], encoding)
            return finish(item, "bom", [item])
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08",
                        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")) or b"\x00" in data:
        raise ValueError("binary/container data needs its own format parser")

    # Inspect only declaration-shaped tags, with a fixed sniffing budget.
    allowed = {"utf-8", "ascii", "cp932", "shift_jis", "euc_jp", "iso2022_jp", "cp1252"}
    for tag in re.finditer(br"<(?:meta\b|\?xml\b)[^>]{0,1024}>", data[:4096], re.I):
        match = re.search(br"(?:charset|encoding)\s*=\s*['\"]?\s*([A-Za-z0-9._-]+)",
                          tag.group(), re.I)
        if match is None:
            continue
        label = match.group(1).decode("ascii")
        try:
            encoding = codecs.lookup(label).name
        except LookupError:
            encoding = None
        if label.lower().replace("_", "-") in ("windows-31j", "ms932"):
            encoding = "cp932"
        if encoding not in allowed:
            warnings.append("unsupported encoding declaration: " + label)
            continue
        if encoding == "shift_jis":
            encoding = "cp932"
        item = candidate(data, encoding)
        alternate = utf8_alternative(item) if encoding != "utf-8" else None
        if alternate is not None:
            warnings.append("encoding declaration conflicts with a more plausible UTF-8 reading: " + label)
            return finish(alternate, "fallback", [item, alternate])
        candidates = [item]
        if item["partial"]:
            # Compare retained readable text, without letting invalid-byte
            # penalties alone outweigh a useful partial declared decoding.
            retained_score = max(0, score(encoding, penalize_errors=False))
            better = []
            for other in ("utf-8", "cp932", "euc_jp"):
                if other == encoding:
                    continue
                trial = candidate(data, other)
                trial["score"] = score(other)
                candidates.append(trial)
                if not trial["partial"] and trial["score"] > retained_score:
                    better.append(trial)
            if better:
                alternate = max(better, key=lambda trial: trial["score"])
                warnings.append("encoding declaration conflicts with a more readable candidate: " + label)
                return finish(alternate, "fallback", candidates)
        return finish(item, "declared", candidates)

    if any(escape in data for escape in (b"\x1b$B", b"\x1b$@", b"\x1b(J")):
        item = candidate(data, "iso2022_jp")
        alternate = utf8_alternative(item) if item["partial"] else None
        if alternate is not None:
            warnings.append("ISO-2022-JP escape hint conflicts with valid UTF-8; used UTF-8")
            return finish(alternate, "fallback", [item, alternate])
        return finish(item, "heuristic", [item])
    utf8 = candidate(data, "utf-8")
    if not utf8["partial"]:
        return finish(utf8, "heuristic", [utf8])

    # Keep largely valid UTF-8 readable even with one corrupt/truncated suffix.
    # This is evidence for a candidate, not a probability or a language verdict.
    preview = data.decode("utf-8", errors="replace")
    high_bytes = sum(byte >= 128 for byte in data)
    good_utf8 = sum(len(char.encode("utf-8")) for char in preview
                    if ord(char) >= 128 and char != "\ufffd")
    if good_utf8 >= 3 and good_utf8 * 4 >= high_bytes * 3:
        warnings.append("selected UTF-8 from predominantly valid multibyte sequences")
        return finish(utf8, "fallback", [utf8])

    candidates = [utf8, candidate(data, "cp932"), candidate(data, "euc_jp")]
    for item in candidates:
        item["score"] = score(item["encoding"])
    chosen = max(candidates, key=lambda item: item["score"])
    # With no positive language evidence, preserve ASCII and expose bad bytes.
    if chosen["score"] <= 0:
        chosen = utf8
    warnings.append("encoding selected heuristically; candidate scores are not probabilities")
    if sum(item["score"] == chosen["score"] for item in candidates) > 1:
        warnings.append("encoding candidates are tied; stable preference order was used")
    return finish(chosen, "fallback" if chosen["partial"] else "heuristic", candidates)


# Japanese mojibake candidates. These are reading heuristics, not language proofs.
_JP_HIRAGANA, _JP_KATAKANA, _JP_KANJI, _JP_HW_KATAKANA, _JP_ANY = (
    re.compile(r"[\u3040-\u309f]"), re.compile(r"[\u30a0-\u30ff]"),
    re.compile(r"[\u4e00-\u9fff]"), re.compile(r"[\uff65-\uff9f]"),
    re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff\uff65-\uff9f\u3000-\u303f\uff01-\uff5e]")
)
_CP1252_CHARS = r"\x80-\xff\u20ac\u201a\u0192\u201e\u2026\u2020\u2021\u02c6\u2030\u0160\u2039\u0152\u017d\u2018\u2019\u201c\u201d\u2022\u2013\u2014\u02dc\u2122\u0161\u203a\u0153\u017e\u0178"
_SJIS_LEAD = r"\u201a\u0192\u201e\u2026\u2020\u2021\u02c6\u2030\u0160\u2039\u0152\u017d\u2018\u2019\u201c\u201d\u2022\u2013\u2014\u02dc\u2122\u0161\u203a\u0153\u017e\u0178\x81-\x9f\xe0-\xea"
_SJIS_TRAIL = r"\x40-\x7e\x80-\xff"
_RE_CP932_1252 = re.compile(rf"[{_SJIS_LEAD}][{_SJIS_TRAIL}][{_SJIS_LEAD}{_SJIS_TRAIL}]*")
_RE_UTF8_1252 = re.compile(rf"[\xc2-\xf4][{_CP1252_CHARS}]+")
_RE_UTF8_CP932 = re.compile(r"(?:[\u7e3a\u7e5d\u7e67][\u4e00-\u9fff\u3000-\u303f\uff00-\uffef\u3040-\u30ff\u2460-\u24ff]+|譌[\x00-\xff]+|繧[\x00-\xff]+)+")
_CP1252_REV = {bytes([i]).decode("cp1252"): i for i in range(256)
               if i not in (0x81, 0x8d, 0x8f, 0x90, 0x9d)}


def _cp1252_compat_encode(text):
    """Accept either CP1252 glyphs or raw Latin-1/C1 byte spellings, strictly."""
    result = bytearray()
    for i, char in enumerate(text):
        value = _CP1252_REV.get(char, ord(char))
        if value > 255:
            raise UnicodeEncodeError("cp1252", text, i, i + 1, "not a byte spelling")
        result.append(value)
    return bytes(result)


def _classify_mojibake_hint(text):
    counts = [len(pattern.findall(text)) for pattern in
              (_JP_HIRAGANA, _JP_KATAKANA, _JP_KANJI, _JP_HW_KATAKANA)]
    return ("hiragana", "katakana", "kanji", "halfwidth_katakana")[counts.index(max(counts))]


def _mojibake_segments(chunk, source, target):
    """Yield reversible runs at both source-character and target-byte boundaries.

    A fixed-state incremental decoder visits each source character at most twice.
    Failed/pending units are left in the original text; no ignored bytes.
    """
    decoder = codecs.getincrementaldecoder(target)(errors="strict")
    run, start, end = [], 0, 0
    unit, raw, decoded = 0, bytearray(), []
    for i, char in enumerate(chunk):
        try:
            encoded = char.encode(source) if source == "cp932" else _cp1252_compat_encode(char)
        except UnicodeEncodeError:
            if run:
                yield start, end, "".join(run)
            run, raw, decoded = [], bytearray(), []
            decoder.reset()
            unit = i + 1
            continue
        for attempt in range(2):
            try:
                part = decoder.decode(encoded, final=False)
            except UnicodeDecodeError:
                retry = bool(raw) and attempt == 0
                if run:
                    yield start, end, "".join(run)
                run, raw, decoded = [], bytearray(), []
                decoder.reset()
                unit = i if retry else i + 1
                if retry:
                    continue
                break
            raw.extend(encoded)
            decoded.append(part)
            if not decoder.getstate()[0]:
                original, restored = chunk[unit:i + 1], "".join(decoded)
                valid = restored.encode(target) == raw
                if source == "cp932":
                    valid = valid and raw.decode(source) == original
                if target == "cp932" and restored != original:
                    valid = valid and any(0x80 <= _CP1252_REV.get(c, ord(c)) <= 0x9f
                                          for c in original)
                if target == "utf-8":
                    # Normal adjacent Japanese must not turn into Latin fragments.
                    valid = valid and all(ord(c) < 128 or _JP_ANY.fullmatch(c) or
                                          ord(c) >= 0x10000 for c in restored)
                    valid = valid and ("".join(c for c in original if ord(c) < 128) ==
                                       "".join(c for c in restored if ord(c) < 128))
                if valid:
                    if not run:
                        start = unit
                    run.append(restored)
                    end = i + 1
                else:
                    if run:
                        yield start, end, "".join(run)
                    run = []
                raw, decoded, unit = bytearray(), [], i + 1
            break
    if run:
        yield start, end, "".join(run)


def mojibake_text(text):
    """Return non-overlapping repair candidates and unresolved replacement chars.

    ``text`` and offsets retain the input; ``restored`` is a reading candidate.
    ``status=repaired`` means a byte-reversible conversion, not proof of intent.
    U+FFFD is kept with ``status=unrecoverable``. Unknown sequences stay untouched.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    findings, covered = [], set()
    # Prefer a valid UTF-8 interpretation over interpreting the same bytes as CP932.
    routes = ((_RE_UTF8_1252, "cp1252", "utf-8", "utf8_as_cp1252"),
              (_RE_UTF8_CP932, "cp932", "utf-8", "utf8_as_cp932"),
              (_RE_CP932_1252, "cp1252", "cp932", "cp932_as_cp1252"))
    for pattern, source, target, kind in routes:
        for match in pattern.finditer(text):
            chunk = match.group()
            for left, right, restored in _mojibake_segments(chunk, source, target):
                original = chunk[left:right]
                if restored == original or not _JP_ANY.search(restored):
                    continue
                if target == "cp932" and not any(
                        0x80 <= _CP1252_REV.get(c, ord(c)) <= 0x9f for c in original):
                    continue  # Latin words alone are ambiguous, e.g. "etude" with accents.
                start, end = match.start() + left, match.start() + right
                if any(i in covered for i in range(start, end)):
                    continue
                covered.update(range(start, end))
                findings.append({"kind": kind, "hint": _classify_mojibake_hint(restored),
                                 "start": start, "end": end, "text": original,
                                 "restored": restored, "status": "repaired", "roundtrip": True})
    # Within a recognized, partly repaired run, retain and identify strong
    # residual markers. Unknown text outside such runs is not called broken.
    unresolved_spans = set()
    for pattern, source, target, kind in routes:
        for match in pattern.finditer(text):
            if not any(i in covered for i in range(match.start(), match.end())):
                continue
            start = match.start()
            for end in range(start, match.end() + 1):
                if end == match.end() or end in covered:
                    if start < end and (text[start] in "ãäåæçèï縺繝繧" or
                                        any(0x80 <= ord(c) <= 0x9f for c in text[start:end])):
                        unresolved_spans.add((start, end))
                    start = end + 1
    retained = set()
    for start, end in sorted(unresolved_spans):
        if any(i in retained for i in range(start, end)):
            continue
        retained.update(range(start, end))
        original = text[start:end]
        findings.append({"kind": "unresolved_candidate", "hint": "uncertain",
                         "start": start, "end": end, "text": original,
                         "restored": original, "status": "unresolved", "roundtrip": False})
    for match in re.finditer(r"\ufffd+", text):
        findings.append({"kind": "replacement_char", "hint": "replacement",
                         "start": match.start(), "end": match.end(), "text": match.group(),
                         "restored": match.group(), "status": "unrecoverable", "roundtrip": False})
    return sorted(findings, key=lambda row: row["start"])


def restore_mojibake(text):
    """Return a readable view, repairing known spans and preserving all other text."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    result, last = [], 0
    for finding in mojibake_text(text):
        result.extend((text[last:finding["start"]], finding["restored"]))
        last = finding["end"]
    result.append(text[last:])
    return "".join(result)


def readable_text(data):
    """Decode bytes automatically, then repair known mojibake; retain the evidence."""
    report = decode_text(data)
    original = report["text"]
    report["decoded_text"] = original
    report["findings"] = mojibake_text(original)
    report["decoding_status"] = report["status"]
    unresolved = any(row["status"] in ("unresolved", "unrecoverable") for row in report["findings"])
    repaired = any(row["status"] == "repaired" for row in report["findings"])
    report["restoration_status"] = "partial" if unresolved else ("candidates_applied" if repaired else "unchanged")
    if unresolved:
        report["status"] = "partial"
        report["warnings"].append("unresolved mojibake candidates retained; see findings for original spans")
    parts, last = [], 0
    for finding in report["findings"]:
        parts.extend((original[last:finding["start"]], finding["restored"]))
        last = finding["end"]
    parts.append(original[last:])
    report["text"] = "".join(parts)
    if any(row["status"] == "repaired" for row in report["findings"]):
        report["warnings"].append("applied reversible mojibake candidates; decoded_text preserves the original view")
    return {"schema": "xprobe.readable-text.v1", **report}


def mojibake_scan(roots=(".",), *, max_files=5000, max_bytes=1_000_000, max_findings=1000):
    """Auto-decode text files, then report mojibake with decoding diagnostics."""
    roots = _scan_roots(roots, max_files=max_files, max_bytes=max_bytes, max_findings=max_findings)
    report = {"schema": "xprobe.mojibake.v1", "files": 0, "skipped": 0, "truncated": False,
              "counts": {}, "findings": [], "decodings": []}
    for label, decoding in _scan_files(roots, report, max_files=max_files, max_bytes=max_bytes, decode=decode_text):
        text = decoding.pop("text")
        report["decodings"].append({"path": label, **decoding})
        for number, line in enumerate(text.split("\n"), 1):
            for row in mojibake_text(line):
                _add_finding(report, row, label, number, max_findings)
    return report


def _combining(char):
    return unicodedata.combining(unicodedata.normalize('NFKC', char)[:1] or 'x')


def _normalized_line(line, steps):
    """(normalized text, [(orig_start, orig_end)] per normalized character)."""
    removed = set()
    if 'ansi' in steps:
        for match in _ANSI.finditer(line):
            removed.update(range(match.start(), match.end()))
    moji_spans = {}
    if 'mojibake' in steps:
        for row in mojibake_text(line):
            moji_spans[row['start']] = row
    out, spans, i, n = [], [], 0, len(line)
    while i < n:
        if i in removed:
            i += 1
            continue
        if i in moji_spans:
            f = moji_spans[i]
            restored = f['restored']
            if 'nfkc' in steps:
                restored = unicodedata.normalize('NFKC', restored)
            if 'casefold' in steps:
                restored = restored.casefold()
            for char in restored:
                if ('spaces' in steps and char.isspace()) or ('vs16' in steps and char in _INVISIBLE):
                    continue
                out.append(char)
                spans.append((f['start'], f['end']))
            i = f['end']
            continue
        j = i + 1
        if 'nfkc' in steps and line[i] not in '\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029':
            # Keep combining marks with their base, never with a preceding line separator.
            while j < n and j not in removed and _combining(line[j]):
                j += 1
        cluster = line[i:j]
        if 'nfkc' in steps:
            cluster = unicodedata.normalize('NFKC', cluster)
        if 'casefold' in steps:
            cluster = cluster.casefold()
        for char in cluster:
            if ('spaces' in steps and char.isspace()) or ('vs16' in steps and char in _INVISIBLE):
                continue
            out.append(char)
            spans.append((i, j))
        i = j
    return ''.join(out), spans


def normalize_text(text, normalize=NORMALIZE_STEPS):
    """Apply normalize steps line by line (newlines kept), as search sees the text."""
    steps = _steps(normalize)
    return '\n'.join(_normalized_line(line, steps)[0] for line in text.split('\n'))


_NORMALIZERS = ("nfc", "slash", "git", "camel_snake", "casefold")


def _camel_to_snake(text):
    chars = []
    for index, char in enumerate(text):
        if char == "_":
            chars.append("_")
            continue
        if char.isupper() and chars and chars[-1] != "_":
            previous = text[index - 1]
            nxt = text[index + 1] if index + 1 < len(text) else ""
            if previous.islower() or previous.isdigit() or (previous.isupper() and nxt.islower()):
                chars.append("_")
        chars.append(char)
    return "".join(chars)


def _apply_normalizers(text, enabled):
    if "nfc" in enabled:
        text = unicodedata.normalize("NFC", text)
    if "slash" in enabled:
        text = text.strip("/")
    if "git" in enabled:
        if text.casefold().endswith(".git"):
            text = text[:-4]
    if "camel_snake" in enabled:
        text = _camel_to_snake(text)
    if "casefold" in enabled:
        text = text.casefold()
    return text


def _canonical(text):
    return _apply_normalizers(text, set(_NORMALIZERS))


def _minimal_normalizations(names):
    wanted = _canonical(names[0])
    found = []
    width = len(_NORMALIZERS)
    for mask in range(1 << width):
        enabled = {name for bit, name in enumerate(_NORMALIZERS) if mask & (1 << bit)}
        matched = True
        for value in names:
            if _apply_normalizers(value, enabled) != wanted:
                matched = False
                break
        if matched:
            found.append([name for name in _NORMALIZERS if name in enabled])
    best = min(found, key=lambda item: (len(item), item))
    return list(best)


def identifier_collision_groups(names):
    """Report distinct identifiers sharing an explicit NFC/name-normalization key.

    NFC (not NFKC), outer slash removal, .git suffix removal, camel/snake and
    casefold are applied in that order. Return the smallest subset of these
    operations that maps every group member to the reported key. Identical
    input rows alone are not collisions; original names are retained and no
    survivor, equivalence, or rename is asserted. Input must be a list/tuple
    of nonempty strings; different caller namespaces must be supplied separately.
    """
    if isinstance(names, str) or not isinstance(names, (list, tuple)):
        raise ValueError("names must be a list")
    buckets = {}
    for name in names:
        if not isinstance(name, str) or not name:
            raise ValueError("names must be non-empty strings")
        buckets.setdefault(_canonical(name), []).append(name)
    groups = []
    for key in sorted(buckets):
        distinct = sorted(set(buckets[key]))
        if len(distinct) < 2:
            continue
        groups.append({
            "folded": False,
            "ids": distinct,
            "key": key,
            "normalizations": _minimal_normalizations(distinct),
        })
    return groups


def _pattern(pattern, regex, ignore_case, preset=None, steps=(), *, multiline=False):
    if preset is not None:
        if pattern is not None:
            raise ValueError("give a pattern or a preset, not both")
        if preset not in _PRESETS:
            raise ValueError("unknown preset: " + str(preset))
        pattern, regex = _PRESETS[preset][0], True
    if not isinstance(pattern, str) or not pattern:
        raise ValueError("pattern must be a non-empty string")
    if steps and not regex:
        pattern_steps = [s for s in steps if s != 'ansi']
        pattern = (_normalized_line(pattern, pattern_steps)[0] if multiline
                   else normalize_text(pattern, pattern_steps))
        if not pattern:
            raise ValueError("pattern is empty after normalization")
    return re.compile(pattern if regex else re.escape(pattern),
                      re.IGNORECASE if ignore_case else 0)


def _matches(text, compiled, steps=(), *, multiline=False):
    if multiline:
        from bisect import bisect_right
        # The same line boundaries as str.splitlines(); CRLF is one boundary.
        starts = [0, *(match.end() for match in re.finditer(r'\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]', text))]
    for number, line in enumerate([text] if multiline else text.splitlines(), 1):
        view, spans = _normalized_line(line, steps) if steps else (line, None)
        for match in compiled.finditer(view):
            start, end = match.span()
            if spans is None:
                left, right = start, end
            elif end > start:
                left, right = spans[start][0], spans[end - 1][1]
            else:
                left = right = spans[start][0] if start < len(spans) else len(line)
            row = {"line": number, "column": left + 1, "end_column": right + 1,
                   "match": line[left:right]}
            if steps:
                row["normalized"] = match.group()
            row["text"] = line
            if multiline:
                first, last = bisect_right(starts, left), bisect_right(starts, right)
                row.update(line=first, column=left - starts[first - 1] + 1,
                           end_line=last, end_column=right - starts[last - 1] + 1)
            yield row


def search_text(text, pattern=None, *, regex=False, ignore_case=False,
                max_matches=1000, normalize=(), preset=None, multiline=False):
    """Return non-overlapping matches with 1-based coordinates (line-local by default).

    end_column is exclusive. Literal search is the default. Empty patterns
    are rejected; regex syntax errors propagate as re.error. preset names a
    built-in regex (see pattern_presets) instead of pattern. normalize steps
    (ansi, nfkc, casefold, spaces, vs16, mojibake) search a normalized view of each line
    but report original coordinates and text; "normalized" holds the matched
    view. Literal patterns get the same steps; regexes are written for the view.

    multiline=True searches the whole string, including line separators. Each
    result then also has end_line, and text is the complete input. Coordinates
    refer to the original text; CRLF is one boundary, as in str.splitlines().
    The end position is exclusive, including zero-width matches and the position
    after a trailing newline. Normalization applies to the whole string in this
    mode, so spaces can remove newlines. Regex flags are unchanged: use inline
    (?m) / (?s) when line anchors / a dot matching newlines are wanted.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if type(multiline) is not bool:
        raise TypeError("multiline must be a bool")
    _limit(max_matches, "max_matches")
    steps = _steps(normalize)
    compiled = _pattern(pattern, regex, ignore_case, preset, steps, multiline=multiline)
    result = []
    for match in _matches(text, compiled, steps, multiline=multiline):
        result.append(match)
        if len(result) == max_matches:
            break
    return result


def _walk_files(root, directory_root, include_hidden, exclude_dirs, errors):
    """``root`` itself, or every file under it in sorted order without following symlinks.

    Hidden entries only with ``include_hidden``; directories matching ``exclude_dirs``
    by name or root-relative path are pruned; walk errors are appended to ``errors``.
    """
    if not directory_root:
        yield root
        return
    def onerror(error):
        errors.append({"path": str(error.filename), "reason": type(error).__name__})
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=onerror):
        dirs[:] = sorted(d for d in dirs if (include_hidden or not d.startswith("."))
                         and not (Path(directory) / d).is_symlink()
                         and not any(fnmatch.fnmatchcase(d, g) or fnmatch.fnmatchcase(
                             (Path(directory) / d).relative_to(root).as_posix(), g) for g in exclude_dirs))
        for name in sorted(files):
            if include_hidden or not name.startswith("."):
                yield Path(directory) / name


def search_files(root, pattern=None, *, regex=False, ignore_case=False,
                 include_hidden=False, max_bytes=1_000_000,
                 max_matches=1000, encoding=None, include=("*",),
                 exclude_dirs=(), normalize=(), preset=None):
    """Search a file or directory, returning matches, skipped files and errors.

    Sorted traversal; symlinks and special files are never deliberately read.
    Binary/NUL, oversized and undecodable files are reported as skipped.
    Read/walk errors are reported, not interpreted as no matches. No gitignore
    interpretation; hidden entries are excluded by default. Root path errors
    raise OSError. Ordinary concurrent filesystem changes are not isolated.
    normalize and preset behave as in search_text. With encoding omitted, the
    mojibake normalization step also auto-detects common text encodings. Other
    searches keep the UTF-8 default. Explicit encoding="auto" returns decoding
    diagnostics; an explicit codec retains strict decoding and skip behavior.
    """
    _limit(max_bytes, "max_bytes")
    _limit(max_matches, "max_matches")
    include, exclude_dirs = _globs(include), _globs(exclude_dirs)
    steps = _steps(normalize)
    compiled = _pattern(pattern, regex, ignore_case, preset, steps)
    encoding = encoding if encoding is not None else ("auto" if "mojibake" in steps else "utf-8")
    # Validate codec even when no files are encountered.
    if encoding != "auto":
        "".encode(encoding)
    root = Path(root)
    mode = root.lstat().st_mode
    if stat.S_ISLNK(mode) or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
        raise ValueError("root must be a regular file or directory, not a symlink")
    report = {"matches": [], "skipped": [], "errors": [], "truncated": False}
    if encoding == "auto":
        report["decodings"] = []

    def label(path):
        return path.relative_to(root).as_posix() if root.is_dir() else path.name

    for path in _walk_files(root, stat.S_ISDIR(mode), include_hidden, exclude_dirs, report["errors"]):
        name = label(path)
        if not any(fnmatch.fnmatchcase(name, g) or fnmatch.fnmatchcase(path.name, g)
                   for g in include):
            continue
        try:
            mode_now = path.lstat().st_mode
            if not stat.S_ISREG(mode_now):
                report["skipped"].append({"path": name, "reason": "non_regular"})
                continue
            with path.open("rb") as stream:
                data = stream.read(max_bytes + 1)
            if len(data) > max_bytes:
                reason = "too_large"
            elif encoding != "auto" and b"\x00" in data:
                reason = "binary"
            else:
                reason = None
            if reason:
                report["skipped"].append({"path": name, "reason": reason})
                continue
            try:
                if encoding == "auto":
                    decoding = decode_text(data)
                    text = decoding.pop("text")
                    report["decodings"].append({"path": name, **decoding})
                else:
                    text = data.decode(encoding)
            except UnicodeError:
                report["skipped"].append({"path": name, "reason": "decode_error"})
                continue
            except ValueError:
                report["skipped"].append({"path": name, "reason": "binary"})
                continue
            for match in _matches(text, compiled, steps):
                # Look one match ahead, so exactly max_matches is not truncated.
                if len(report["matches"]) == max_matches:
                    report["truncated"] = True
                    return report
                report["matches"].append({"path": name, **match})
        except OSError as error:
            report["errors"].append({"path": name, "reason": type(error).__name__})
    return report


def _scope_normalized_definition(node, table):
    """Normalize supported function bindings, not their external references."""
    from copy import deepcopy

    if table is None or not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    if getattr(node, "type_params", ()):
        return None
    # Do not guess at closures, special binders, annotation scopes or
    # assignment expressions (including the outer binding of a walrus in a
    # comprehension). These remain explicitly exact-only.
    unsupported = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda,
                   getattr(ast, "TypeAlias", ()), ast.AnnAssign, ast.NamedExpr, ast.Nonlocal)
    for statement in node.body:
        for part in ast.walk(statement):
            if (isinstance(part, unsupported)
                    or (isinstance(part, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar))
                        and part.name is not None)
                    or (isinstance(part, ast.MatchMapping) and part.rest is not None)):
                return None
            if isinstance(part, ast.comprehension):
                if any(not isinstance(item, (ast.Name, ast.Tuple, ast.List, ast.Starred, ast.Store))
                       for item in ast.walk(part.target)):
                    return None

    node = deepcopy(node)
    # A compiler table may include inlined comprehension locals on some
    # Python versions. Only ordinary function-local sites are rewritten in
    # the root frame; comprehension targets get their own frame.
    root_names = {symbol.get_name() for symbol in table.get_symbols()
                  if symbol.is_local() and not (symbol.is_global() or symbol.is_nonlocal()
                                                or symbol.is_imported() or symbol.is_namespace())}

    class Normalize(ast.NodeTransformer):
        def __init__(self):
            self.frames = [(root_names, {}, 0)]
            self.next_frame = 1

        def name(self, value):
            for allowed, names, identity in reversed(self.frames):
                if value in allowed:
                    return names.setdefault(value, f"<binding:{identity}:{len(names)}>")
            return value

        def visit_Name(self, part):
            part.id = self.name(part.id)
            return part

        def comprehension(self, part):
            # First iterable belongs to the surrounding scope. All targets,
            # filters, subsequent iterables and the result belong to the
            # comprehension scope, even when CPython inlines the bytecode.
            generators = part.generators
            generators[0].iter = self.visit(generators[0].iter)
            local = {item.id for gen in generators for item in ast.walk(gen.target)
                     if isinstance(item, ast.Name)}
            self.frames.append((local, {}, self.next_frame))
            self.next_frame += 1
            try:
                for index, gen in enumerate(generators):
                    if index:
                        gen.iter = self.visit(gen.iter)
                    gen.target = self.visit(gen.target)
                    gen.ifs = [self.visit(item) for item in gen.ifs]
                if isinstance(part, ast.DictComp):
                    part.key, part.value = self.visit(part.key), self.visit(part.value)
                else:
                    part.elt = self.visit(part.elt)
            finally:
                self.frames.pop()
            return part

        visit_ListComp = comprehension
        visit_SetComp = comprehension
        visit_DictComp = comprehension
        visit_GeneratorExp = comprehension

    normalizer = Normalize()
    node.name = "<definition>"
    args = node.args
    # Default expressions, decorators and annotations belong to an enclosing
    # scope, not the function body. Leave all of them unchanged.
    for arg in (*args.posonlyargs, *args.args, args.vararg, *args.kwonlyargs, args.kwarg):
        if arg is not None:
            arg.arg = normalizer.name(arg.arg)
    if (node.body and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)):
        node.body = node.body[1:]
    node.body = [normalizer.visit(part) for part in node.body]
    return node


def _definition_fingerprint(node, mode, table=None):
    """Return a digest and explicit normalization coverage; never execute source."""
    from hashlib import sha256

    kind = "exact"
    if mode == "renamed":
        normalized = _scope_normalized_definition(node, table)
        if normalized is None:
            kind = "exact_only"
        else:
            node, kind = normalized, "scope_normalized"
    return sha256(ast.dump(node, include_attributes=False).encode("utf-8")).hexdigest(), kind


def python_symbols(source, *, pattern="*", kinds=(), fingerprint=False, fingerprint_mode="exact",
                   binding_context=False):
    """Find Python definitions by shell-style name pattern, without importing.

    ``source`` is str or Python source bytes (encoding cookies/BOM supported).
    ``pattern`` is a glob or sequence of globs (OR); optional ``kinds`` narrows
    to class/function/async_function. Match short or lexical dotted names on
    every OS. Return classes, functions and async functions sorted by qualified
    name, then line. Nested/conditional definitions are included, but imports,
    inherited/dynamically attached members and lambdas are not. This is source
    discovery, not unittest/pytest collection. SyntaxError is left to the caller;
    parsing follows the running interpreter's grammar and is not a sandbox.
    With fingerprint=True, include a SHA-256 of the definition's AST (names,
    signature, decorators, docstrings and body; no source coordinates).
    Compare these only within the same Python AST grammar. The explicit
    fingerprint_mode="renamed" uses compiler-classified bindings in supported
    module-level functions and separate comprehension frames. External names,
    defaults, decorators and attributes are retained. Unsupported definitions
    are explicitly exact_only; fingerprints are review hints, not equivalence
    or deletion decisions. The fingerprint_kind field records coverage.
    With binding_context=True, include the enclosing lexical definition's
    source coordinates (0, 0 for module), whether this definition is in
    its direct body, and whether it has decorators. This is observation,
    not proof of execution order or actual runtime rebinding.
    """
    if type(binding_context) is not bool:
        raise TypeError("binding_context must be bool")
    if type(fingerprint) is not bool:
        raise TypeError("fingerprint must be bool")
    if fingerprint_mode not in ("exact", "renamed"):
        raise ValueError("unknown fingerprint mode")
    if not isinstance(source, (str, bytes)):
        raise TypeError("source must be str or bytes")
    patterns = _globs((pattern,) if isinstance(pattern, str) else pattern)
    kinds = _globs(kinds)
    if any(kind not in ("class", "function", "async_function") for kind in kinds):
        raise ValueError("unknown symbol kind")
    definitions = {ast.ClassDef: "class", ast.FunctionDef: "function",
                   ast.AsyncFunctionDef: "async_function"}
    rows = []
    tables = {}
    if fingerprint and fingerprint_mode == "renamed":
        for table in _python_scope_table(source).get_children():
            if table.get_type() == "function":
                tables.setdefault((table.get_name(), table.get_lineno()), []).append(table)
    pending = [(ast.parse(source), "", (0, 0), False)]
    while pending:
        node, scope, scope_site, direct = pending.pop()
        kind = definitions.get(type(node))
        if kind is not None:
            qualified = scope + node.name
            if (not kinds or kind in kinds) and any(
                    fnmatch.fnmatchcase(node.name, glob) or fnmatch.fnmatchcase(qualified, glob)
                    for glob in patterns):
                row = {"name": node.name, "qualname": qualified,
                       "kind": kind, "line": node.lineno}
                if binding_context:
                    row.update(scope_line=scope_site[0], scope_column=scope_site[1],
                               direct_body=direct, decorated=bool(node.decorator_list))
                if fingerprint:
                    matches = tables.get((node.name, node.lineno), ()) if not scope else ()
                    digest, coverage = _definition_fingerprint(
                        node, fingerprint_mode, matches[0] if len(matches) == 1 else None)
                    row["ast_sha256"] = digest
                    if fingerprint_mode == "renamed":
                        row["fingerprint_kind"] = coverage
                rows.append(row)
            scope = qualified + "."
            scope_site = (node.lineno, node.col_offset + 1)
        pending.extend((child, scope, scope_site, kind is not None or isinstance(node, ast.Module))
                       for child in ast.iter_child_nodes(node))
    return sorted(rows, key=lambda row: (row["qualname"], row["line"]))


def python_definition_collisions(source, *, pattern="*", kinds=()):
    """Repeated definition names within one physical lexical scope.

    Reuse python_symbols' observation; distinct definitions of enclosing
    scopes stay separate, even when their qualified names coincide.
    Return candidates, not runtime errors: conditional definitions,
    overloads, properties and global/nonlocal bindings require review.
    Direct undecorated candidates identify the simplest overwrite pattern.
    Assignments and imports are outside this definition-only inventory.
    """
    groups = {}
    for row in python_symbols(source, pattern=pattern, kinds=kinds, binding_context=True):
        key = (row["scope_line"], row["scope_column"], row["qualname"])
        groups.setdefault(key, []).append(row)
    return [{"qualname": name, "scope_line": line, "scope_column": column,
             "direct_undecorated": all(row["direct_body"] and not row["decorated"] for row in rows),
             "definitions": rows}
            for (line, column, name), rows in sorted(groups.items()) if len(rows) > 1]


def _import_names(names):
    names = _globs((names,) if isinstance(names, str) else names)
    if not names or any(not all(part.isidentifier() for part in name.split(".")) for name in names):
        raise ValueError("expected non-empty absolute dotted import names")
    return tuple(dict.fromkeys(names))


def _python_dotted_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _python_dotted_name(node.value)
        return base + "." + node.attr if base else ""
    return ""


def _python_import_calls(source, tree):
    """Resolve stable imports in ordinary compiler-classified lexical scopes."""
    import sys

    module = _python_scope_table(source)
    parents, imports, calls, wildcards = {module: None}, {}, [], set()
    eager_annotations = sys.version_info < (3, 14)
    if eager_annotations and any(
            isinstance(node, ast.ImportFrom) and node.module == "__future__"
            and any(alias.name == "annotations" for alias in node.names) for node in tree.body):
        # Relative imports of a module called __future__ are not necessarily
        # compiler directives. Older interpreters also differ in their handling
        # of these imports; use this interpreter's actual compiler flag.
        import __future__
        flags = compile(tree, "<xprobe-import-resolution>", "exec", dont_inherit=True).co_flags
        eager_annotations = not bool(flags & __future__.annotations.compiler_flag)

    def private_name(name, context):
        if context and name.startswith("__") and not name.endswith("__"):
            context = context.lstrip("_")
            if context:
                return "_" + context + name
        return name

    def owner(scope, name, in_comprehension):
        try:
            symbol = scope.lookup(name)
        except KeyError:
            return None
        if scope is module or symbol.is_global():
            return module
        if symbol.is_local() and not (in_comprehension and scope.get_type() == "class"):
            return scope
        parent = parents[scope]
        while parent is not None:
            # Methods and comprehensions do not close over class namespaces.
            if parent.get_type() != "class":
                try:
                    if parent.lookup(name).is_local():
                        return parent
                except KeyError:
                    pass
            parent = parents[parent]
        return None

    class Visitor(ast.NodeVisitor):
        scope = module
        shadowed = frozenset()
        in_comprehension = False
        private = ""
        suppress_calls = False

        def enter(self, node, name, body, kind="function"):
            synthetic = (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
            # Python 3.15 brackets compiler-generated names; declared names stay exact.
            names = (name, "<" + name + ">") if isinstance(node, synthetic) else (name,)
            candidates = [child for child in self.scope.get_children()
                          if child not in parents and child.get_name() in names
                          and child.get_lineno() == node.lineno and child.get_type() == kind]
            if not candidates:
                raise ValueError(f"unsupported import-resolution scope: {name}:{node.lineno}")
            previous = self.scope
            self.scope = candidates[0]
            parents[self.scope] = previous
            for part in body:
                self.visit(part)
            self.scope = previous

        def visit_Import(self, node):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                target = alias.name if alias.asname else name
                imports.setdefault(self.scope, {}).setdefault(private_name(name, self.private), set()).add(target)

        def visit_ImportFrom(self, node):
            for alias in node.names:
                if alias.name == "*":
                    wildcards.add(self.scope)
                    continue
                name = alias.asname or alias.name
                target = (node.module + "." + alias.name
                          if not node.level and node.module else None)
                imports.setdefault(self.scope, {}).setdefault(private_name(name, self.private), set()).add(target)

        def visit_Call(self, node):
            if not self.suppress_calls:
                calls.append((node, self.scope, self.shadowed, self.in_comprehension, self.private))
            self.generic_visit(node)

        def annotation(self, node):
            if eager_annotations and node is not None:
                previous = self.suppress_calls
                self.suppress_calls = True
                self.visit(node)
                self.suppress_calls = previous

        def visit_FunctionDef(self, node):
            for part in (*node.args.defaults, *node.args.kw_defaults):
                if part is not None:
                    self.visit(part)
            args = node.args
            for arg in (*args.posonlyargs, *args.args, args.vararg, *args.kwonlyargs, args.kwarg):
                if arg is not None:
                    self.annotation(arg.annotation)
            self.annotation(node.returns)
            for decorator in node.decorator_list:
                self.visit(decorator)
            self.enter(node, node.name, node.body)

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ClassDef(self, node):
            for part in (*node.bases, *node.keywords, *node.decorator_list):
                self.visit(part)
            previous = self.private
            self.private = node.name
            self.enter(node, node.name, node.body, "class")
            self.private = previous

        def visit_Lambda(self, node):
            for part in (*node.args.defaults, *node.args.kw_defaults):
                if part is not None:
                    self.visit(part)
            self.enter(node, "lambda", (node.body,))

        def comprehension(self, node, name, values):
            first, *rest = node.generators
            self.visit(first.iter)
            body = [first.target, *first.ifs, *rest, *values]
            previous = self.shadowed, self.in_comprehension
            self.shadowed = self.shadowed | {
                private_name(target.id, self.private)
                for generator in node.generators for target in ast.walk(generator.target)
                if isinstance(target, ast.Name) and isinstance(target.ctx, ast.Store)
            }
            self.in_comprehension = True
            if name == "genexpr" or any(child.get_name() in (name, "<" + name + ">")
                                       and child.get_lineno() == node.lineno
                                       for child in self.scope.get_children()):
                self.enter(node, name, body)
            else:
                # Python 3.12+ inlines ordinary comprehensions in the compiler table.
                for part in body:
                    self.visit(part)
            self.shadowed, self.in_comprehension = previous

        def visit_ListComp(self, node):
            self.comprehension(node, "listcomp", (node.elt,))

        def visit_SetComp(self, node):
            self.comprehension(node, "setcomp", (node.elt,))

        def visit_DictComp(self, node):
            # The compiler symbol table visits the value before the key.
            # Match that order when consuming same-line anonymous scopes.
            self.comprehension(node, "dictcomp", (node.value, node.key))

        def visit_GeneratorExp(self, node):
            self.comprehension(node, "genexpr", (node.elt,))

        def visit_AnnAssign(self, node):
            self.visit(node.target)
            self.annotation(node.annotation)
            if node.value is not None:
                self.visit(node.value)

        def visit_TypeAlias(self, node):
            raise ValueError("type-alias scopes are not supported by import resolution")

    Visitor().visit(tree)
    rebound = {(owner(scope, symbol.get_name(), False), symbol.get_name())
               for scope in parents if scope is not module for symbol in scope.get_symbols()
               if (symbol.is_declared_global() or symbol.is_nonlocal())
               and (symbol.is_assigned() or symbol.is_imported() or symbol.is_namespace())}
    result = {}
    for node, scope, shadowed, in_comprehension, context in calls:
        spelling = _python_dotted_name(node.func)
        name, _, suffix = spelling.partition(".")
        name = private_name(name, context)
        if name in shadowed:
            continue
        binding = owner(scope, name, in_comprehension)
        if binding is None or binding in wildcards or (binding, name) in rebound:
            continue
        try:
            symbol = binding.lookup(name)
        except KeyError:
            continue
        targets = imports.get(binding, {}).get(name, ())
        if (not symbol.is_imported() or symbol.is_assigned() or symbol.is_parameter()
                or symbol.is_namespace() or len(targets) != 1 or None in targets):
            continue
        suffix = ".".join(private_name(part, context) for part in suffix.split("."))
        result[node] = next(iter(targets)) + ("." + suffix if suffix else "")
    return result


def _python_call_context(tree):
    """Annotate existing AST call sites; no binding, execution or purity inference."""
    nodes = list(ast.walk(tree))
    parents = {child: parent for parent in nodes for child in ast.iter_child_nodes(parent)}
    # Parsed statement nodes have one parent; index body edges once instead
    # of scanning the same statement lists for each selected call.
    body_children = {child for parent in nodes
                     if isinstance(body := getattr(parent, "body", None), list)
                     for child in body}
    definitions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    comprehensions = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)

    def location(node):
        return {"line": node.lineno, "column": node.col_offset + 1}

    def frame(node):
        loops, guarded, scope = [], False, None
        child, previous = node, None
        while (parent := parents.get(child)) is not None:
            if ((isinstance(parent, definitions) and child in body_children)
                    or (isinstance(parent, ast.Lambda) and child is parent.body)):
                scope = parent
                break
            if ((isinstance(parent, (ast.For, ast.AsyncFor))
                    and (child in body_children or child is parent.target))
                    or (isinstance(parent, ast.While) and (child in body_children or child is parent.test))):
                loops.append({"kind": type(parent).__name__, **location(parent)})
            if isinstance(parent, (ast.Try, ast.TryStar)) and child in body_children and parent.handlers:
                guarded = True
            if isinstance(parent, comprehensions):
                # The first iterable is evaluated once. The result, filters and
                # subsequent generators are lexical repeated regions.
                first = parent.generators[0]
                if child is not first or previous is not first.iter:
                    loops.append({"kind": type(parent).__name__, **location(parent)})
            previous, child = child, parent
        return scope, loops, guarded

    # Index direct lexical argument uses in repeated regions once. A Name
    # passed as an argument is not proof the callee invokes that function;
    # this index intentionally does not infer bindings, aliases or reachability.
    calls, argument_sites = {}, {}
    site_limit = 32  # bounded per-call context; keep the observed lexical count
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        scope, loops, guarded = frame(node)
        calls[node] = (scope, loops, guarded)
        if not loops:
            continue
        names = {value.id for value in (*node.args, *(kw.value for kw in node.keywords))
                 if isinstance(value, ast.Name)}
        for name in names:
            candidate = {"call": _python_dotted_name(node.func), **location(node), "loops": loops}
            argument_sites.setdefault((scope, name), []).append(candidate)

    # Multiple selected calls in the same nested function share this observation.
    ordered_argument_sites = {}

    def observe(node):
        scope, loops, guarded = calls[node]
        # Only a directly nested function definition in its enclosing function
        # can be considered here. Same-spelling argument use is reported
        # explicitly as lexical, never as a resolved callback call.
        outer = parents.get(scope)
        sites, site_count = [], 0
        if (isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef))
                and isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef))
                and scope in body_children):
            key = (outer, scope.name)
            if key not in ordered_argument_sites:
                raw = argument_sites.get(key, ())
                ordered_argument_sites[key] = (
                    sorted(raw, key=lambda row: (row["line"], row["column"], row["call"]))[:site_limit],
                    len(raw),
                )
            sites, site_count = ordered_argument_sites[key]
        parent = parents.get(node)
        if isinstance(parent, ast.Await):
            parent = parents.get(parent)
        return {
            "discarded_result": isinstance(parent, ast.Expr),
            "try_body_with_handler": guarded,
            "scope": None if scope is None else {
                "kind": type(scope).__name__, "name": getattr(scope, "name", "<lambda>"),
                **location(scope),
            },
            "lexical_loops": loops,
            "lexical_function_argument_sites": sites.copy(),
            "lexical_function_argument_site_count": site_count,
        }

    return observe


def python_call_references(source, *, names, argument_patterns=(), resolve_imports=False,
                           include_context=False):
    """Find explicitly named Python calls and selected argument string constants.

    Names are exact lexical dotted spellings, not resolved bindings. Optional
    globs select constants inside argument expressions, including nested path
    construction. Report only matching constants, not entire expressions.
    A match is a review candidate, not proof of a resolved path or duplicate
    behavior. With resolve_imports=True, select canonical imported names and
    resolve unambiguous imports through ordinary lexical scopes. Parameters,
    assignment/declarations (including global/nonlocal writes), conflicting imports and
    wildcard imports are not resolved.
    Calls in annotations are excluded; unsupported compiler scopes raise
    ValueError. Import timing, object mutation, computed callables and paths
    are not inferred. No source is imported or executed.
    With include_context=True, annotate selected sites with directly discarded
    expression-statement result (including an awaited call), try-body handler,
    enclosing lexical loops and same-spelling nested function argument sites
    in outer loops. At most 32 sites are returned per call with the total
    lexical site count, not a runtime count. These are review clues only:
    passing a name is not proof of invoking the function, a loop does not
    prove repetition, and ignored results may be intentional validation or
    effects. No argument values, purity, costs or equal runtime inputs inferred.
    """
    names = _import_names(names)
    patterns = _globs(argument_patterns)
    if not isinstance(source, (str, bytes)):
        raise TypeError("source must be str or bytes")
    if type(resolve_imports) is not bool:
        raise TypeError("resolve_imports must be bool")
    if type(include_context) is not bool:
        raise TypeError("include_context must be bool")
    tree = ast.parse(source)
    resolved = _python_import_calls(source, tree) if resolve_imports else None
    observe = _python_call_context(tree) if include_context else None
    rows = []
    for node in resolved if resolved is not None else ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        spelling = _python_dotted_name(node.func)
        name = resolved[node] if resolved is not None else spelling
        if name not in names:
            continue
        literals = sorted({
            part.value
            for arg in (*node.args, *(kw.value for kw in node.keywords))
            for part in ast.walk(arg)
            if isinstance(part, ast.Constant) and isinstance(part.value, str)
            and any(fnmatch.fnmatchcase(part.value, pattern) for pattern in patterns)
        }) if patterns else []
        if patterns and not literals:
            continue
        row = {"name": name, "kind": "call", "line": node.lineno,
               "column": node.col_offset + 1, "matched_literals": literals}
        if resolve_imports:
            row["spelling"] = spelling
        if observe is not None:
            row["context"] = observe(node)
        rows.append(row)
    return sorted(rows, key=lambda row: (row["line"], row["column"], row["name"]))


def python_import_references(source, *, names, python_code_calls=()):
    """Locate explicit references to caller-selected absolute Python import names.

    Match full dotted names or their descendants, never arbitrary substrings.
    Includes import/from statements, literal importlib.import_module/__import__
    calls and literal sys.modules writes/setdefault. A from-member may be an
    attribute rather than a module. Relative imports, computed names, aliases
    of the import functions are not resolved. For explicitly selected Python
    launch callables, inspect a literal first '-c' argument and its following
    literal code. Other strings are not programs. Nonliteral code in such a
    call is incomplete (ValueError); syntax errors also remain visible.
    This is a static candidate inventory, not an import resolver or proof of
    reachability. Source is never executed; line numbers are one-based.
    """
    names = _import_names(names)
    python_code_calls = _globs((python_code_calls,) if isinstance(python_code_calls, str) else python_code_calls)
    if python_code_calls:
        python_code_calls = _import_names(python_code_calls)
    if not isinstance(source, (str, bytes)):
        raise TypeError("source must be str or bytes")
    rows = []

    def matches(name):
        return isinstance(name, str) and any(name == old or name.startswith(old + ".") for old in names)

    def add(node, name, kind):
        if matches(name):
            rows.append({"name": name, "kind": kind, "line": node.lineno})

    def literal(node):
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None

    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add(node, alias.name, "import")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if matches(node.module):
                add(node, node.module, "from")
            else:
                for alias in node.names:
                    add(node, node.module + "." + alias.name, "from_member")
        elif isinstance(node, ast.Call):
            func = _python_dotted_name(node.func)
            if func in python_code_calls and node.args and literal(node.args[0]) == "-c":
                code = literal(node.args[1]) if len(node.args) > 1 else None
                if code is None:
                    raise ValueError("nonliteral Python command code")
                # Scan only this explicit program, never arbitrary strings or nested launchers.
                for row in python_import_references(code, names=names):
                    rows.append({"name": row["name"], "kind": "embedded_" + row["kind"],
                                 "line": node.lineno, "code_line": row["line"]})
            value = node.args[0] if node.args else next(
                (kw.value for kw in node.keywords if kw.arg == "name"), None)
            if func == "importlib.import_module":
                add(node, literal(value), "dynamic")
            elif func == "__import__":
                level = node.args[4] if len(node.args) > 4 else next(
                    (kw.value for kw in node.keywords if kw.arg == "level"), None)
                if level is None or (isinstance(level, ast.Constant) and level.value == 0):
                    add(node, literal(value), "dynamic")
            elif func == "sys.modules.setdefault" and node.args:
                add(node, literal(node.args[0]), "module_registry")
        elif (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)
              and _python_dotted_name(node.value) == "sys.modules"):
            add(node, literal(node.slice), "module_registry")
    return sorted(rows, key=lambda row: (row["line"], row["name"], row["kind"]))


def boundary_cases(kind="text"):
    """Return fresh named input values; no target function is inferred.

    These are test inputs, not assertions that every target must reject them.
    """
    if kind == "text":
        values = [("empty", ""), ("space", " "), ("newline", "\n"),
                  ("nul", "\x00"), ("unicode", "日本語🙂"),
                  ("long", "x" * 4096)]
    elif kind == "number":
        values = [("negative", -1), ("zero", 0), ("positive", 1),
                  ("large", 2 ** 63), ("none", None), ("wrong_type", "1")]
    else:
        raise ValueError("kind must be text or number")
    return [{"name": name, "value": value} for name, value in values]


def run_cases(function, cases):
    """Call function(value) and check explicit per-case expectations.

    Each case needs name/value and exactly one of expected or raises (an
    Exception subclass). Validate the full case list before any execution.
    Return raw observed values for Python callers. Unexpected Exception is
    recorded; KeyboardInterrupt/SystemExit propagate. No subprocess/shell,
    isolation, timeout or automatic target discovery.
    """
    if not callable(function):
        raise TypeError("function must be callable")
    cases = list(cases)
    names = set()
    for case in cases:
        if not isinstance(case, dict) or not {"name", "value"} <= case.keys():
            raise ValueError("case needs name and value")
        name = case["name"]
        if not isinstance(name, str) or not name or name in names:
            raise ValueError("case names must be non-empty and unique")
        names.add(name)
        if ("expected" in case) == ("raises" in case):
            raise ValueError("case needs exactly one of expected or raises")
        error_type = case.get("raises")
        if "raises" in case and not (isinstance(error_type, type) and
                                      issubclass(error_type, Exception)):
            raise ValueError("raises must be an Exception subclass")
    results = []
    for case in cases:
        result = {"name": case["name"], "passed": False, "value": None,
                  "error_type": None}
        try:
            value = function(case["value"])
        except Exception as error:
            result["error_type"] = type(error).__name__
            result["passed"] = ("raises" in case and
                                isinstance(error, case["raises"]))
        else:
            result["value"] = value
            if "expected" in case:
                result["passed"] = bool(value == case["expected"])
        results.append(result)
    return {"passed": all(r["passed"] for r in results), "results": results}


def timed_call(call):
    """Return (result, elapsed_ns) for exactly one untraced synchronous call.

    The caller supplies the workload, order, validation and missingness policy.
    Exceptions propagate; there is no retry, allocation trace or aggregation.
    """
    import time, tracemalloc

    if tracemalloc.is_tracing():
        raise RuntimeError("timing requires inactive tracemalloc")
    start = time.perf_counter_ns()
    result = call()
    elapsed = time.perf_counter_ns() - start
    if tracemalloc.is_tracing():
        raise RuntimeError("workload started tracemalloc during timing")
    return result, elapsed



def _benchmark_methods(methods):
    if (not isinstance(methods, (list, tuple)) or not methods
            or any(type(name) is not str or not name.strip() for name in methods)
            or len(set(methods)) != len(methods)):
        raise ValueError("methods must be a nonempty sequence of distinct nonblank names")
    return tuple(methods)


def planned_order(methods, turn):
    """Cycle permutations in declaration order without materializing them."""
    from math import factorial

    pool = list(_benchmark_methods(methods))
    if type(turn) is not int or turn < 0:
        raise ValueError("turn must be a nonnegative integer")
    block = factorial(len(pool))
    index = turn % block
    order = []
    while pool:
        block //= len(pool)
        position, index = divmod(index, block)
        order.append(pool.pop(position))
    return tuple(order)


def measure_sample(sample_id, order, calls):
    """Measure each declared callable once, retaining raw order and durations.

    Inputs, isolation, semantic comparison and paired statistics belong to the
    caller. Errors propagate; no retries, hidden warm-up or imputed timings.
    """
    from collections.abc import Mapping

    if type(sample_id) is not str or not sample_id.strip():
        raise ValueError("sample ID must be nonblank text")
    order = _benchmark_methods(order)
    if (not isinstance(calls, Mapping) or set(order) != set(calls)
            or any(not callable(calls[name]) for name in order)):
        raise ValueError("order must contain each declared callable exactly once")
    results, durations = {}, {}
    for method in order:
        results[method], durations[method] = timed_call(calls[method])
    return {"id": sample_id, "order": list(order), "ns": durations}, results


def resource_probe(call, *, check, input_bytes, max_peak_bytes, timing_repeats=0):
    """Measure an explicit in-process workload and check its result and peak.

    Prepare inputs/caches before calling. A call must finish the work and must
    not change tracing state; check(result) returns bool outside measurement.
    Timings are separate untraced calls (caller controls repeatability/warmth).
    No RSS, isolation, timeout, hard memory cap, ratio or implicit output size.
    """
    import tracemalloc

    if not callable(call) or not callable(check):
        raise TypeError("call and check must be callable")
    for name, value in (("input_bytes", input_bytes), ("max_peak_bytes", max_peak_bytes)):
        if type(value) is not int or value < 0:
            raise ValueError(name + " must be a nonnegative integer")
    if type(timing_repeats) is not int or not 0 <= timing_repeats <= 100:
        raise ValueError("timing_repeats must be an integer in 0..100")
    if tracemalloc.is_tracing():
        raise RuntimeError("resource_probe requires inactive tracemalloc")

    def checked(result):
        passed = check(result)
        if type(passed) is not bool:
            raise TypeError("check must return bool")
        return passed

    tracemalloc.start()
    try:
        result = call()
        if not tracemalloc.is_tracing():
            raise RuntimeError("workload stopped tracemalloc")
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    semantic_passed = checked(result)
    del result

    wall_ns = []
    for _ in range(timing_repeats):
        result, elapsed = timed_call(call)
        wall_ns.append(elapsed)
        semantic_passed = checked(result) and semantic_passed
        del result
    budget_passed = peak <= max_peak_bytes
    return {"schema": "xprobe.resource-probe/1", "input_bytes": input_bytes,
            "tracemalloc_peak_bytes": peak, "max_peak_bytes": max_peak_bytes,
            "wall_ns_samples": wall_ns, "semantic_passed": semantic_passed,
            "budget_passed": budget_passed, "passed": semantic_passed and budget_passed}


def _evidence_sequence(value):
    if not isinstance(value, (list, tuple)):
        raise ValueError("expected an explicit sequence of evidence rows")
    if len(value) > 10000:
        raise ValueError("evidence row limit")
    return value


def _validate_reference_mutation_receipt(report):
    """Validate internal consistency of one receipt, without rating the detector."""
    if not isinstance(report, dict) or report.get("schema") != "xprobe.reference-mutations/2":
        raise ValueError("invalid mutation receipt schema")
    if (type(report.get("seed")) is not int
            or not isinstance(report.get("source_sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", report["source_sha256"]) is None
            or not isinstance(report.get("plan_sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", report["plan_sha256"]) is None):
        raise ValueError("invalid mutation source, plan or seed evidence")
    counts = [report.get(name) for name in
              ("detected", "survived", "errors", "candidate_total", "selected_count")]
    if any(type(v) is not int or v < 0 for v in counts):
        raise ValueError("invalid mutation counts")
    d, s, e, t, n = counts
    rows = _evidence_sequence(report.get("mutations"))
    statuses = [m.get("status") if isinstance(m, dict) else None for m in rows]
    if (d + s + e != n or n > t or len(rows) != n
            or statuses.count("detected") != d or statuses.count("survived") != s
            or statuses.count("error") != e):
        raise ValueError("inconsistent mutation counts")
    # Coverage counts distinct declared rule/site trials, not merely rows.
    # Different rules may legitimately yield the same mutant digest.
    sites = set()
    for mutation in rows:
        rule, offset = mutation.get("rule"), mutation.get("offset")
        error = mutation.get("error_type")
        if (type(rule) is not int or rule < 0 or type(offset) is not int or offset < 0
                or (rule, offset) in sites):
            raise ValueError("invalid or duplicate mutation site")
        if ("error_type" not in mutation
                or (mutation["status"] == "error" and
                    (not isinstance(error, str) or not error))
                or (mutation["status"] != "error" and error is not None)):
            raise ValueError("inconsistent mutation error evidence")
        if (any(type(mutation.get(field)) is not int or mutation[field] < 1
                for field in ("line", "column"))
                or not isinstance(mutation.get("mutant_sha256"), str)
                or re.fullmatch(r"[0-9a-f]{64}", mutation["mutant_sha256"]) is None):
            raise ValueError("invalid mutation location or digest evidence")
        sites.add((rule, offset))
    if report.get("all_candidates_selected") is not (n > 0 and n == t):
        raise ValueError("inconsistent mutation selection completeness")
    baseline = report.get("baseline")
    missing = report.get("missing_rules")
    if not isinstance(baseline, dict) or not isinstance(missing, list):
        raise ValueError("missing mutation baseline evidence")
    if (not {"accepted", "error_type"} <= baseline.keys()
            or (baseline["accepted"] is not None and type(baseline["accepted"]) is not bool)
            or (baseline["accepted"] is None and
                (not isinstance(baseline["error_type"], str) or not baseline["error_type"]))
            or (baseline["accepted"] is not None and baseline["error_type"] is not None)):
        raise ValueError("inconsistent mutation baseline evidence")
    if (any(type(rule) is not int or rule < 0 for rule in missing)
            or len(set(missing)) != len(missing)):
        raise ValueError("invalid missing mutation rules")
    baseline_ok = baseline["accepted"] is True
    if n and (not baseline_ok or missing):
        raise ValueError("mutation trials without accepted baseline")
    expected_pass = bool(baseline_ok and not missing and t and n == t and d == n)
    expected_status = ("incomplete" if baseline["error_type"] else
                       "baseline_rejected" if not baseline_ok else
                       "missing_reference" if not t or missing else
                       "incomplete" if e else "survived" if s else
                       "detected" if n == t else "incomplete")
    if report.get("passed") is not expected_pass or report.get("status") != expected_status:
        raise ValueError("inconsistent mutation outcome summary")


def verify_reference_mutation_receipt(report, *, context):
    """Validate a receipt against independently supplied source and trial plan.

    Returns None for consistent evidence (including failures, errors and
    incomplete samples); raises ValueError for malformed or mismatched evidence.
    Context is required. No detector is run, no input is modified, and no rate
    or aggregate pass/fail judgment is produced. This establishes consistency,
    not authenticity of execution or truthfulness of the recorded verdicts.
    """
    _validate_reference_mutation_receipt(report)
    _verify_reference_mutation_context(report, context)


def python_ast_mutation_catalog(source, *, max_bytes=1_000_000,
                                max_candidates=10000, max_output_bytes=64 * 1024 * 1024):
    """Generate bounded, exhaustive single-site AST faults without executing source.

    Postorder sites: flip one comparison (==, !=, in, not in, is, is not),
    remove logical not, change a string's final character (empty becomes X),
    increment an integer literal return (including bool, as int). Preserve the
    module docstring and __main__ guard comparisons/not. Other docstrings
    remain candidates. The source is parsed once for site discovery, not once
    per candidate. Equivalent means equal reparsed AST, not semantic equivalence.
    Source and every emitted candidate must compile without execution. An
    invalid source raises SyntaxError; an invalid candidate rejects the entire
    catalog with its site ID, not a partially successful mutation inventory.
    The reparsed AST must equal the intended single-site mutation.
    Limits fail closed; callers own execution, scoring and test isolation.
    """
    if not isinstance(source, str):
        raise TypeError("source must be str")
    for name, limit in (("max_bytes", max_bytes), ("max_candidates", max_candidates),
                        ("max_output_bytes", max_output_bytes)):
        _limit(limit, name)
    if len(source.encode("utf-8")) > max_bytes:
        raise ValueError("source exceeds byte limit")
    tree = ast.parse(source)
    compile(tree, "<xprobe-ast-source>", "exec", dont_inherit=True)
    doc = tree.body[0].value if tree.body and isinstance(tree.body[0], ast.Expr) else None
    flips = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.In: ast.NotIn,
             ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
    sites = []

    def visit(node, owner=None, key=None):
        # Fold the guard exclusion into the existing postorder traversal.
        # |= visits every child even after finding a protected literal.
        has_main = isinstance(node, ast.Constant) and node.value == "__main__"
        for field, value in ast.iter_fields(node):
            if isinstance(value, ast.AST):
                has_main |= visit(value, node, field)
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    if isinstance(item, ast.AST):
                        has_main |= visit(item, value, index)
        kind, replacement = None, None
        if (isinstance(node, ast.Compare) and len(node.ops) == 1
                and type(node.ops[0]) in flips and not has_main):
            kind = "compare"
            replacement = ast.Compare(left=node.left, ops=[flips[type(node.ops[0])]()],
                                      comparators=node.comparators)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) and not has_main:
            kind, replacement = "not", node.operand
        elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
              and node.value != "__main__" and node is not doc):
            kind = "constant"
            tail = "Y" if node.value.endswith("X") else "X"
            replacement = ast.Constant(value=node.value[:-1] + tail)
        elif (isinstance(node, ast.Return) and isinstance(node.value, ast.Constant)
              and isinstance(node.value.value, int)):
            kind = "return"
            replacement = ast.Return(value=ast.Constant(value=node.value.value + 1))
        if kind is not None:
            if len(sites) >= max_candidates:
                raise ValueError("mutation candidate limit exceeded")
            if kind != "not":
                replacement = ast.fix_missing_locations(ast.copy_location(replacement, node))
            sites.append((kind, owner, key, node, replacement))
        return has_main

    def put(owner, key, value):
        if isinstance(owner, list):
            owner[key] = value
        else:
            setattr(owner, key, value)

    visit(tree)
    original = ast.dump(tree, include_attributes=False)
    mutants, equivalent, output_bytes = [], 0, 0
    for index, (kind, owner, key, node, replacement) in enumerate(sites):
        put(owner, key, replacement)
        try:
            intended = ast.dump(tree, include_attributes=False)
            changed = ast.unparse(tree) + "\n"
        finally:
            put(owner, key, node)
        output_bytes += len(changed.encode("utf-8"))
        if output_bytes > max_output_bytes:
            raise ValueError("mutation output byte limit exceeded")
        try:
            reparsed = ast.parse(changed)
            compile(reparsed, "<xprobe-ast-candidate>", "exec", dont_inherit=True)
        except SyntaxError as exc:
            raise ValueError(f"mutation {kind}-{index} does not compile") from exc
        actual = ast.dump(reparsed, include_attributes=False)
        if actual != intended:
            raise ValueError(f"mutation {kind}-{index} changed AST during unparsing")
        if actual == original:
            equivalent += 1
        else:
            mutants.append({"name": f"{kind}-{index}", "kind": kind,
                            "index": index, "source": changed})
    return {"schema": "xprobe.python-ast-mutations/1",
            "kinds": [site[0] for site in sites], "equivalent": equivalent,
            "mutants": mutants}


def _reference_mutation_plan(source, *, replacements, seed, count,
                             max_bytes=1_000_000, max_candidates=10000):
    """Validate and select literal sites without executing a detector."""
    if not isinstance(source, str):
        raise TypeError("expected source text")
    if type(seed) is not int or type(count) is not int or not 1 <= count <= 1000:
        raise ValueError("expected integer seed and count in 1..1000")
    _limit(max_bytes, "max_bytes")
    _limit(max_candidates, "max_candidates")
    raw = source.encode("utf-8")
    if len(raw) > max_bytes:
        raise ValueError("source exceeds byte limit")
    if not isinstance(replacements, (list, tuple)) or not replacements:
        raise ValueError("expected explicit nonempty replacement pairs")
    rules = []
    seen = set()
    candidates = []
    missing = []
    for index, pair in enumerate(replacements):
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                or any(not isinstance(x, str) or not x for x in pair)
                or pair[0] == pair[1]):
            raise ValueError("invalid or duplicate replacement pair")
        key = tuple(pair)
        # Preserve equality semantics for accepted str subclasses.
        if seen is not None and (type(key[0]) is not str or type(key[1]) is not str):
            seen = None
        if key in (rules if seen is None else seen):
            raise ValueError("invalid or duplicate replacement pair")
        rules.append(key)
        if seen is not None:
            seen.add(key)
        current, replacement = pair
        current_bytes = len(current.encode("utf-8"))
        replacement_bytes = len(replacement.encode("utf-8"))
        if max(current_bytes, replacement_bytes) > max_bytes:
            raise ValueError("replacement exceeds byte limit")
        mutant_bytes = len(raw) - current_bytes + replacement_bytes
        pos = source.find(current)
        if pos < 0:
            missing.append(index)
        while pos >= 0:
            if len(candidates) >= max_candidates:
                raise ValueError("mutation candidate limit exceeded")
            if mutant_bytes > max_bytes:
                raise ValueError("mutant exceeds byte limit")
            candidates.append((index, pos))
            # Each start offset is an independent single-site hypothesis, even
            # when its literal overlaps another candidate.
            pos = source.find(current, pos + 1)
    random.Random(seed).shuffle(candidates)
    return raw, rules, candidates, missing


def _reference_mutation_plan_digest(rules, *, seed, count, max_bytes, max_candidates):
    """Bind every declared rule and limit, even when no trial is executed."""
    from hashlib import sha256

    plan = {"replacements": rules, "seed": seed, "count": count,
            "max_bytes": max_bytes, "max_candidates": max_candidates}
    return sha256(json.dumps(plan, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True).encode("ascii")).hexdigest()


def _reference_mutation_value(source, rules, index, pos):
    from hashlib import sha256

    current, replacement = rules[index]
    mutant = source[:pos] + replacement + source[pos + len(current):]
    return mutant, {
        "rule": index, "offset": pos, "line": source.count("\n", 0, pos) + 1,
        "column": pos - source.rfind("\n", 0, pos),
        "mutant_sha256": sha256(mutant.encode("utf-8")).hexdigest(),
    }


def _verify_reference_mutation_context(report, context):
    """Bind a structurally checked receipt to a caller-owned source and plan."""
    from hashlib import sha256

    required = {"source", "replacements", "seed", "count"}
    if (not isinstance(context, dict) or not required <= context.keys()
            or context.keys() - required - {"max_bytes", "max_candidates"}):
        raise ValueError("invalid mutation context: source, replacements, seed and count required")
    raw, rules, candidates, missing = _reference_mutation_plan(**context)
    if (report["source_sha256"] != sha256(raw).hexdigest()
            or report["seed"] != context["seed"]):
        raise ValueError("mutation source or seed does not match context")
    plan_digest = _reference_mutation_plan_digest(
        rules, seed=context["seed"], count=context["count"],
        max_bytes=context.get("max_bytes", 1_000_000),
        max_candidates=context.get("max_candidates", 10000))
    if report["plan_sha256"] != plan_digest:
        raise ValueError("mutation declared plan digest does not match context")
    if report["candidate_total"] != len(candidates) or report["missing_rules"] != missing:
        raise ValueError("mutation candidate plan does not match context")
    selected = (candidates[:context["count"]]
                if report["baseline"]["accepted"] is True and not missing else [])
    if report["selected_count"] != len(selected):
        raise ValueError("mutation selection does not match context")
    for observed, (index, pos) in zip(report["mutations"], selected):
        _, expected = _reference_mutation_value(context["source"], rules, index, pos)
        if any(observed.get(key) != value for key, value in expected.items()):
            raise ValueError("mutation trial does not match context")


def probe_reference_mutations(source, *, replacements, check, seed=0, count=32,
                              max_bytes=1_000_000, max_candidates=10000):
    """Replay single-site literal reference mutations against a caller's check.

    Each (current, replacement) pair is an explicit fault hypothesis, not an
    inferred rename. Overlapping occurrences are separate candidate sites.
    The check must return True for acceptance and False for
    rejection. Exceptions are incomplete evidence, never a detected mutant.
    A fully detected sample is still incomplete if candidates were not selected.
    The original source is immutable; no checkout writes or execution by this
    function. The caller owns the check's effects and runtime.
    """
    from hashlib import sha256

    if not isinstance(source, str) or not callable(check):
        raise TypeError("expected source text and a callable check")
    raw, rules, candidates, missing = _reference_mutation_plan(
        source, replacements=replacements, seed=seed, count=count,
        max_bytes=max_bytes, max_candidates=max_candidates)

    def checked(value):
        outcome = check(value)
        if type(outcome) is not bool:
            raise TypeError("check must return a bool")
        return outcome

    def observe(name, value, expected):
        result = run_cases(checked, [{"name": name, "value": value, "expected": expected}])
        return result["results"][0]

    plan_digest = _reference_mutation_plan_digest(
        rules, seed=seed, count=count, max_bytes=max_bytes, max_candidates=max_candidates)
    baseline = observe("baseline", source, True)
    report = {"schema": "xprobe.reference-mutations/2", "seed": seed,
              "source_sha256": sha256(raw).hexdigest(), "plan_sha256": plan_digest,
              "candidate_total": len(candidates), "missing_rules": missing,
              "selected_count": 0, "all_candidates_selected": False,
              "baseline": {"accepted": baseline["value"], "error_type": baseline["error_type"]},
              "detected": 0, "survived": 0, "errors": 0, "mutations": [],
              "passed": False}
    if not baseline["passed"]:
        report["status"] = "incomplete" if baseline["error_type"] else "baseline_rejected"
        return report
    if not candidates or missing:
        report["status"] = "missing_reference"
        return report

    selected = candidates[:count]
    for index, pos in selected:
        mutant, trial = _reference_mutation_value(source, rules, index, pos)
        result = observe(f"{index}:{pos}", mutant, False)
        status = ("error" if result["error_type"] else
                  "detected" if result["passed"] else "survived")
        report["mutations"].append(dict(trial, status=status, error_type=result["error_type"]))
        report["errors" if status == "error" else status] += 1
    report["selected_count"] = len(selected)
    report["all_candidates_selected"] = len(selected) == len(candidates)
    report["passed"] = report["all_candidates_selected"] and report["detected"] == len(selected)
    report["status"] = ("incomplete" if report["errors"] else
                        "survived" if report["survived"] else
                        "detected" if report["all_candidates_selected"] else "incomplete")
    return report


# 🚚 Redacted configuration/environment discovery lives in nvd_nist_known_vulns (inspect_text, scan_config,
# inspect_environment); it takes search_files from here. Generic search above remains a raw grep API.
_DEFAULT_EXCLUDE = ('.git', '.venv', 'venv', 'node_modules', '__pycache__',
                    'build', 'dist')


def _globs(values):
    if isinstance(values, str):
        raise TypeError('patterns must be a sequence, not a string')
    values = tuple(values)
    if any(not isinstance(v, str) or not v for v in values):
        raise ValueError('patterns must be non-empty strings')
    return values


def discover_files(root=".", *, include=("*",), exclude_dirs=_DEFAULT_EXCLUDE,
                   include_hidden=False, max_files=5000):
    """Discover regular files using caller-supplied filename/path conventions.

    Patterns match basenames OR root-relative POSIX paths, case-sensitively;
    '*' spans '/' (fnmatch rules, not gitignore). Hidden entries are opt-in.
    Sorted traversal, no source imports or file-content reads, no symlink roots
    or deliberately followed symlinks. Filesystem races are not isolated.
    Errors/skips and exact-limit truncation remain visible in the report.
    """
    include, exclude_dirs = _globs(include), _globs(exclude_dirs)
    _limit(max_files, "max_files")
    root = Path(root)
    mode = root.lstat().st_mode
    if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
        raise ValueError("root must be a regular file or directory")
    directory_root = stat.S_ISDIR(mode)
    report = {"path": str(root), "files": [], "skipped": [], "errors": [], "truncated": False}

    for path in _walk_files(root, directory_root, include_hidden, exclude_dirs, report["errors"]):
        label = path.relative_to(root).as_posix() if directory_root else path.name
        if not any(fnmatch.fnmatchcase(label, g) or fnmatch.fnmatchcase(path.name, g) for g in include):
            continue
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                report["skipped"].append({"path": label, "reason": "non_regular"})
                continue
        except OSError as error:
            report["errors"].append({"path": label, "reason": type(error).__name__})
            continue
        if len(report["files"]) == max_files:
            report["truncated"] = True
            break
        report["files"].append(label)
    return report


def discover_python(root=".", *, include=("*.py",), patterns=("*",), kinds=(),
                    exclude_dirs=_DEFAULT_EXCLUDE, include_hidden=False,
                    max_files=5000, max_bytes=1_000_000, max_symbols=1000, fingerprint=False,
                    fingerprint_mode="exact"):
    """Find Python definitions across files using injected filename/name rules.

    No test naming convention is built in. Multiple patterns are ORed; kinds
    further narrow matches. Unreadable, oversized and unparsable sources remain
    visible. Byte limits are per file; symbol/file limits cover the whole root.
    """
    _limit(max_bytes, "max_bytes")
    _limit(max_symbols, "max_symbols")
    # Validate filters even for empty roots; retain generator inputs once.
    patterns, kinds = _globs(patterns), _globs(kinds)
    python_symbols("", pattern=patterns, kinds=kinds, fingerprint=fingerprint,
                   fingerprint_mode=fingerprint_mode)
    return _discover_python_rows(root, include=include, exclude_dirs=exclude_dirs,
                                 include_hidden=include_hidden, max_files=max_files,
                                 max_bytes=max_bytes, max_rows=max_symbols, key="symbols",
                                 reader=lambda source: python_symbols(source, pattern=patterns, kinds=kinds,
                                                                      fingerprint=fingerprint,
                                                                      fingerprint_mode=fingerprint_mode))


def duplicate_python_symbols(roots=(".",), *, include=("*.py",), patterns=("*",),
                             kinds=("function", "async_function"), exclude_dirs=_DEFAULT_EXCLUDE,
                             include_hidden=False, max_files=5000, max_bytes=1_000_000,
                             max_symbols=1000, fingerprint_mode="exact"):
    """Group exact or rename-normalized ASTs across explicit, disjoint roots.

    Uses the same bounded discovery, not imports, execution, source-text
    copying or a second AST traversal. Exact AST matches are review candidates:
    enclosing scopes, globals and caller contracts can differ. File/symbol
    limits apply per root. Empty/incomplete scans never certify absence.
    """
    import sys

    if isinstance(roots, (str, os.PathLike)):
        raise TypeError("roots must be a sequence of paths")
    roots = tuple(Path(root) for root in roots)
    if not 1 <= len(roots) <= 64:
        raise ValueError("expected 1..64 source roots")
    resolved = []
    for root in roots:
        current = root.resolve()
        if any(current == other or current in other.parents or other in current.parents
               for other in resolved):
            raise ValueError("source roots must not overlap")
        resolved.append(current)
    include, patterns, kinds, exclude_dirs = map(_globs, (include, patterns, kinds, exclude_dirs))
    by_hash, scans = {}, []
    for root in roots:
        scan = discover_python(root, include=include, patterns=patterns, kinds=kinds,
                               exclude_dirs=exclude_dirs, include_hidden=include_hidden,
                               max_files=max_files, max_bytes=max_bytes,
                               max_symbols=max_symbols, fingerprint=True,
                               fingerprint_mode=fingerprint_mode)
        symbols = scan.pop("symbols")
        summary = {**scan, "symbol_count": len(symbols)}
        if fingerprint_mode == "renamed":
            summary["scope_normalized"] = sum(row["fingerprint_kind"] == "scope_normalized"
                                              for row in symbols)
            summary["exact_only"] = len(symbols) - summary["scope_normalized"]
        scans.append(summary)
        for row in symbols:
            digest = row.pop("ast_sha256")
            by_hash.setdefault(digest, []).append({"root": str(root), **row})
    groups = [{"ast_sha256": digest, "definitions": rows}
              for digest, rows in sorted(by_hash.items()) if len(rows) > 1]
    return {"schema": "xprobe-duplicate-python-symbols/1",
            "fingerprint_mode": fingerprint_mode,
            "python_version": list(sys.version_info[:3]),
            "complete": all(r["scanned"] and not (r["errors"] or r["skipped"] or r["truncated"])
                            for r in scans),
            "normalization_complete": (all(not scan.get("exact_only", 0) for scan in scans)
                                       if fingerprint_mode == "renamed" else None),
            "scans": scans, "groups": groups}


def discover_import_references(root=".", *, names, python_code_calls=(), include=("*.py",),
                               exclude_dirs=_DEFAULT_EXCLUDE, include_hidden=False,
                               max_files=5000, max_bytes=1_000_000, max_references=1000):
    """Scan caller-selected names in Python files using the same bounded discovery.

    Check errors, skipped, truncated and scanned before treating an empty
    references list as a complete observation. Use search_files separately
    for configuration, documentation, script paths and other literal text.
    """
    names = _import_names(names)
    python_code_calls = _globs((python_code_calls,) if isinstance(python_code_calls, str) else python_code_calls)
    python_import_references("", names=names, python_code_calls=python_code_calls)
    _limit(max_bytes, "max_bytes")
    _limit(max_references, "max_references")
    return _discover_python_rows(root, include=include, exclude_dirs=exclude_dirs,
                                 include_hidden=include_hidden, max_files=max_files,
                                 max_bytes=max_bytes, max_rows=max_references, key="references",
                                 reader=lambda source: python_import_references(source, names=names,
                                                                               python_code_calls=python_code_calls))


def discover_call_references(root=".", *, names, argument_patterns=(), include=("*.py",),
                             exclude_dirs=_DEFAULT_EXCLUDE, include_hidden=False,
                             max_files=5000, max_bytes=1_000_000, max_references=1000,
                             resolve_imports=False, include_context=False):
    """Reuse bounded Python source discovery for selected call sites."""
    names = _import_names(names)
    argument_patterns = _globs(argument_patterns)
    if type(resolve_imports) is not bool:
        raise TypeError("resolve_imports must be bool")
    if type(include_context) is not bool:
        raise TypeError("include_context must be bool")
    _limit(max_bytes, "max_bytes")
    _limit(max_references, "max_references")
    return _discover_python_rows(root, include=include, exclude_dirs=exclude_dirs,
                                 include_hidden=include_hidden, max_files=max_files,
                                 max_bytes=max_bytes, max_rows=max_references, key="references",
                                 reader=lambda source: python_call_references(
                                     source, names=names, argument_patterns=argument_patterns,
                                     resolve_imports=resolve_imports,
                                     include_context=include_context))


def _discover_python_rows(root, *, include, exclude_dirs, include_hidden, max_files,
                          max_bytes, max_rows, key, reader):
    found = discover_files(root, include=include, exclude_dirs=exclude_dirs,
                           include_hidden=include_hidden, max_files=max_files)
    report = {**found, key: [], "scanned": 0}
    base = Path(root)
    directory_root = base.is_dir()
    for label in found["files"]:
        path = base / label if directory_root else base
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                report["skipped"].append({"path": label, "reason": "non_regular"})
                continue
            with path.open("rb") as stream:
                source = stream.read(max_bytes + 1)
            if len(source) > max_bytes:
                report["skipped"].append({"path": label, "reason": "too_large"})
                continue
            rows = reader(source)
        except (OSError, SyntaxError, ValueError, UnicodeError, RecursionError) as error:
            report["errors"].append({"path": label, "reason": type(error).__name__})
            continue
        report["scanned"] += 1
        for row in rows:
            if len(report[key]) == max_rows:
                report["truncated"] = True
                return report
            report[key].append({"path": label, **row})
    return report


# Portable, explained regression inputs, not a claim that every consumer must
# reject every value. Actual regressions can be appended with merge_cases().
_BAD_CASES = (
    ('invalid_sha', 'git', 'not-a-sha', 'Non-hex Git identity; validate full SHA before use.'),
    ('short_sha', 'git', 'abc1234', 'Abbreviation is not a full immutable identity.'),
    ('nul_placeholder', 'text', '\x00PH0\x00', 'Raw NUL can forge placeholder tokens.'),
    ('nul_fenced_code', 'markdown', '```\n\x00PH0\x00\n```', 'Fenced code can bypass inline sanitization.'),
    ('crlf', 'text', 'a\r\nb\r\n', 'Check line splitting and round-trip behavior.'),
    ('path_parent', 'path', '../outside', 'Parent traversal crosses a relative root.'),
    ('windows_device', 'path', 'CON.txt', 'Windows device names are not portable output paths.'),
    ('colon_relative', 'url', 'notes:chapter', 'A colon does not alone prove a safe URL scheme.'),
    ('javascript_url', 'url', 'javascript:alert(1)', 'Executable schemes require explicit handling.'),
    ('metadata_prefix', 'text', 'metadata:', 'Ambiguous syntax needs a regression fixture.'),
    ('data_comma', 'url', 'data:,text', 'An empty media type is valid data-URL syntax.'),
    ('escaped_sql_name', 'sql', '"a""b"', 'Quoted identifiers may contain escaped delimiters.'),
    ('null_not_measured', 'json', None, 'Null means not measured; do not conflate with empty or zero.'),
    ('punycode_homograph', 'url', 'http://xn--pypal-4ve.com', 'Punycode IDN label decodes to mixed-script homoglyph \'pаypal\'.'),
    ('unicode_homograph_url', 'url', 'https://pаypal.com/login', 'Cyrillic \'а\' (U+0430) spoofing Latin \'a\' in URL domain label.'),
    ('whole_script_homograph_url', 'url', 'http://xn--80ak6aa92e.com', 'Punycode label decodes to Cyrillic label spoofing Latin \'apple\' under \'.com\' TLD.'),
    ('confusable_delimiter_url', 'url', 'https://google.com\u2044@evil.com', 'Fraction slash U+2044 spoofing URL path separator.'),
)


def known_bad_cases(category=None):
    """Fresh JSON-compatible inputs with explanation and stable IDs."""
    categories = {row[1] for row in _BAD_CASES}
    if category is not None and category not in categories:
        raise ValueError('unknown corpus category')
    return [{'id': ident, 'category': kind, 'value': value, 'reason': reason}
            for ident, kind, value, reason in _BAD_CASES
            if category is None or kind == category]


def generate_cases(*, seed=0, count=20, category=None):
    """Deterministic seeded samples of the explained corpus, with unique IDs.

    Sampling augments reproducible regression runs; it is not automatic fuzzing
    or target execution. No global random state is changed.
    """
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError('seed must be an integer')
    if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 10000:
        raise ValueError('count must be an integer between 0 and 10000')
    pool = known_bad_cases(category)
    rng = random.Random(seed)
    result = []
    for index in range(count):
        case = dict(rng.choice(pool))
        case['origin_id'] = case['id']
        case['id'] = 'generated-' + str(index) + '-' + case['id']
        result.append(case)
    return result


# Ordered schema v1: bit i represents factor_names[i]. Classification is
# descriptive, not a diagnosis. Only cross-field text/number pairs are eligible.
_TEXT_FACTORS = ('ascii', 'unicode', 'empty', 'whitespace', 'newline', 'nul', 'long')
_NUMBER_FACTORS = ('negative', 'zero', 'positive', 'large', 'missing', 'wrong_type')
_FACTOR_NAMES = _TEXT_FACTORS + _NUMBER_FACTORS


def _text_factors(value):
    names = ['ascii' if value.isascii() else 'unicode']
    if not value:
        names.append('empty')
    if value.isspace():
        names.append('whitespace')
    if '\n' in value or '\r' in value:
        names.append('newline')
    if '\x00' in value:
        names.append('nul')
    if len(value) >= 4096:
        names.append('long')
    return names


def _factor_bits(names):
    return sum(1 << _FACTOR_NAMES.index(name) for name in names)


def case_factor_matrix():
    """Describe the built-in corpus and boundaries as fresh integer bitsets.

    Schema v1 covers text properties and named numeric boundaries only. Missing
    means explicit None, not an absent key. Large means the 2**63 preset; long
    means >=4096 Python characters. No coverage claim about consumer behavior.
    """
    rows = []
    for case in known_bad_cases():
        value = case['value']
        names = ['missing'] if value is None else _text_factors(value)
        rows.append({'id': case['id'], 'bits': _factor_bits(names)})
    for kind in ('text', 'number'):
        for case in boundary_cases(kind):
            names = (_text_factors(case['value']) if kind == 'text' else
                     [{'none': 'missing'}.get(case['name'], case['name'])])
            rows.append({'id': 'boundary-' + kind + '-' + case['name'],
                         'bits': _factor_bits(names)})
    uncovered = []
    for left in _TEXT_FACTORS:
        for right in _NUMBER_FACTORS:
            bits = _factor_bits((left, right))
            if not any(row['bits'] & bits == bits for row in rows):
                uncovered.append({'factors': [left, right], 'bits': bits})
    return {'schema': 'xprobe.factors.v1', 'factor_names': list(_FACTOR_NAMES),
            'rows': rows, 'uncovered_pairs': uncovered}


# Instrumentation point for the exact greedy-selection benchmark.
_factor_popcount = int.bit_count


def _greedy_factor_cases(candidates, pairs, count):
    """Maximum marginal pair gain; stable ID ties, then fill to the budget."""
    remaining = sorted(candidates, key=lambda case: case['id'])
    masks = {case['id']: sum(1 << index for index, pair in enumerate(pairs)
                            if case['factor_bits'] & pair['bits'] == pair['bits'])
             for case in remaining}
    selected, covered = [], 0
    while remaining and len(selected) < count:
        best = max(range(len(remaining)),
                   key=lambda index: _factor_popcount(masks[remaining[index]['id']] & ~covered))
        case = remaining.pop(best)
        selected.append(case)
        covered |= masks[case['id']]
    return selected


def generate_factor_cases(*, seed=0, count=20, selection='seeded'):
    """Return bounded, reproducible composite inputs and selection evidence.

    Enumerate the built-in text/number boundary product, retaining candidates
    that carry an uncovered cross-field factor pair. Seeded selection is without
    replacement by default. Opt-in greedy selection maximizes marginal exact
    pair gain with stable ID ties (seed is validated/recorded but unused).
    Neither method approximates or removes candidates before the count limit.
    value={text, number} is an input template: callers assign its
    fields to their own API (e.g. number to an output limit). No expectations,
    target execution, global RNG changes, I/O or low-rank approximation.
    """
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError('seed must be an integer')
    if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 10000:
        raise ValueError('count must be an integer between 0 and 10000')
    if selection not in ('seeded', 'greedy'):
        raise ValueError('selection must be seeded or greedy')
    matrix = case_factor_matrix()
    pairs = matrix['uncovered_pairs']
    candidates = []
    covered = 0
    for text in boundary_cases('text'):
        for number in boundary_cases('number'):
            names = _text_factors(text['value']) + [
                {'none': 'missing'}.get(number['name'], number['name'])]
            bits = _factor_bits(names)
            if not any(bits & pair['bits'] == pair['bits'] for pair in pairs):
                covered += 1
                continue
            candidates.append({
                'id': 'factor-v1-' + text['name'] + '-' + number['name'],
                'category': 'factor_combination',
                'value': {'text': text['value'], 'number': number['value']},
                'reason': 'Uncovered text/number factor pair; caller defines behavior.',
                'factor_bits': bits,
                'origin_ids': ['boundary-text-' + text['name'],
                               'boundary-number-' + number['name']]})
    if selection == 'seeded':
        random.Random(seed).shuffle(candidates)
        selected = candidates[:count]
    else:
        selected = _greedy_factor_cases(candidates, pairs, count)
    limited = len(candidates) - len(selected)
    report = {'schema': 'xprobe.factor-generation.v1', 'seed': seed,
            'limit': count, 'candidate_total': covered + len(candidates),
            'selected_count': len(selected), 'excluded_count': covered + limited,
            'exclusions': {'already_covered': covered, 'limit': limited},
            'matrix': matrix, 'cases': selected}
    if selection == 'greedy':
        report['selection'] = {'method': 'greedy', 'tie_break': 'stable_id',
                               'approximation_excluded': 0}
    return report


def merge_cases(*corpora):
    """Validate and merge JSON-compatible cases; dedupe equal IDs, reject conflicts.

    Required fields: id/category/value/reason. Pure function; persistence is the
    caller's choice. Never execute a case's values as code or infer expectations.
    """
    result = {}
    for corpus in corpora:
        for case in corpus:
            if not isinstance(case, dict) or not {'id', 'category', 'value', 'reason'} <= case.keys():
                raise ValueError('case needs id, category, value and reason')
            if any(not isinstance(case[k], str) or not case[k] for k in ('id', 'category', 'reason')):
                raise ValueError('id, category and reason must be non-empty strings')
            if any(not isinstance(k, str) for k in case):
                raise ValueError('case keys must be strings')
            try:
                encoded = json.dumps(case, ensure_ascii=True, allow_nan=False, sort_keys=True)
                fresh = json.loads(encoded)
            except (ValueError, TypeError) as error:
                raise ValueError('case must contain finite JSON values') from error
            if fresh != case:
                raise ValueError('case values must round-trip through JSON without changes')
            ident = case['id']
            # Python equality collapses signed zero and bool/int/float distinctions.
            if ident in result and json.dumps(result[ident], sort_keys=True) != encoded:
                raise ValueError('conflicting case id: ' + ident)
            result[ident] = fresh
    return [result[ident] for ident in sorted(result)]


def corpus_to_json(cases, *, jsonl=False):
    """Validate and serialize a stable corpus as JSON or one object per line."""
    rows = merge_cases(cases)
    if jsonl:
        return ''.join(json.dumps(row, ensure_ascii=True, sort_keys=True,
                                  allow_nan=False) + '\n' for row in rows)
    return json.dumps(rows, ensure_ascii=True, sort_keys=True, indent=2,
                      allow_nan=False) + '\n'


def _unique_object(pairs):
    """``object_pairs_hook`` refusing a repeated key."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key: ' + key)
        result[key] = value
    return result


def corpus_from_json(text, *, jsonl=False):
    """Load and validate a recorded corpus without executing anything."""
    def invalid_constant(value):
        raise ValueError('non-finite JSON constant: ' + value)
    options = {'parse_constant': invalid_constant, 'object_pairs_hook': _unique_object}
    rows = ([json.loads(line, **options) for line in text.splitlines() if line.strip()]
            if jsonl else json.loads(text, **options))
    if not isinstance(rows, list):
        raise ValueError('corpus must be an array or JSONL objects')
    return merge_cases(rows)


def pytest_receipt(cases, *, expected_context=None):
    """Validate one complete xprobe.pytest.v1 run without importing pytest.

    A valid receipt is NOT a passing test run: exit statuses 1..5 are preserved.
    Reject interrupted/truncated runs, duplicate/missing IDs, mixed runs and
    inconsistent counts. No cause/input inference or authenticity guarantee.
    Accept JSONL text or raw case records. Validate each run before merging
    corpora (corpus_from_json/merge_cases deduplicate identical IDs).
    expected_context pins any repository/commit_sha/report_id, including None
    for unmeasured identity. Never infer environment SHA.
    """
    if isinstance(cases, str):
        original = [json.loads(line, object_pairs_hook=_unique_object)
                    for line in cases.splitlines() if line.strip()]
    else:
        original = list(cases)
    rows = merge_cases(original)
    if len(rows) < 2 or len(rows) != len(original):
        raise ValueError('receipt needs unique start and finish records')
    context = rows[0].get('context')
    keys = {'repository', 'commit_sha', 'report_id'}
    if not isinstance(context, dict) or set(context) != keys:
        raise ValueError('invalid pytest context')
    repository, sha, run = (context[k] for k in ('repository', 'commit_sha', 'report_id'))
    if repository is not None and (not isinstance(repository, str) or
            not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository)):
        raise ValueError('invalid pytest repository')
    if sha is not None and (repository is None or not isinstance(sha, str) or
            not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', sha)):
        raise ValueError('invalid pytest commit SHA')
    if not isinstance(run, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', run):
        raise ValueError('invalid pytest report ID')
    if expected_context is not None:
        if not isinstance(expected_context, dict) or not set(expected_context) <= keys:
            raise ValueError('unsupported expected context')
        if any(context[k] != v for k, v in expected_context.items()):
            raise ValueError('pytest context does not match expected identity')
    prefix = (repository or 'unmeasured') + '/' + run + '/'
    for index, row in enumerate(rows):
        if row.get('context') != context or row['id'] != prefix + str(index).zfill(6):
            raise ValueError('mixed run or non-contiguous pytest IDs')
        if not isinstance(row['value'], dict):
            raise ValueError('invalid pytest record value')
    start, finish = rows[0], rows[-1]
    if (start['category'] != 'pytest_session' or start['value'].get('event') != 'start'
            or start['value'].get('schema') != 'xprobe.pytest.v1'):
        raise ValueError('missing supported pytest start')
    if finish['category'] != 'pytest_session' or finish['value'].get('event') != 'finish':
        raise ValueError('missing pytest finish')
    end = finish['value']
    if end.get('complete') is not True or type(end.get('dropped')) is not int or end['dropped'] != 0:
        raise ValueError('incomplete pytest receipt')
    if type(end.get('records_before_finish')) is not int or end['records_before_finish'] != len(rows) - 1:
        raise ValueError('pytest record count mismatch')
    if type(end.get('exitstatus')) is not int or not 0 <= end['exitstatus'] <= 5:
        raise ValueError('invalid pytest exit status')
    counts, phases = {}, {}
    for row in rows[1:-1]:
        value = row['value']
        phase, native = value.get('phase'), value.get('native_outcome')
        xfail, strict = value.get('wasxfail'), value.get('strict_xpass')
        if (row['category'] != 'pytest_observation' or value.get('event') != 'report'
                or phase not in ('setup', 'call', 'teardown', 'collection')
                or native not in ('passed', 'failed', 'skipped')
                or type(xfail) is not bool or type(strict) is not bool
                or not isinstance(value.get('node'), str) or len(value['node']) > 500
                or not isinstance(value.get('node_hash'), str)
                or not re.fullmatch(r'[0-9a-f]{64}', value['node_hash'])):
            raise ValueError('invalid pytest observation')
        if strict:
            if native != 'failed' or xfail or phase != 'call':
                raise ValueError('invalid strict XPASS observation')
            outcome = 'xpass_strict'
        elif xfail:
            outcome = {'skipped': 'xfail', 'passed': 'xpass', 'failed': 'failed'}[native]
        else:
            outcome = 'error' if native == 'failed' and phase != 'call' else native
        if value.get('outcome') != outcome:
            raise ValueError('pytest outcome mismatch')
        counts[outcome] = counts.get(outcome, 0) + 1
        phase_counts = phases.setdefault(phase, {})
        phase_counts[outcome] = phase_counts.get(outcome, 0) + 1
    declared = end.get('phase_outcomes')
    if (not isinstance(declared, dict) or
            any(type(n) is not int or n < 1 for n in declared.values()) or declared != counts):
        raise ValueError('pytest outcome count mismatch')
    return {'context': dict(context), 'exitstatus': end['exitstatus'],
            'observations': len(rows) - 2, 'phase_outcomes': counts, 'phase_counts': phases}


def cases_from_junit(root, *, max_cases=1000,
                     repository=None, commit_sha=None, report_id="junit"):
    """Import pytest-compatible JUnit failure identities, omitting logs and values.

    JUnit normally does not contain reconstructable target inputs. The result
    records failed test identities; attach an explicit input via merge_cases
    rather than inventing one. Parameter labels, messages, traceback and system
    output are omitted. Supply a bounded ElementTree root from Ironmate's
    parse_xml_element, or a locally constructed tree. No XML parsing here.
    """
    if not isinstance(root, ET.Element):
        raise TypeError('JUnit requires an ElementTree root')
    _limit(max_cases, 'max_cases')
    if repository is not None and (not isinstance(repository, str) or
            not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)):
        raise ValueError("repository must be owner/name")
    if commit_sha is not None and (not isinstance(commit_sha, str) or
            not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", commit_sha)):
        raise ValueError("commit_sha must be a full SHA supplied by the canonical producer")
    if commit_sha is not None and repository is None:
        raise ValueError("commit_sha requires repository")
    if not isinstance(report_id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", report_id):
        raise ValueError("report_id must be a non-empty portable identifier")
    context = {"repository": repository,
               "commit_sha": commit_sha.lower() if commit_sha is not None else None,
               "report_id": report_id}
    prefix = (repository + "@" + (context["commit_sha"] or "unmeasured") + "/"
              if repository is not None else "") + report_id
    if root.tag not in ('testsuite', 'testsuites'):
        raise ValueError('expected testsuite or testsuites')
    rows = []
    for testcase in root.iter('testcase'):
        kinds = [child.tag for child in testcase if child.tag in ('failure', 'error')]
        if not kinds:
            continue
        if len(rows) == max_cases:
            return {'cases': rows, 'truncated': True}
        name = testcase.get('name', '').split('[', 1)[0]
        classname = testcase.get('classname', '').split('[', 1)[0]
        rows.append({'id': prefix + '-' + str(len(rows)), 'category': 'test_failure',
                     'context': dict(context),
                     'value': {'test': name, 'class': classname, 'kind': kinds[0]},
                     'reason': 'JUnit recorded a failure; attach the original input to reproduce it.'})
    return {'cases': rows, 'truncated': False}


# --- structured config loading (TOML / YAML) -------------------------------
# TOML uses the standard library; YAML uses Node 26+ with js-yaml resolved
# through NODE_PATH or the current directory, started by the locked cli_args
# at vendor/cli_args.py relative to this module.
# Text goes through stdin; the script is fixed; no input is evaluated.
_NODE_LOADER = r"""
const kind = process.argv[1];
let text = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', (c) => (text += c)).on('end', () => {
  try {
    const yaml = require('js-yaml');
    const schema = kind === 'yaml-core' ? yaml.CORE_SCHEMA : yaml.FAILSAFE_SCHEMA;
    const value = yaml.load(text, {schema});
    process.stdout.write(JSON.stringify(value === undefined ? null : value));
  } catch (error) {
    process.stderr.write((error && error.code === 'MODULE_NOT_FOUND' ? 'missing:' : 'parse:') + String(error && error.message || error));
    process.exit(3);
  }
});
"""


def _cli_args_module():
    """Load the locked cli_args provider only when YAML is requested."""
    import runpy, sys
    source = Path(__file__).resolve().parent / "vendor" / "cli_args.py"
    if not source.is_file():
        raise RuntimeError("YAML requires the locked vendor/cli_args.py (Node 26+)")
    load = getattr(sys.modules.get("xprobe_cli_args"), "load_vendored", None) or runpy.run_path(str(source))["load_vendored"]
    return load("xprobe_cli_args", source)


def _node_load(kind, text, node, timeout):
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if kind not in ("yaml-failsafe", "yaml-core"):
        raise ValueError("unknown YAML reader")
    # The loader may finish before reading all input; the child's own result still counts.
    done = _cli_args_module().run_node("-e", _NODE_LOADER, kind, node=node, stdin=text, timeout=timeout)
    if done.timed_out:
        raise RuntimeError(f"YAML reader timed out after {timeout}s")
    if done.returncode:
        reason = done.stderr.strip()
        if reason.startswith("missing:"):
            raise RuntimeError(f"needs js-yaml (npm i --no-save js-yaml): {reason[8:][:200]}")
        raise ValueError(
            f"invalid {kind.split('-')[0].upper()}: {reason.removeprefix('parse:')[:300]}"
        )
    return json.loads(done.stdout)


def load_toml(text):
    """Parse TOML with the standard library; preserve exact integers and date/time types."""
    import tomllib
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"invalid TOML: {error}") from error


def load_yaml(text, *, schema="failsafe", node=None, timeout=30):
    """Parse YAML with Node 26+ + ``js-yaml`` (no PyYAML needed).

    ``schema="failsafe"`` returns only strings, lists and dicts, like PyYAML's
    ``BaseLoader`` (keys such as ``on`` stay ``"on"``); ``schema="core"`` types
    scalars by YAML 1.2 (``yes``/``no`` stay strings, unlike PyYAML's YAML 1.1
    ``safe_load``; timestamps stay strings). Multi-document input is rejected.
    """
    if schema not in ("failsafe", "core"):
        raise ValueError("schema must be 'failsafe' or 'core'")
    if isinstance(text, str) and not text.strip():
        return None  # an empty document, as PyYAML returns
    return _node_load("yaml-" + schema, text, node, timeout)


def _flatten(value, prefix=''):
    if isinstance(value, dict):
        out = {}
        for key, inner in value.items():
            out.update(_flatten(inner, prefix + str(key) + '.'))
        return out
    if isinstance(value, list):
        value = json.dumps(value, sort_keys=True)
    return {prefix[:-1]: value}


def _predicates(rows, skip, max_thresholds, max_values):
    preds = {}
    for name in sorted({key for row in rows for key in row} - set(skip)):
        values = [row.get(name) for row in rows]
        seen = [v for v in values if v is not None]
        numbers = [v for v in seen if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if seen and len(numbers) == len(seen):
            distinct = sorted(set(numbers))
            mids = [(a + b) / 2 for a, b in zip(distinct, distinct[1:])]
            if len(mids) > max_thresholds:
                step = (len(mids) - 1) / max(max_thresholds - 1, 1)
                mids = sorted({mids[round(i * step)] for i in range(max_thresholds)})
            for t in mids:
                t = round(t, 6)
                preds[f'{name} <= {t:g}'] = sum(1 << i for i, v in enumerate(values) if v is not None and v <= t)
                preds[f'{name} > {t:g}'] = sum(1 << i for i, v in enumerate(values) if v is not None and v > t)
            continue
        distinct = sorted({json.dumps(v, sort_keys=True) for v in seen})
        if len(distinct) <= max_values:
            for text in distinct:
                preds[f'{name} == {text}'] = sum(
                    1 << i for i, v in enumerate(values)
                    if v is not None and json.dumps(v, sort_keys=True) == text)
    return preds


def explain_outcome(records, target, *, skip=(), id_field=None, top=5,
                    max_thresholds=12, max_values=8, max_ids=20):
    """Rank simple conditions on record fields that separate a yes/no outcome.

    records: dicts (nested dicts flatten to dotted names). target: (field, value)
    for equality, or a callable record -> bool (then list its fields in skip).
    Predicates: ``field == value`` for non-numeric fields with <= max_values
    distinct values, ``field <= t`` / ``field > t`` at midpoints of observed
    numbers; a missing field never matches. Searched: single predicates and
    ``[A] and [B]`` / ``[A] or [B]``, as integer bitsets. Ranked by MCC, then
    fewer predicates, then text; formulas selecting the same rows appear once.
    Each result lists up to max_ids counterexample ids (fp: predicted yes, was
    no; fn: missed), with *_ids_total, *_ids_omitted and *_ids_truncated.
    This describes the given sample only; no validation, no low-rank factors.
    """
    for name, value in (('top', top), ('max_thresholds', max_thresholds),
                        ('max_values', max_values), ('max_ids', max_ids)):
        _limit(value, name)
    if not isinstance(records, (list, tuple)) or not all(isinstance(r, dict) for r in records):
        raise ValueError('records must be a list of dicts')
    rows = [_flatten(record) for record in records]
    skip = set(skip) | ({id_field} if id_field else set())
    if callable(target):
        hits = [bool(target(row)) for row in rows]
    elif isinstance(target, tuple) and len(target) == 2 and isinstance(target[0], str):
        field, expected = target
        if not any(field in row for row in rows):
            raise LookupError('no record has field ' + field)
        hits = [row.get(field) == expected for row in rows]
        skip.add(field)
    else:
        raise ValueError('target must be (field, value) or a callable')
    n = len(rows)
    full = (1 << n) - 1
    want = sum(1 << i for i, hit in enumerate(hits) if hit)
    preds = _predicates(rows, skip, max_thresholds, max_values)
    best = {}

    def offer(mask, size, expr):
        if mask not in (0, full) and (mask not in best or (size, expr) < best[mask]):
            best[mask] = (size, expr)

    for expr, mask in preds.items():
        offer(mask, 1, expr)
    items = sorted(preds.items())
    for i, (left, lmask) in enumerate(items):
        for right, rmask in items[i + 1:]:
            offer(lmask & rmask, 2, f'[{left}] and [{right}]')
            offer(lmask | rmask, 2, f'[{left}] or [{right}]')
    labels = [str(row.get(id_field, i)) if id_field else str(i) for i, row in enumerate(rows)]
    scored = []
    for mask, (size, expr) in best.items():
        tp, fp = (mask & want).bit_count(), (mask & ~want).bit_count()
        fn = (want & ~mask).bit_count()
        tn = n - tp - fp - fn
        denom = ((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)) ** 0.5
        score = (tp * tn - fp * fn) / denom if denom else 0.0
        scored.append((-score, size, expr, mask, tp, fp, fn))
    scored.sort(key=lambda item: item[:3])
    results = []
    for neg, size, expr, mask, tp, fp, fn in scored[:top]:
        fp_ids = [labels[i] for i in range(n) if mask >> i & 1 and not want >> i & 1]
        fn_ids = [labels[i] for i in range(n) if want >> i & 1 and not mask >> i & 1]
        results.append({'expr': expr, 'predicates': size, 'mcc': round(-neg, 6),
                        'tp': tp, 'fp': fp, 'fn': fn,
                        'fp_ids': fp_ids[:max_ids], 'fn_ids': fn_ids[:max_ids],
                        'fp_ids_total': fp, 'fn_ids_total': fn,
                        'fp_ids_omitted': max(0, fp - max_ids),
                        'fn_ids_omitted': max(0, fn - max_ids),
                        'fp_ids_truncated': fp > max_ids,
                        'fn_ids_truncated': fn > max_ids})
    return {'schema': 'xprobe.explain.v1', 'rows': n, 'target_rows': want.bit_count(),
            'predicate_count': len(preds), 'candidate_count': len(best),
            'scope': 'in-sample description; apply to new records before trusting',
            'results': results}


def _explain_cli(args, parser):
    import sys
    if (args.target is None) == (args.target_differs is None):
        parser.error("--explain needs exactly one of --target / --target-differs")
    text = sys.stdin.read() if args.explain == '-' else Path(args.explain).read_text(encoding='utf-8')
    text = text.strip()
    try:
        data = json.loads(text)
        records = data if isinstance(data, list) else [data]
    except ValueError:
        records = [json.loads(line) for line in text.splitlines() if line.strip()]
    if args.target is not None:
        field, sep, literal = args.target.partition('=')
        if not sep:
            raise ValueError('--target must be FIELD=VALUE')
        target, skip = (field, json.loads(literal)), args.skip
    else:
        left, sep, right = args.target_differs.partition(',')
        if not sep:
            raise ValueError('--target-differs must be A,B')
        target = lambda row: row.get(left) != row.get(right)
        skip = args.skip + [left, right]
    report = explain_outcome(records, target, skip=skip, id_field=args.id_field, top=args.top)
    print(f"rows={report['rows']} target_rows={report['target_rows']} predicates={report['predicate_count']} ({report['scope']})")
    def format_ids(row, kind):
        shown = ','.join(row[kind + '_ids']) or '-'
        omitted = row[kind + '_ids_omitted']
        return shown + (f" (+{omitted} more)" if omitted else '')

    for rank, row in enumerate(report['results'], 1):
        print(f"{rank}. mcc={row['mcc']:.4f} tp={row['tp']} fp={row['fp']} fn={row['fn']}  {row['expr']}")
        if row['fp'] or row['fn']:
            print(f"   fp: {format_ids(row, 'fp')}  fn: {format_ids(row, 'fn')}")
    return 0 if report['results'] else 1



# --- CI helpers: JUnit annotations and portability -----------------------------
def _workflow_escape(text, *, prop=False):
    text = str(text).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if prop else text


def junit_annotations(root, *, max_annotations=50, max_message=300, level="error"):
    """GitHub workflow-command lines (``::error file=…,line=…,title=…::message``) per failed testcase.

    CI logs and artifacts are often unreadable for an agent, while check-run
    annotations are; printing these from a step makes failing test names and
    first message lines visible there. Unlike cases_from_junit this keeps the
    first line of the failure message (it is already in the job log). File and
    line come from the ``file``/``line`` attributes when present (pytest
    ``junit_family=xunit1``), otherwise from ``classname`` (``tests.test_x`` ->
    ``tests/test_x.py``). Supply a bounded ElementTree root.
    """
    if not isinstance(root, ET.Element):
        raise TypeError("JUnit requires an ElementTree root")
    _limit(max_annotations, "max_annotations")
    _limit(max_message, "max_message")
    if level not in ("error", "warning", "notice"):
        raise ValueError("level must be error, warning or notice")
    if root.tag not in ("testsuite", "testsuites"):
        raise ValueError("expected testsuite or testsuites")
    lines, failed = [], 0
    for case in root.iter("testcase"):
        bad = next((child for child in case if child.tag in ("failure", "error")), None)
        if bad is None:
            continue
        failed += 1
        if len(lines) == max_annotations:
            continue
        classname, name = case.get("classname", ""), case.get("name", "")
        module = classname
        head, _, last = classname.rpartition(".")
        if head and last[:1].isupper():  # pytest: "pkg.test_mod.TestClass" for methods, "pkg.test_mod" for functions
            module = head
        path = case.get("file") or (module.replace(".", "/") + ".py" if module else "")
        message = (bad.get("message") or (bad.text or "")).strip().splitlines()
        first = message[0][:max_message] if message else bad.tag
        props = [f"file={_workflow_escape(path, prop=True)}"] if path else []
        if case.get("line", "").isdigit():
            props.append(f"line={int(case.get('line')) + 1}")
        props.append("title=" + _workflow_escape(f"{classname}::{name}" if classname else name, prop=True))
        lines.append(f"::{level} {','.join(props)}::{_workflow_escape(first)}")
    if failed > len(lines):
        lines.append(f"::{level} title=junit::{failed - len(lines)} more failing testcase(s) not annotated")
    return lines


# Modules a "min_python" interpreter lacks, and modules removed from newer ones (3.12 / 3.13).
_ADDED_IN = {"tomllib": (3, 11), "wsgiref.types": (3, 11), "zoneinfo": (3, 9), "graphlib": (3, 9)}
_REMOVED_IN = {**{m: (3, 12) for m in ("distutils", "imp", "asynchat", "asyncore", "smtpd")},
               **{m: (3, 13) for m in ("aifc", "audioop", "cgi", "cgitb", "chunk", "crypt", "imghdr", "lib2to3",
                                       "mailcap", "msilib", "nis", "nntplib", "ossaudiodev", "pipes", "sndhdr",
                                       "spwd", "sunau", "telnetlib", "uu", "xdrlib")}}
_PORTABILITY_ERRORS = ("too_new", "removed", "unparsable")
_PORTABILITY_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "build", "dist", ".tox"}


def _walk_import_guards(tree):
    """Yield nodes in ast.walk order with inherited import-guard status."""
    from collections import deque

    pending = deque([(tree, False)])
    while pending:
        node, guarded = pending.popleft()
        yield node, guarded
        bodies = []
        if not guarded and isinstance(node, ast.Try):
            names = set()
            for handler in node.handlers:
                kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
                names |= {getattr(k, "id", getattr(k, "attr", None)) for k in kinds if k is not None}
                if handler.type is None:
                    names.add("ImportError")
            if names & {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}:
                bodies = node.body
        elif not guarded and isinstance(node, ast.If) and any(isinstance(n, ast.Attribute) and n.attr == "version_info"
                                              for n in ast.walk(node.test)):
            bodies = node.body + node.orelse
        guarded_children = {id(child) for child in bodies}
        pending.extend((child, guarded or id(child) in guarded_children)
                       for child in ast.iter_child_nodes(node))


_SUBPROCESS_TEXT = {"run", "check_output", "Popen", "call", "check_call"}


def _locale_io(node):
    """Why a call decodes or encodes text with the locale encoding (cp1252 on Windows), or None."""
    if not isinstance(node, ast.Call) or any(k.arg == "encoding" for k in node.keywords):
        return None
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    owner = getattr(func.value, "id", None) if isinstance(func, ast.Attribute) else None
    if name == "read_text" and isinstance(func, ast.Attribute) and not node.args:
        return "read_text() without encoding="
    if name == "write_text" and isinstance(func, ast.Attribute) and len(node.args) < 2:
        return "write_text() without encoding="
    builtin = isinstance(func, ast.Name)
    if name == "open" and (builtin or owner == "io") and len(node.args) < 4:
        mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
        if mode is None or (isinstance(mode, ast.Constant) and isinstance(mode.value, str) and "b" not in mode.value):
            return "open() in text mode without encoding="
    if name in _SUBPROCESS_TEXT and (builtin or owner == "subprocess"):
        if any(k.arg in ("text", "universal_newlines") and isinstance(k.value, ast.Constant) and k.value.value
               for k in node.keywords):
            return f"{name}(text=True) without encoding="
    return None


def portability_findings(root=".", *, min_python=None, max_python=(3, 14), locale_io=False,
                         undecodable=False, encoding="cp1252", max_files=5000):
    """Python sources that break on an older/newer interpreter or a non-UTF-8 Windows locale.

    Reports, per file and line (static, via ast; nothing is imported or executed):

    * ``too_new``: imports of stdlib modules newer than ``min_python`` (tomllib on 3.10);
    * ``removed``: imports of modules removed by ``max_python`` (distutils, cgi, ...);
    * ``unparsable``: files that are not UTF-8 Python;
    * ``locale_io`` (opt-in, a lint: only non-ASCII data breaks): ``read_text()``,
      ``write_text()``, text ``open()`` and ``subprocess`` ``text=True`` without
      ``encoding=``, which use cp1252 on Windows runners;
    * ``undecodable`` (opt-in): bytes ``encoding`` cannot decode, which break when
      such a call reads the file.

    Imports inside ``try``/``except ImportError`` or ``if sys.version_info`` are guarded
    and not reported. ``min_python=None`` takes ``[project].requires-python = ">=X.Y"``
    from ``root``'s pyproject.toml, else 3.10.
    """
    source = "argument"
    if min_python is None:
        min_python, source = (3, 10), "default"
        project = Path(root) / "pyproject.toml"
        if project.is_file():
            import tomllib

            try:
                with project.open("rb") as stream:
                    metadata = tomllib.load(stream).get("project")
            except ValueError:  # Invalid TOML or UTF-8.
                metadata = None
            requirement = metadata.get("requires-python") if isinstance(metadata, dict) else None
            found = re.match(r"\s*>=\s*(\d+)\.(\d+)", requirement) if isinstance(requirement, str) else None
            if found:
                min_python, source = (int(found.group(1)), int(found.group(2))), "pyproject.toml"
    for name, value in (("min_python", min_python), ("max_python", max_python)):
        if not (isinstance(value, tuple) and len(value) == 2 and all(type(v) is int for v in value)):
            raise ValueError(name + " must be a (major, minor) tuple")
    _limit(max_files, "max_files")
    findings, scanned, truncated = [], 0, False
    base = Path(root)
    paths = [base] if base.is_file() else sorted(
        p for p in base.rglob("*.py") if not any(part in _PORTABILITY_SKIP for part in p.relative_to(base).parts))
    for path in paths:
        if scanned == max_files:
            truncated = True
            break
        scanned += 1
        label = path.name if base.is_file() else path.relative_to(base).as_posix()
        data = path.read_bytes()
        if undecodable:
            for number, line in enumerate(data.splitlines(), 1):
                try:
                    line.decode(encoding)
                except UnicodeDecodeError as error:
                    findings.append({"path": label, "line": number, "kind": "undecodable",
                                     "detail": f"byte 0x{line[error.start]:02x} is not {encoding}"})
        try:
            tree = ast.parse(data.decode("utf-8"), filename=label)
        except (SyntaxError, UnicodeDecodeError) as error:
            findings.append({"path": label, "line": getattr(error, "lineno", None) or 1, "kind": "unparsable",
                             "detail": type(error).__name__})
            continue
        for node, guarded in _walk_import_guards(tree):
            if locale_io and (why := _locale_io(node)):
                findings.append({"path": label, "line": node.lineno, "kind": "locale_io", "detail": why})
                continue
            if isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                modules = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            else:
                continue
            if guarded:
                continue
            for top in dict.fromkeys(module.split(".")[0] for module in modules):
                removed = _REMOVED_IN.get(top)
                if removed and removed <= max_python:
                    findings.append({"path": label, "line": node.lineno, "kind": "removed",
                                     "detail": f"{top} was removed in {removed[0]}.{removed[1]}"})
            for module in modules:
                added = _ADDED_IN.get(module)
                if added and added > min_python:
                    findings.append({"path": label, "line": node.lineno, "kind": "too_new",
                                     "detail": f"{module} is stdlib from {added[0]}.{added[1]}; "
                                               f"min_python is {min_python[0]}.{min_python[1]}"})
    findings.sort(key=lambda f: (f["path"], f["line"]))
    return {"schema": "xprobe.portability.v1", "min_python": list(min_python),
            "min_python_source": source, "max_python": list(max_python),
            "encoding": encoding, "files": scanned, "truncated": truncated, "findings": findings}



# --- emoji: sequences, inventory and reverse lookup (stdlib only) --------------
# Extended_Pictographic (UTS #51 / emoji-data.txt), the code points an emoji
# sequence may start from. The property includes reserved blocks, so the table
# stays valid as new emoji are assigned; tests compare it with Node's
# \p{Extended_Pictographic} for every code point.
_EXT_PICT_UNICODE = "16.0"  # Unicode 17 narrowed the property; this wider table is a superset of it
_EXT_PICT = ("a9 ae 203c 2049 2122 2139 2194-2199 21a9-21aa 231a-231b 2328 2388 23cf 23e9-23f3 "
             "23f8-23fa 24c2 25aa-25ab 25b6 25c0 25fb-25fe 2600-2605 2607-2612 2614-2685 2690-2705 "
             "2708-2712 2714 2716 271d 2721 2728 2733-2734 2744 2747 274c 274e 2753-2755 2757 "
             "2763-2767 2795-2797 27a1 27b0 27bf 2934-2935 2b05-2b07 2b1b-2b1c 2b50 2b55 3030 303d "
             "3297 3299 1f000-1f0ff 1f10d-1f10f 1f12f 1f16c-1f171 1f17e-1f17f 1f18e 1f191-1f19a "
             "1f1ad-1f1e5 1f201-1f20f 1f21a 1f22f 1f232-1f23a 1f23c-1f23f 1f249-1f3fa 1f400-1f53d "
             "1f546-1f64f 1f680-1f6ff 1f774-1f77f 1f7d5-1f7ff 1f80c-1f80f 1f848-1f84f 1f85a-1f85f "
             "1f888-1f88f 1f8ae-1f8ff 1f90c-1f93a 1f93c-1f945 1f947-1faff 1fc00-1fffd")


def _emoji_class():
    parts = []
    for item in _EXT_PICT.split():
        lo, _, hi = item.partition("-")
        parts.append("\\U%08x" % int(lo, 16) + ("-\\U%08x" % int(hi, 16) if hi else ""))
    return "[" + "".join(parts) + "]"


_PICT = _emoji_class()
_EMOJI_MOD = "[\\U0001F3FB-\\U0001F3FF]"
_EMOJI_ELEMENT = _PICT + "(?:\\uFE0F|" + _EMOJI_MOD + ")?"
_EMOJI_RE = re.compile(
    "[\\U0001F1E6-\\U0001F1FF]{2}"                      # flag: two regional indicators
    "|[0-9#*]\\uFE0F?\\u20E3"                            # keycap
    "|\\U0001F3F4[\\U000E0020-\\U000E007E]+\\U000E007F"  # tag sequence (subdivision flag)
    "|" + _EMOJI_ELEMENT + "(?:\\u200D" + _EMOJI_ELEMENT + ")*")
_PICT_RE = re.compile(_PICT)


def emoji_identity(sequence):
    """Comparison form: without U+FE0F, so a heading's "\\u2764\\ufe0f" and "\\u2764" are one emoji."""
    return sequence.replace("\ufe0f", "")


def _toon_provider():
    """Ironmate's pinned json_structure beside this file (vendor/ here, or a sibling when xprobe is vendored)."""
    from runpy import run_path

    here = Path(__file__).resolve().parent
    source = next((p for p in (here / "vendor/json_structure.py", here / "json_structure.py") if p.is_file()), None)
    if source is None:
        raise RuntimeError("TOON needs Ironmate's pinned json_structure.py (and toon_format) beside xprobe")
    return run_path(str(source))


def load_emoji_names(path):
    """identity -> name from QueRyu's 📜 ``emoji_names.toon`` (``queryu.emoji-names/1``) or a plain object.

    ``.toon`` is read by Ironmate's ``parse_toon`` vendored beside xprobe; any other file is stdlib JSON.
    """
    text = Path(path).read_text(encoding="utf-8")
    data = _toon_provider()["parse_toon"](text) if Path(path).suffix == ".toon" else json.loads(text)
    names = data.get("names") if isinstance(data, dict) and data.get("schema") == "queryu.emoji-names/1" else data
    if not isinstance(names, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in names.items()):
        raise ValueError(f"{path}: expected queryu.emoji-names/1 or an object of emoji -> name")
    return {emoji_identity(k): v for k, v in names.items()}


_EMOJI_PARTS = {"\U0001F3FB": "light skin tone", "\U0001F3FC": "medium-light skin tone",
                "\U0001F3FD": "medium skin tone", "\U0001F3FE": "medium-dark skin tone",
                "\U0001F3FF": "dark skin tone", "\U0001F9B0": "red hair", "\U0001F9B1": "curly hair",
                "\U0001F9B3": "white hair", "\U0001F9B2": "bald"}


def emoji_name(sequence, names=None):
    """A readable name from stdlib data: component names joined by " + ".

    Flags become ``FLAG JP``, keycaps ``KEYCAP #``, subdivision flags ``FLAG gbsct``.
    unicodedata only names single code points (its version is ``unicodedata.unidata_version``),
    so a ZWJ sequence such as woman technologist reads ``WOMAN + PERSONAL COMPUTER``.
    ``names`` (identity -> name, e.g. ``load_emoji_names("emoji_names.toon")`` from QueRyu)
    is tried first, with skin-tone/hair variants named from their base (CLDR pattern).
    """
    if names:
        key = emoji_identity(sequence)
        if key in names:
            return names[key]
        base = "\u200d".join(p for p in "".join(c for c in key if c not in _EMOJI_PARTS).split("\u200d") if p)
        parts = [_EMOJI_PARTS[c] for c in key if c in _EMOJI_PARTS]
        if parts and base in names:
            return names[base] + ": " + ", ".join(dict.fromkeys(parts))
    chars = [c for c in sequence if c not in "\ufe0f\u200d"]
    if len(chars) == 2 and all("\U0001F1E6" <= c <= "\U0001F1FF" for c in chars):
        return "FLAG " + "".join(chr(ord(c) - 0x1F1E6 + 65) for c in chars)
    if chars and chars[-1] == "\u20e3":
        return "KEYCAP " + chars[0]
    if chars and chars[0] == "\U0001F3F4" and len(chars) > 2 and chars[-1] == "\U000E007F":
        return "FLAG " + "".join(chr(ord(c) - 0xE0000) for c in chars[1:-1])
    return " + ".join(unicodedata.name(c, "U+%04X" % ord(c)) for c in chars)


def emoji_sequences(text, names=None):
    """Emoji sequences in ``text`` with offsets: flags, keycaps, tag flags, modifiers, ZWJ sequences.

    Each row has ``emoji`` (as written), ``identity`` (without U+FE0F), ``kind``
    (single/modified/zwj/flag/keycap/tag), ``start``/``end`` (str offsets) and ``name``.
    The grammar is UTS #51's possible-emoji shape over Extended_Pictographic, so it
    also accepts non-RGI combinations; text-default symbols such as (c) count only
    with U+FE0F.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    rows = []
    for match in _EMOJI_RE.finditer(text):
        seq = match.group()
        if len(seq) == 1 and ord(seq) < 0x1F000 and not unicodedata.category(seq).startswith("So"):
            continue
        if len(seq) == 1 and ord(seq) < 0x2190 and not text[match.end():match.end() + 1] == "\ufe0f":
            continue  # (c) (r) !! ?! TM i stay text unless followed by VS16 (handled by the grammar)
        kind = ("flag" if "\U0001F1E6" <= seq[0] <= "\U0001F1FF" else
                "keycap" if seq.endswith("\u20e3") else
                "tag" if seq.endswith("\U000E007F") else
                "zwj" if "\u200d" in seq else
                "modified" if any("\U0001F3FB" <= c <= "\U0001F3FF" for c in seq) else "single")
        rows.append({"emoji": seq, "identity": emoji_identity(seq), "kind": kind,
                     "start": match.start(), "end": match.end(), "name": emoji_name(seq, names)})
    return rows


def emoji_find(query, *, limit=20):
    """Single-code-point emoji whose Unicode name contains every word of ``query``.

    ``emoji_find("house")`` -> HOUSE BUILDING, HOUSE WITH GARDEN, ...; ``"flag jp"``
    returns the flag built from regional indicators. Names come from this
    interpreter's ``unicodedata`` (versions differ across Python releases).
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query is required")
    _limit(limit, "limit")
    words = query.upper().split()
    if len(words) == 2 and words[0] == "FLAG" and re.fullmatch(r"[A-Z]{2}", words[1]):
        flag = "".join(chr(0x1F1E6 + ord(c) - 65) for c in words[1])
        return [{"emoji": flag, "name": emoji_name(flag), "codepoints": ["U+%04X" % ord(c) for c in flag]}]
    rows = []
    for item in _EXT_PICT.split():
        lo, _, hi = item.partition("-")
        for code in range(int(lo, 16), int(hi or lo, 16) + 1):
            name = unicodedata.name(chr(code), "")
            if name and all(w in name for w in words):
                rows.append({"emoji": chr(code), "name": name, "codepoints": ["U+%04X" % code]})
    rows.sort(key=lambda r: (len(r["name"]), r["name"]))
    return rows[:limit]


def emoji_inventory(roots=(".",), *, max_files=5000, max_bytes=1_000_000, max_examples=3, names=None):
    """Which emoji appear where: counts per identity across one or more roots.

    Rows: ``identity``, ``count``, ``files``, ``forms`` (spellings with/without U+FE0F
    and their counts; two forms of one identity is a common heading inconsistency),
    ``name`` and the first ``max_examples`` ``path:line``. UTF-8 text files only;
    binary or undecodable files are skipped and counted.
    """
    roots = _scan_roots(roots, max_files=max_files, max_bytes=max_bytes, max_examples=max_examples)
    stats, tally = {}, {"files": 0, "skipped": 0, "truncated": False}
    for label, text in _scan_files(roots, tally, max_files=max_files, max_bytes=max_bytes, decode=_utf8_text):
        for number, line in enumerate(text.splitlines(), 1):
            for row in emoji_sequences(line, names):
                entry = stats.setdefault(row["identity"], {"identity": row["identity"], "count": 0,
                                                          "files": set(), "forms": {}, "name": row["name"],
                                                          "kind": row["kind"], "examples": []})
                entry["count"] += 1
                entry["files"].add(label)
                entry["forms"][row["emoji"]] = entry["forms"].get(row["emoji"], 0) + 1
                if len(entry["examples"]) < max_examples:
                    entry["examples"].append(f"{label}:{number}")
    rows = sorted(stats.values(), key=lambda e: (-e["count"], e["identity"]))
    for row in rows:
        row["files"] = len(row["files"])
    return {"schema": "xprobe.emoji-inventory.v1", "unicodedata": unicodedata.unidata_version,
            "files": tally["files"], "skipped": tally["skipped"], "truncated": tally["truncated"], "emoji": rows}


# Hidden text: characters that change what a reader, a reviewer or a model
# receives without showing on screen (prompt injection, Trojan Source, homoglyph
# spoofing, variation-selector smuggling). Matching is per code point and per
# word; nothing here decides intent, so every finding is a rule match to review.
_HIDDEN_LEVELS = ("low", "medium", "high")
_HIDDEN_RULES = {
    "tag_text": ("high", "Unicode tag characters outside an emoji subdivision flag; they spell invisible ASCII"),
    "variation_payload": ("high", "four or more variation selectors in a row; decoded as one byte per selector"),
    "bidi_control": ("high", "bidirectional embedding, override or isolate control (Trojan Source reordering)"),
    "homograph_url": ("high", "URL or domain name with IDN punycode homoglyph, mixed-script label or confusable character spoofing"),
    "zero_width": ("medium", "zero-width space, joiner, word joiner or BOM outside emoji and joining scripts"),
    "variation_selector": ("medium", "variation selector with no visible base, or repeated"),
    "invisible_format": ("medium", "other invisible format character or blank-looking filler letter"),
    "mixed_script": ("medium", "one word mixing Latin, Cyrillic, Greek, Armenian or Cherokee letters (homoglyphs)"),
    "bidi_mark": ("low", "LRM/RLM/ALM direction mark; normal inside right-to-left text"),
    "soft_hyphen": ("low", "soft hyphen: invisible unless the line breaks there; splits keywords"),
    "private_use": ("low", "private-use code point (icon fonts, or text only some fonts show)"),
}
_BIDI_OPEN = {"\u202a": "pdf", "\u202b": "pdf", "\u202d": "pdf", "\u202e": "pdf",
              "\u2066": "pdi", "\u2067": "pdi", "\u2068": "pdi"}
_BIDI_CLOSE = {"\u202c": "pdf", "\u2069": "pdi"}
_BIDI_MARKS = "\u200e\u200f\u061c"
_ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff\u180e"
_JOINERS = "\u200c\u200d"
_FILLERS = "\u115f\u1160\u3164\uffa0\u2800\u034f\u17b4\u17b5"  # Hangul fillers, braille blank, CGJ, Khmer
_SHOWN_FORMAT = set("\u0600\u0601\u0602\u0603\u0604\u0605\u06dd\u070f\u0890\u0891\u08e2\U000110bd\U000110cd")
_HOMOGLYPH_SCRIPTS = ("LATIN", "CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE")
_UNJOINED_SCRIPTS = _HOMOGLYPH_SCRIPTS + ("CJK", "HIRAGANA", "KATAKANA", "HANGUL", "DIGIT")
_TAG_FLAG_RE = re.compile("\U0001F3F4[\U000E0030-\U000E0039\U000E0061-\U000E007A]{3,7}\U000E007F")
_WORD_RE = re.compile(r"[^\W\d_]+")
_CONFUSABLE_URL_CHARS = {
    "\uff0e": "FULLWIDTH FULL STOP", "\u3002": "IDEOGRAPHIC FULL STOP", "\uff61": "HALFWIDTH IDEOGRAPHIC FULL STOP",
    "\u2044": "FRACTION SLASH", "\u2215": "DIVISION SLASH", "\uff0f": "FULLWIDTH SOLIDUS",
    "\uff20": "FULLWIDTH COMMERCIAL AT", "\uff1a": "FULLWIDTH COLON", "\u037e": "GREEK QUESTION MARK",
}
# Deliberately small subset of Unicode confusables (UTS #39): whole-script
# detection requires every letter to resemble ASCII, not just a Cyrillic TLD.
# This is a heuristic, not the complete Unicode skeleton or a brand allowlist.
_ASCII_CONFUSABLE_LETTERS = frozenset("аеорсхуіјѕӏαιορϲ")
_URL_CANDIDATE_RE = re.compile(
    r"(?:[A-Za-z][A-Za-z0-9+.-]*://|(?<![\w.-])[\w-]+(?:[.\uff0e\u3002\uff61][\w-]+)+)"
    r"[^\s<>\"']*"
)


def hidden_text_rules():
    """{kind: {'severity', 'about'}} for the hidden-text rules, maximum severity, most severe first."""
    return {kind: {"severity": level, "about": about} for kind, (level, about) in _HIDDEN_RULES.items()}


def _selector(char):
    code = ord(char)
    return 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF


def _script(char):
    words = unicodedata.name(char, "").split()
    while words and words[0] in ("FULLWIDTH", "HALFWIDTH"):
        words = words[1:]
    return words[0] if words else ""


def _codepoints(text, limit=16):
    return ["U+%04X" % ord(c) for c in text[:limit]]


def _hidden_rules(kinds, min_severity):
    if min_severity not in _HIDDEN_LEVELS:
        raise ValueError("min_severity must be one of " + ", ".join(_HIDDEN_LEVELS))
    if isinstance(kinds, str):
        kinds = [kinds]
    selected = set(_HIDDEN_RULES) if kinds is None else set(kinds)
    unknown = sorted(selected - set(_HIDDEN_RULES))
    if unknown:
        raise ValueError("unknown hidden-text kind(s): " + ", ".join(unknown))
    floor = _HIDDEN_LEVELS.index(min_severity)
    return {k for k in selected if _HIDDEN_LEVELS.index(_HIDDEN_RULES[k][0]) >= floor}


def _hidden(text, rules, bom=True, end="text", min_severity="low"):
    found = []

    def add(kind, start, end, detail, **extra):
        severity = extra.pop("severity", _HIDDEN_RULES[kind][0])
        if kind in rules and _HIDDEN_LEVELS.index(severity) >= _HIDDEN_LEVELS.index(min_severity):
            found.append({"kind": kind, "severity": severity, "start": start, "end": end,
                          "codepoints": _codepoints(text[start:end]), "length": end - start,
                          "detail": detail, **extra})

    emoji = set()
    for match in _EMOJI_RE.finditer(text):
        if not match.group().endswith("\U000E007F"):
            emoji.update(range(match.start(), match.end()))
    for match in _TAG_FLAG_RE.finditer(text):
        emoji.update(range(match.start(), match.end()))
    stack, i, n = [], 0, len(text)
    while i < n:
        char, code = text[i], ord(text[i])
        if 0xE0000 <= code <= 0xE007F and i not in emoji:
            j = i
            while j < n and 0xE0000 <= ord(text[j]) <= 0xE007F and j not in emoji:
                j += 1
            hidden = "".join(chr(ord(c) - 0xE0000) for c in text[i:j] if 0xE0020 <= ord(c) <= 0xE007E)
            add("tag_text", i, j, "%d tag character(s)" % (j - i), decoded=hidden)
            i = j
            continue
        if _selector(char):
            if i in emoji and i + 1 < n and _selector(text[i + 1]):
                i += 1  # the first selector is the emoji's VS16; the run starts after it
            j = i
            while j < n and _selector(text[j]):
                j += 1
            if j - i >= 4:
                data = bytes(ord(c) - 0xFE00 if ord(c) <= 0xFE0F else ord(c) - 0xE0100 + 16 for c in text[i:j])
                add("variation_payload", i, j, "%d selector(s) in a row" % (j - i),
                    decoded=data.decode("utf-8", "backslashreplace"))
            elif j - i > 1:
                add("variation_selector", i, j, "%d selector(s) in a row" % (j - i))
            elif i not in emoji and i and _selector(text[i - 1]):
                add("variation_selector", i, j, "selector after the emoji's own selector")
            elif i not in emoji and (not i or unicodedata.category(text[i - 1])[0] in "ZC"):
                add("variation_selector", i, j, "no visible base before the selector")
            i = j
            continue
        if i in emoji:
            i += 1
            continue
        if char in _BIDI_OPEN:
            add("bidi_control", i, i + 1, unicodedata.name(char))
            if "bidi_control" in rules:
                stack.append((_BIDI_OPEN[char], found[-1]))
        elif char in _BIDI_CLOSE:
            if stack and stack[-1][0] == _BIDI_CLOSE[char]:
                stack.pop()
            add("bidi_control", i, i + 1, unicodedata.name(char))
        elif char in "\n\r\u2028\u2029\x85":
            for _, row in stack:
                row["detail"] += ", not closed before end of line"
            stack = []
        elif char in _BIDI_MARKS:
            add("bidi_mark", i, i + 1, unicodedata.name(char, "ARABIC LETTER MARK"))
        elif char in _ZERO_WIDTH:
            if char == "\ufeff" and i == 0 and bom:
                i += 1
                continue
            j = i
            while j < n and text[j] in _ZERO_WIDTH and j not in emoji:
                j += 1
            left, right = text[i - 1] if i else "", text[j] if j < n else ""
            joined = (j - i == 1 and char in _JOINERS and left and right
                      and unicodedata.category(left)[0] in "LM" and unicodedata.category(right)[0] in "LM"
                      and _script(left) not in _UNJOINED_SCRIPTS)
            if not joined:
                add("zero_width", i, j, ", ".join(dict.fromkeys(unicodedata.name(c) for c in text[i:j])))
            i = j
            continue
        elif char == "\u00ad":
            add("soft_hyphen", i, i + 1, "SOFT HYPHEN")
        elif char in _FILLERS or (unicodedata.category(char) == "Cf" and char not in _SHOWN_FORMAT):
            add("invisible_format", i, i + 1, unicodedata.name(char, "U+%04X" % code))
        elif unicodedata.category(char) == "Co":
            j = i
            while j < n and unicodedata.category(text[j]) == "Co":
                j += 1
            add("private_use", i, j, "%d private-use code point(s)" % (j - i))
            i = j
            continue
        i += 1
    for _, row in stack:
        row["detail"] += ", not closed before end of " + end
    if "mixed_script" in rules:
        for match in _WORD_RE.finditer(text):
            start, word = match.start(), match.group()
            if start and text[start - 1] == "\\":
                start, word = start + 1, word[1:]  # "\\n\u0421..." in JSON/source: the n is an escape
            scripts = [_script(c) for c in word]
            present = [s for s in _HOMOGLYPH_SCRIPTS if s in scripts]
            if len(present) > 1:
                major = max(present, key=scripts.count)
                odd = [c for c, s in zip(word, scripts) if s in present and s != major]
                add("mixed_script", start, match.end(), "+".join(present) + " in one word",
                    word=word, odd=_codepoints("".join(odd)))
    if "homograph_url" in rules:
        for match in _URL_CANDIDATE_RE.finditer(text):
            url_text = match.group().rstrip(".,;!)]}")
            u_start, u_end = match.start(), match.start() + len(url_text)
            # Keep the authority separate from the path, query and fragment.
            # Inspect userinfo too: google.com⁄@evil.com disguises the boundary.
            authority = url_text.split("://", 1)[-1]
            authority = re.split(r"[/?#\\]", authority, maxsplit=1)[0]
            host_part = authority.rsplit("@", 1)[-1]
            if host_part.startswith("["):  # bracketed IPv6, including a port
                continue
            host_part = host_part.split(":", 1)[0]
            labels = re.split(r"[.\uff0e\u3002\uff61]", host_part)
            decoded_labels, label_is_puny, label_scripts = [], [], []
            for label in labels:
                dec_label, is_puny = label, False
                if label.lower().startswith("xn--"):
                    try:
                        dec_label = label.lower().encode("ascii").decode("idna")
                        is_puny = True
                    except UnicodeError:
                        pass
                decoded_labels.append(dec_label)
                label_is_puny.append(is_puny)
                label_scripts.append({_script(c) for c in dec_label if c.isalpha()})
            full_decoded = ".".join(decoded_labels)
            for char, name in _CONFUSABLE_URL_CHARS.items():
                if char in authority:
                    # IDNA explicitly accepts these three dot aliases. Retain
                    # spelling diagnostics without treating them as an attack.
                    level = "medium" if char in "\uff0e\u3002\uff61" else "high"
                    add("homograph_url", u_start, u_end,
                        f"confusable character {name} (U+{ord(char):04X}) in URL authority",
                        decoded=full_decoded, severity=level)
            for label, dec, is_puny, scripts in zip(labels, decoded_labels, label_is_puny, label_scripts):
                present = [s for s in _HOMOGLYPH_SCRIPTS if s in scripts]
                prefix = f"Punycode label {label!r} decodes to " if is_puny else "Domain label "
                if len(present) > 1:
                    add("homograph_url", u_start, u_end,
                        f"{prefix}mixed-script {dec!r} ({'+'.join(present)})",
                        decoded=full_decoded)
                elif (len(present) == 1 and "LATIN" not in scripts
                      and all(c.lower() in _ASCII_CONFUSABLE_LETTERS
                              or c in "0123456789-" for c in dec)):
                    add("homograph_url", u_start, u_end,
                        f"{prefix}{present[0].capitalize()} {dec!r} resembles ASCII letters",
                        decoded=full_decoded)
    return sorted(found, key=lambda f: (f["start"], f["kind"]))


def hidden_text(text, *, kinds=None, min_severity="low"):
    """Rule matches for invisible or deceptive characters in ``text``.

    Each row has ``kind`` (see ``hidden_text_rules()``), ``severity``,
    ``start``/``end`` (str offsets), ``codepoints`` (first 16), ``length`` and
    ``detail``; ``tag_text`` and ``variation_payload`` add ``decoded`` (the hidden
    ASCII, or the bytes as UTF-8 with ``\\x`` escapes; an emoji's own VS16 is not
    counted as the first byte), ``mixed_script`` adds ``word`` and the minority ``odd``
    code points. ``homograph_url`` adds the decoded host; IDNA dot aliases
    are medium spelling advisories, other URL findings are high. Emoji ZWJ
    sequences, VS15/VS16 after a base, valid subdivision flags, a leading BOM and ZWJ/ZWNJ between letters of joining scripts are not
    reported. ``kinds`` selects rules; ``min_severity`` drops lower ones.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return _hidden(text, _hidden_rules(kinds, min_severity), min_severity=min_severity)


def strip_hidden(text, *, kinds=None, min_severity="low"):
    """``text`` without the characters ``hidden_text`` reports (``mixed_script`` words and ``homograph_url`` are kept).

    Use before handing untrusted text to a model or a reviewer; the report from
    ``hidden_text`` is what to log, since stripping alone hides that anything was there.
    """
    drop = set()
    for row in hidden_text(text, kinds=kinds, min_severity=min_severity):
        if row["kind"] not in ("mixed_script", "homograph_url"):
            drop.update(range(row["start"], row["end"]))
    return "".join(c for i, c in enumerate(text) if i not in drop)


def hidden_text_scan(roots=(".",), *, kinds=None, min_severity="medium", max_files=5000,
                     max_bytes=1_000_000, max_findings=1000):
    """``hidden_text`` over UTF-8 files under one or more roots, with ``path``/``line``/``column``.

    Binary, oversized and undecodable files are skipped and counted. ``counts``
    covers every finding even when ``findings`` is cut at ``max_findings``
    (``truncated`` is then true).
    """
    rules = _hidden_rules(kinds, min_severity)
    roots = _scan_roots(roots, max_files=max_files, max_bytes=max_bytes, max_findings=max_findings)
    report = {"schema": "xprobe.hidden-text.v1", "min_severity": min_severity, "files": 0,
              "skipped": 0, "truncated": False, "counts": {}, "findings": []}
    for label, text in _scan_files(roots, report, max_files=max_files, max_bytes=max_bytes, decode=_utf8_text):
        for number, line in enumerate(text.split("\n"), 1):
            for row in _hidden(line, rules, bom=number == 1, end="line", min_severity=min_severity):
                _add_finding(report, row, label, number, max_findings)
    return report


def _read_junit_root(path, *, max_bytes, xml_source=None):
    """Read through one trusted Ironmate source; no XML parser fallback."""
    from runpy import run_path

    _limit(max_bytes, "max_bytes")
    source = Path(xml_source) if xml_source is not None else Path(__file__).resolve().parent / "vendor/xml_structure.py"
    if not source.is_file():
        raise RuntimeError("Ironmate XML provider unavailable; supply its pinned source with --xml-source")
    provider = run_path(str(source.resolve()))
    parse, ceiling = provider.get("parse_xml_element"), provider.get("MAX_XML_BYTES")
    if not callable(parse) or type(ceiling) is not int or ceiling <= 0:
        raise RuntimeError("invalid Ironmate XML provider")
    with Path(path).open("rb") as stream:
        data = stream.read(min(max_bytes, ceiling) + 1)
    return parse(data, max_bytes=max_bytes)


def _junit_cli(path, *, max_bytes, max_cases, repository, commit_sha, report_id, output=None, xml_source=None):
    """Import a local JUnit file and preserve the JSON/exit contract in both CLIs."""
    import os
    import sys
    import tempfile

    def failure(code, error, status, message=None):
        payload = {"ok": False, "code": code, "error": error, "exit": status}
        if message is not None:
            payload["message"] = message
        print(json.dumps(payload, ensure_ascii=True, sort_keys=True), file=sys.stderr)
        return status

    try:
        root = _read_junit_root(path, max_bytes=max_bytes, xml_source=xml_source)
        report = cases_from_junit(root, max_cases=max_cases, repository=repository,
                                  commit_sha=commit_sha, report_id=report_id)
    except RuntimeError as error:
        return failure("provider_unavailable", type(error).__name__, 2, "Ironmate XML provider required")
    except OSError as error:
        return failure("io_error", type(error).__name__, 2)
    except (ValueError, LookupError) as error:
        return failure("invalid_input" if isinstance(error, ValueError) else "lookup",
                       type(error).__name__, 2)
    encoded = json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2) + "\n"
    if report["truncated"]:
        if output is None:
            sys.stdout.write(encoded)
        return failure("truncated", "truncated", 3,
                       "JUnit case limit reached; partial report was not published" if output is not None
                       else "JUnit case limit reached; partial report is on stdout")
    if output is not None:
        dest = Path(output)
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=f".{dest.name}.", dir=dest.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(encoded)
                os.replace(tmp, dest)
            except BaseException:
                os.unlink(tmp)
                raise
        except OSError as error:
            return failure("io_error", type(error).__name__, 2)
        return 0
    sys.stdout.write(encoded)
    return 0




def _print_cli_report(report, format):
    if format == "text":
        for key, value in report.items():
            print(key + ": " + json.dumps(value, ensure_ascii=True, sort_keys=True))
    else:
        print(json.dumps(report, ensure_ascii=True, sort_keys=True,
                         indent=None if format == "jsonl" else 2))


def main(argv=None):
    """Thin standalone entry point over the existing discovery/search APIs."""
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="Standalone read-only source inspection")
    parser.suggest_on_error = True  # 🤔 argparse 3.14+: "maybe you meant" for --symbol-kind / --min-severity; older Pythons ignore it
    parser.add_argument("--root", action="append", help="Directory or file; repeat --root to search several repositories")
    parser.add_argument("--max-bytes", type=int, default=1_000_000,help="Per-file byte limit (default: %(default)s); search/scan skip oversized files, --read-text/--junit/--symbols reject them")
    parser.add_argument("--max-matches", type=int, default=1000,help="Result limit (default: %(default)s) for matches, findings, symbols, references, emoji-find hits and JUnit cases")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--search", metavar="TEXT", help="Literal search; JSON match report by default (--brief for one line per match)")
    modes.add_argument("--preset", metavar="NAME", help="Search with a named built-in regex (--presets lists them)")
    modes.add_argument("--presets", action="store_true", help="List the named regexes")
    modes.add_argument("--symbols", metavar="PATH", help="Find Python definitions in a file or directory")
    modes.add_argument("--discover", action="store_true", help="Discover files under --root using --include conventions")
    modes.add_argument("--duplicate-symbols", action="store_true",
                       help="Group Python definition ASTs across --root values (0 clean, 1 candidates, 2 incomplete)")
    parser.add_argument("--duplicate-fingerprint", choices=("exact", "renamed"), default="exact",
                        help="--duplicate-symbols: retain exact names or normalize declared identifiers")
    modes.add_argument("--retired-import", action="append", metavar="NAME",
                       help="Find explicit references to an old dotted import name; repeat for OR (0 clean, 1 findings, 2 incomplete)")
    modes.add_argument("--call-reference", action="append", metavar="NAME",
                       help="Find exact Python call spellings; repeat for OR (0 clean, 1 findings, 2 incomplete)")
    parser.add_argument("--argument-pattern", action="append", metavar="GLOB",
                        help="--call-reference: select argument string constants; repeat for OR")
    parser.add_argument("--resolve-call-imports", action="store_true",
                        help="--call-reference: resolve unambiguous imported names through lexical scopes")
    parser.add_argument("--call-context", action="store_true",
                        help="--call-reference: annotate discarded results and lexical repetition clues (not runtime proof)")
    parser.add_argument("--python-code-call", action="append", metavar="NAME",
                        help="--retired-import: inspect literal Python -c source passed to this exact callable; repeat")
    parser.add_argument("--symbol-pattern", action="append", metavar="GLOB",
                        help="--symbols/--duplicate-symbols: short or lexical dotted name; repeat for OR, default '*'")
    parser.add_argument("--symbol-kind", action="append", choices=("class", "function", "async_function"),help="--symbols/--duplicate-symbols: only this kind; repeat for OR")
    parser.add_argument("--include", action="append", metavar="GLOB", help="Filename/path glob for search, discovery and scans; repeat for OR")
    parser.add_argument("--exclude-dir", action="append", metavar="GLOB", help="Additional directory exclusion")
    parser.add_argument("--include-hidden", action="store_true",help="Also look in hidden files for search, discovery and Python scans")
    parser.add_argument("--max-files", type=int, default=5000,help="File limit for --discover/--symbols/--duplicate-symbols/--retired-import/--call-reference (default: %(default)s)")
    parser.add_argument("--regex", action="store_true", help="--search TEXT is a regular expression")
    parser.add_argument("--normalize", metavar="STEPS", default="",
                        help="Comma list of " + ",".join(NORMALIZE_STEPS) + "; coordinates stay original")
    parser.add_argument("--brief", action="store_true", help="Compact line-oriented output for the selected mode")
    modes.add_argument("--factor-cases", action="store_true", help="Emit seeded factor-generation cases")
    parser.add_argument("--ignore-case", action="store_true", help="Search without case sensitivity")
    parser.add_argument("--category", help="Corpus category filter, such as git or json")
    parser.add_argument("--seed", type=int, default=0, help="Seed for corpus or factor generation")
    parser.add_argument("--count", type=int, help="Number of generated corpus or factor cases")
    parser.add_argument("--format", choices=("json", "jsonl", "text"), default="json",
                        help="Output format for search or factor reports; --corpus uses json or jsonl")
    modes.add_argument("--corpus", action="store_true", help="Show existing explained regression inputs; --count emits seeded samples instead")
    modes.add_argument("--junit", metavar="FILE",
                       help="Read JUnit failure identities as JSON; 0 complete, 2 invalid, 3 partial")
    parser.add_argument("--repository", help="Explicit owner/name for --junit provenance")
    parser.add_argument("--commit-sha", help="Full commit SHA for --junit provenance")
    parser.add_argument("--report-id", help="Unique job/report identity for --junit (default: junit)")
    parser.add_argument("--output", metavar="FILE",
                        help="Atomically write complete --junit JSON to FILE on exit 0 only (never on error/truncation)")
    modes.add_argument("--annotate-junit", metavar="FILE", help="Print ::error workflow commands for failed JUnit testcases")
    parser.add_argument("--xml-source", metavar="FILE", help="Trusted pinned Ironmate xml_structure.py for JUnit modes (default: vendor/xml_structure.py beside xprobe)")
    modes.add_argument("--emoji", action="store_true", help="Emoji used under --root: counts, spellings, files")
    modes.add_argument("--emoji-find", metavar="WORDS", help="Emoji whose Unicode name has these words (e.g. 'house', 'flag jp')")
    modes.add_argument("--emoji-explain", metavar="TEXT", help="Split TEXT into emoji sequences with names and code points")
    parser.add_argument("--emoji-names", metavar="FILE", help="Names table for --emoji/--emoji-explain (QueRyu emoji_names.toon)")
    modes.add_argument("--mojibake", action="store_true", help="Scan --root for Japanese mojibake findings; 1 if any")
    modes.add_argument("--read-text", dest="read_text_file", metavar="FILE",
                       help="Auto-decode FILE ('-' = stdin), repair known mojibake, and print readable UTF-8")
    parser.add_argument("--text-report", action="store_true",
                        help="With --read-text, return JSON with text, original decoded view and diagnostics")
    modes.add_argument("--hidden-text", action="store_true",
                       help="Invisible/deceptive characters under --root (tag text, bidi, zero-width, homoglyphs); 1 if any")
    modes.add_argument("--hidden-rules", action="store_true", help="List the --hidden-text rules and severities")
    modes.add_argument("--strip-hidden", metavar="FILE", help="Print FILE ('-' = stdin) without the characters --hidden-text reports")
    parser.add_argument("--min-severity", choices=_HIDDEN_LEVELS, help="--hidden-text: medium; --strip-hidden: low")
    parser.add_argument("--kinds", metavar="K1,K2", help="Only these --hidden-text/--strip-hidden rules")
    modes.add_argument("--portability", action="store_true", help="Sources that break on --min-python/--max-python; --windows-locale adds cp1252 I/O hints")
    parser.add_argument("--min-python", metavar="X.Y", help="Default: requires-python in ROOT/pyproject.toml, else 3.10")
    parser.add_argument("--max-python", default="3.14", metavar="X.Y",help="Newest Python for --portability (default: %(default)s)")
    parser.add_argument("--windows-locale", action="store_true",
                        help="With --portability, also list I/O without encoding= and non-cp1252 bytes (hints; exit unaffected)")
    modes.add_argument("--load", nargs=2, metavar=("KIND", "FILE"),
                       help="Print a toml|yaml|yaml-core file as JSON (TOML: tomllib; YAML: Node 26+ js-yaml)")
    modes.add_argument("--explain", metavar="FILE", help="Rank conditions explaining --target in a JSON array/JSONL file ('-' = stdin)")
    parser.add_argument("--target", metavar="FIELD=VALUE", help="Outcome for --explain; VALUE is a JSON literal")
    parser.add_argument("--target-differs", metavar="A,B", help="Outcome for --explain: fields A and B differ")
    parser.add_argument("--id", dest="id_field", help="Record field naming counterexamples")
    parser.add_argument("--skip", action="append", default=[], help="Field not used as a condition")
    parser.add_argument("--top", type=int, default=5,help="--explain: conditions ranked (default: %(default)s)")
    args = parser.parse_args(argv)
    if args.text_report and args.read_text_file is None:
        parser.error("--text-report requires --read-text")
    if args.xml_source is not None and args.junit is None and args.annotate_junit is None:
        parser.error("--xml-source requires a JUnit mode")
    if args.junit is not None:
        return _junit_cli(args.junit, max_bytes=args.max_bytes, max_cases=args.max_matches,
                          repository=args.repository, commit_sha=args.commit_sha,
                          report_id=args.report_id if args.report_id is not None else "junit",
                          output=args.output, xml_source=args.xml_source)
    if any(v is not None for v in (args.repository, args.commit_sha, args.report_id, args.output)):
        parser.error("--repository, --commit-sha, --report-id and --output require --junit")
    if args.python_code_call and not args.retired_import:
        parser.error("--python-code-call requires --retired-import")
    if args.argument_pattern and not args.call_reference:
        parser.error("--argument-pattern requires --call-reference")
    if args.resolve_call_imports and not args.call_reference:
        parser.error("--resolve-call-imports requires --call-reference")
    if args.call_context and not args.call_reference:
        parser.error("--call-context requires --call-reference")
    roots = args.root or ["."]
    try:
        if args.duplicate_symbols:
            report = duplicate_python_symbols(
                roots, patterns=args.symbol_pattern or ("*",),
                kinds=args.symbol_kind or ("function", "async_function"),
                include=args.include if args.include is not None else ("*.py",),
                exclude_dirs=_DEFAULT_EXCLUDE + tuple(args.exclude_dir or ()),
                include_hidden=args.include_hidden, max_files=args.max_files,
                max_bytes=args.max_bytes, max_symbols=args.max_matches,
                fingerprint_mode=args.duplicate_fingerprint)
            if args.brief:
                for group in report["groups"]:
                    for row in group["definitions"]:
                        print(f"{group['ast_sha256'][:12]} {row['root']}/{row['path']}:{row['line']}: {row['qualname']}")
                for scan in report["scans"]:
                    for key in ("errors", "skipped"):
                        for row in scan[key]:
                            print(f"{key}: {scan['path']}/{row['path']} ({row['reason']})", file=sys.stderr)
                    if scan["truncated"]:
                        print("truncated: " + scan["path"], file=sys.stderr)
                    if not scan["scanned"]:
                        print("no Python sources scanned: " + scan["path"], file=sys.stderr)
                    if scan.get("exact_only"):
                        print(f"exact-only definitions: {scan['path']} ({scan['exact_only']})", file=sys.stderr)
            else:
                print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2))
            return (2 if not report["complete"] or report["normalization_complete"] is False
                    else 1 if report["groups"] else 0)
        if args.retired_import or args.call_reference:
            scan = discover_import_references if args.retired_import else discover_call_references
            options = ({"names": args.retired_import, "python_code_calls": args.python_code_call or ()}
                       if args.retired_import else
                       {"names": args.call_reference, "argument_patterns": args.argument_pattern or (),
                        "resolve_imports": args.resolve_call_imports,
                        "include_context": args.call_context})
            reports = [scan(
                root, **options,
                include=args.include if args.include is not None else ("*.py",),
                exclude_dirs=_DEFAULT_EXCLUDE + tuple(args.exclude_dir or ()),
                include_hidden=args.include_hidden, max_files=args.max_files,
                max_bytes=args.max_bytes, max_references=args.max_matches) for root in roots]
            if args.brief:
                for report in reports:
                    prefix = report["path"] + "/" if len(reports) > 1 else ""
                    for row in report["references"]:
                        suffix = (" " + json.dumps(row["matched_literals"], ensure_ascii=True)
                                  if row.get("matched_literals") else "")
                        if row.get("context"):
                            info = row["context"]
                            suffix += (" [discarded]" if info["discarded_result"] else " [used]")
                            if info["try_body_with_handler"]:
                                suffix += " [try-handler]"
                            if info["lexical_loops"] or info["lexical_function_argument_sites"]:
                                suffix += " [lexical repetition clue]"
                        print(f"{prefix}{row['path']}:{row['line']}: {row['kind']} {row['name']}{suffix}")
                    for key in ("errors", "skipped"):
                        for row in report[key]:
                            print(f"{key}: {prefix}{row['path']} ({row['reason']})", file=sys.stderr)
                    if report["truncated"]:
                        print("truncated: " + report["path"], file=sys.stderr)
                    if not report["scanned"]:
                        print("no Python sources scanned: " + report["path"], file=sys.stderr)
            else:
                print(json.dumps(reports[0] if len(reports) == 1 else reports,
                                 ensure_ascii=True, sort_keys=True, indent=2))
            if any(r["errors"] or r["skipped"] or r["truncated"] or not r["scanned"] for r in reports):
                return 2
            return 1 if any(r["references"] for r in reports) else 0
        if args.discover or (args.symbols is not None and Path(args.symbols).is_dir()):
            if args.discover and len(roots) != 1:
                raise ValueError("file discovery takes one root")
            root = roots[0] if args.discover else args.symbols
            options = {"include": args.include if args.include is not None else (("*",) if args.discover else ("*.py",)),
                       "exclude_dirs": _DEFAULT_EXCLUDE + tuple(args.exclude_dir or ()),
                       "include_hidden": args.include_hidden, "max_files": args.max_files}
            report = (discover_files(root, **options) if args.discover else
                      discover_python(root, patterns=args.symbol_pattern or ("*",), kinds=args.symbol_kind or (),
                                      max_bytes=args.max_bytes, max_symbols=args.max_matches, **options))
            rows = report["files"] if args.discover else report["symbols"]
            if args.brief:
                for row in rows:
                    print(row if args.discover else f"{row['path']}:{row['line']}: {row['kind']} {row['qualname']}")
                for key in ("errors", "skipped"):
                    for row in report[key]:
                        print(f"{key}: {row['path']} ({row['reason']})", file=sys.stderr)
                if report["truncated"]:
                    print("truncated: raise --max-files/--max-matches", file=sys.stderr)
            else:
                print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2))
            return 2 if report["errors"] or report["skipped"] or report["truncated"] else (0 if rows else 1)
        if args.symbols is not None:
            _limit(args.max_bytes, "max_bytes")
            _limit(args.max_matches, "max_matches")
            path = Path(args.symbols)
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError("symbols input must be a regular file")
            with path.open("rb") as stream:
                source = stream.read(args.max_bytes + 1)
            if len(source) > args.max_bytes:
                raise ValueError("symbols input exceeds byte limit")
            rows = python_symbols(source, pattern=args.symbol_pattern or ("*",), kinds=args.symbol_kind or ())
            report = {"path": str(path), "symbols": rows[:args.max_matches],
                      "truncated": len(rows) > args.max_matches}
            if args.brief:
                for row in report["symbols"]:
                    print(f"{path}:{row['line']}: {row['kind']} {row['qualname']}")
                if report["truncated"]:
                    print("truncated: raise --max-matches")
            else:
                print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2))
            return 2 if report["truncated"] else (0 if rows else 1)
        if args.annotate_junit is not None:
            root = _read_junit_root(args.annotate_junit, max_bytes=args.max_bytes, xml_source=args.xml_source)
            for line in junit_annotations(root):
                print(line)
            return 0
        if args.emoji_find is not None or args.emoji_explain is not None:
            rows = (emoji_find(args.emoji_find, limit=args.max_matches) if args.emoji_find is not None
                    else emoji_sequences(args.emoji_explain,
                                         load_emoji_names(args.emoji_names) if args.emoji_names else None))
            for row in rows:
                points = " ".join(row.get("codepoints") or ["U+%04X" % ord(c) for c in row["emoji"]])
                print(f"{row['emoji']}\t{points}\t{row['name']}")
            return 0 if rows else 1
        if args.emoji:
            report = emoji_inventory(roots, max_bytes=args.max_bytes,
                                     names=load_emoji_names(args.emoji_names) if args.emoji_names else None)
            if args.brief:
                for row in report["emoji"][:args.max_matches]:
                    forms = "" if len(row["forms"]) == 1 else "  forms: " + " ".join(
                        f"{form}x{count}" for form, count in row["forms"].items())
                    print(f"{row['identity']}\t{row['count']}\t{row['files']} file(s)\t{row['name']}{forms}")
                print(f"emoji: {len(report['emoji'])} distinct in {report['files']} file(s); "
                      f"unicodedata {report['unicodedata']}")
            else:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.read_text_file is not None:
            _limit(args.max_bytes, "max_bytes")
            if args.read_text_file == "-":
                raw = sys.stdin.buffer.read(args.max_bytes + 1)
            else:
                with Path(args.read_text_file).open("rb") as stream:
                    raw = stream.read(args.max_bytes + 1)
            if len(raw) > args.max_bytes:
                print("input exceeds --max-bytes", file=sys.stderr)
                return 2
            reading = readable_text(raw)
            if args.text_report:
                print(json.dumps(reading, ensure_ascii=True, indent=2))
            else:
                sys.stdout.buffer.write(reading["text"].encode("utf-8"))
                if reading["warnings"]:
                    print("xprobe: " + reading["encoding"] + " / " + reading["status"] + "; " +
                          "; ".join(reading["warnings"]), file=sys.stderr)
            # A partial reading is usable; diagnostics, not failure, carry uncertainty.
            return 0
        if args.mojibake:
            mb_rep = mojibake_scan(roots, max_bytes=args.max_bytes, max_findings=args.max_matches)
            if args.brief:
                for f in mb_rep["findings"]:
                    print(f"{f['path']}:{f['line']}:{f['column']}: {f['kind']} ({f['hint']}) {ascii(f['text'])} -> {f['restored']}")
                print(f"mojibake: {sum(mb_rep['counts'].values())} finding(s) in {mb_rep['files']} file(s)" + ("; truncated" if mb_rep["truncated"] else ""))
                for row in mb_rep["decodings"]:
                    if row["warnings"]:
                        print(f"decode: {row['path']}: {row['encoding']} / {row['status']}; " +
                              "; ".join(row["warnings"]))
            else:
                print(json.dumps(mb_rep, ensure_ascii=False, indent=2))
            return 1 if mb_rep["counts"] else 0
        if args.hidden_rules:
            for kind, rule in hidden_text_rules().items():
                print(f"{kind}\t{rule['severity']}\t{rule['about']}")
            return 0
        kinds = [k for k in args.kinds.split(",") if k] if args.kinds else None
        if args.strip_hidden is not None:
            raw = sys.stdin.buffer.read() if args.strip_hidden == "-" else Path(args.strip_hidden).read_bytes()
            text = raw.decode("utf-8")
            sys.stdout.buffer.write(strip_hidden(text, kinds=kinds, min_severity=args.min_severity or "low")
                                    .encode("utf-8"))
            return 0
        if args.hidden_text:
            report = hidden_text_scan(roots, kinds=kinds, min_severity=args.min_severity or "medium",
                                      max_bytes=args.max_bytes, max_findings=args.max_matches)
            if args.brief:
                for f in report["findings"]:
                    extra = "".join(f" {key}={ascii(f[key])}" for key in ("decoded", "word") if key in f)
                    print(f"{f['path']}:{f['line']}:{f['column']}: {f['severity']} {f['kind']} "
                          f"{' '.join(f['codepoints'])} {f['detail']}{extra}")
                print(f"hidden-text: {sum(report['counts'].values())} finding(s) in {report['files']} file(s)"
                      + ("; truncated" if report["truncated"] else ""))
            else:
                print(json.dumps(report, ensure_ascii=True, indent=2))
            return 1 if report["counts"] else 0
        if args.portability:
            version = lambda text: tuple(int(x) for x in text.split("."))[:2]
            reports = [portability_findings(root, min_python=version(args.min_python) if args.min_python else None,
                                            max_python=version(args.max_python),
                                            locale_io=args.windows_locale,
                                            undecodable=args.windows_locale) for root in roots]
            rows = [(root, f) for root, r in zip(roots, reports) for f in r["findings"]]
            for root, f in rows:
                where = f["path"] if len(roots) == 1 else f"{root.rstrip('/')}/{f['path']}"
                print(f"{where}:{f['line']}: {f['kind']}: {f['detail']}")
            floors = ", ".join(sorted({f"{r['min_python'][0]}.{r['min_python'][1]} ({r['min_python_source']})" for r in reports}))
            print(f"portability: {len(rows)} finding(s) in {sum(r['files'] for r in reports)} file(s); min python {floors}")
            return 1 if any(f["kind"] in _PORTABILITY_ERRORS for _, f in rows) else 0
        if args.explain is not None:
            return _explain_cli(args, parser)
        if args.load is not None:
            kind, path = args.load
            if kind not in ("toml", "yaml", "yaml-core"):
                parser.error("--load KIND must be toml, yaml or yaml-core")
            text = Path(path).read_text(encoding="utf-8")
            try:
                value = load_toml(text) if kind == "toml" else load_yaml(text, schema="core" if kind == "yaml-core" else "failsafe")
            except (RuntimeError, OSError) as error:
                # Node is required only for this mode. Name the missing piece;
                # other commands keep their existing type-only stderr.
                print(error, file=sys.stderr)
                return 2
            print(json.dumps(value, ensure_ascii=False, indent=2, default=str))
            return 0
        if args.factor_cases:
            _print_cli_report(generate_factor_cases(seed=args.seed,
                                                    count=20 if args.count is None else args.count), args.format)
            return 0
        if args.corpus:
            cases = (known_bad_cases(args.category) if args.count is None else
                     generate_cases(seed=args.seed, count=args.count, category=args.category))
            print(corpus_to_json(cases, jsonl=args.format == "jsonl"), end="")
            return 0
        if args.presets:
            for name, item in pattern_presets().items():
                print(f"{name}: {item['about']}")
            return 0
        searching = args.search is not None or args.preset is not None
        if searching:
            report = {"matches": [], "skipped": [], "errors": [], "truncated": False}
            for root in roots:
                remaining = args.max_matches - len(report["matches"])
                if remaining < 1:
                    report["truncated"] = True
                    break
                part = search_files(root, args.search, regex=args.regex, preset=args.preset,
                                    normalize=[s for s in args.normalize.split(",") if s],
                                    max_bytes=args.max_bytes,
                                    max_matches=remaining, ignore_case=args.ignore_case,
                                    include_hidden=args.include_hidden,
                                    include=args.include if args.include is not None else ("*",),
                                    exclude_dirs=_DEFAULT_EXCLUDE + tuple(args.exclude_dir or ()))
                for key in ("matches", "skipped", "errors"):
                    for row in part[key]:
                        if len(roots) > 1:
                            row["path"] = f"{root.rstrip('/')}/{row['path']}"
                        report[key].append(row)
                for row in part.get("decodings", []):
                    if len(roots) > 1:
                        row["path"] = f"{root.rstrip('/')}/{row['path']}"
                    report.setdefault("decodings", []).append(row)
                report["truncated"] = report["truncated"] or part["truncated"]
        else:
            parser.error("select a mode (for example --search TEXT); configuration and environment discovery "
                         "moved to nvd_nist_known_vulns")
    except (OSError, ValueError, LookupError, RuntimeError, SyntaxError, re.error) as error:
        print(type(error).__name__, file=sys.stderr)
        return 2
    if args.brief and searching:
        for row in report["matches"]:
            print(f"{row['path']}:{row['line']}:{row['column']}: {row['match']!r}")
        for key in ("skipped", "errors"):
            if report[key]:
                print(f"{key}: " + ", ".join(f"{e['path']} ({e['reason']})" for e in report[key]))
        for row in report.get("decodings", []):
            if row["warnings"]:
                print(f"decode: {row['path']}: {row['encoding']} / {row['status']}; " +
                      "; ".join(row["warnings"]))
        if report["truncated"]:
            print("truncated: raise --max-matches")
    else:
        _print_cli_report(report, args.format)
    if report["errors"] or report["truncated"] or report["skipped"]:
        return 2
    return (0 if report["matches"] else 1) if searching else 0


if __name__ == "__main__":
    raise SystemExit(main())
