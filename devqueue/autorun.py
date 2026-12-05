"""Conservative classification of finite development commands for auto mode.

This module only decides whether to request a grant and locates the original
executable. It never rewrites arguments, invokes a shell, or launches a process.
An explicit custom registration is an exact argv prefix and overrides defaults;
its owner is responsible for choosing a finite, noninteractive command.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
from typing import Mapping


DEFAULT_TOOLS = (
    "npm", "pnpm", "yarn", "pytest", "py.test", "python", "python3",
    "cargo", "go", "make", "cmake", "ctest", "jest", "vitest", "tsc",
    "eslint", "ruff", "mypy", "pre-commit", "lint-staged",
)
_TOOL_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.\-]{0,63}\Z")
_TASKS = frozenset({"test", "build", "lint", "check", "typecheck", "ci"})
_LONG_RUNNING_TASK_PARTS = frozenset({"watch", "dev", "serve", "start", "interactive"})
_WATCH_OPTIONS = frozenset({"--watch", "--watchall", "--watch-all", "--watch-files", "--watch-path"})


def _validate_tool(tool: str) -> None:
    if not isinstance(tool, str) or not _TOOL_NAME.fullmatch(tool):
        raise ValueError("Tool must start with a letter or underscore and contain only letters, digits, underscores, dots, or dashes.")


def validate_rules(rules: list[dict] | None) -> list[dict]:
    """Return a validated copy of ``[{"tool": "npm", "args": ["run", "verify"]}]``.

    Empty ``args`` explicitly registers every invocation of that tool. Rules
    match literal arguments; shell expressions and option reordering have no
    special meaning. Unknown fields fail early instead of being silently ignored.
    """
    if rules is None:
        return []
    if not isinstance(rules, list) or len(rules) > 128:
        raise ValueError("Auto rules must be a list with at most 128 registrations.")
    result = []
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {"tool", "args"}:
            raise ValueError("Each auto rule must contain exactly 'tool' and 'args'.")
        _validate_tool(rule["tool"])
        args = rule["args"]
        if (not isinstance(args, list) or len(args) > 64
                or any(not isinstance(arg, str) or "\0" in arg for arg in args)
                or sum(len(arg) for arg in args) > 16384):
            raise ValueError("Auto rule args must be a list of literal strings without NUL bytes (up to 16 KiB).")
        result.append({"tool": rule["tool"], "args": list(args)})
    return result


def validate_entrypoints(items: list[dict] | None) -> list[dict]:
    """Gate scripts for the agent hook: ``[{"script": "dev-task.sh", "args": ["gate"]}]``.

    ``script`` is a bare file name (no directory), matched against the script an agent runs; empty
    ``args`` means every invocation of it.
    """
    if items is None:
        return []
    if not isinstance(items, list) or len(items) > 64:
        raise ValueError("Entrypoints must be a list with at most 64 registrations.")
    result = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {"script", "args"}:
            raise ValueError("Each entrypoint must contain exactly 'script' and 'args'.")
        script, args = item["script"], item["args"]
        if (not isinstance(script, str) or not _TOOL_NAME.fullmatch(script)
                or not isinstance(args, list) or len(args) > 64
                or any(not isinstance(arg, str) or "\0" in arg for arg in args)):
            raise ValueError("Entrypoint script must be a bare file name and args a list of literal strings.")
        result.append({"script": script, "args": list(args)})
    return result


def _command_index(args: tuple[str, ...], *, flags: set[str] | frozenset[str],
                   values: set[str] | frozenset[str], start: int = 0,
                   attached_values: frozenset[str] = frozenset()) -> int | None:
    """Skip only options whose arity is known, stopping before the verb.

    Unknown prefix options are deliberately ambiguous: their following value
    must never be mistaken for a task name. Arguments after the verb are not
    parsed or modified by this function.
    """
    index = start
    while index < len(args):
        arg = args[index]
        if arg == "--":
            return index + 1
        if not arg.startswith("-") or arg == "-":
            return index
        option, separator, value = arg.partition("=")
        if option in values:
            if separator:
                if not value:
                    return None
                index += 1
            else:
                if index + 1 >= len(args):
                    return None
                index += 2
        elif option in flags and (not separator or value.lower() in {"true", "false", "1", "0"}):
            index += 1
        elif any(arg.startswith(short) and len(arg) > len(short) for short in attached_values):
            index += 1
        else:
            return None
    return index


def _watching(args: tuple[str, ...]) -> bool:
    for arg in args:
        option, separator, value = arg.partition("=")
        if option.lower() in _WATCH_OPTIONS and not (
            separator and value.lower() in {"false", "0", "off"}
        ):
            return True
    return False


def _task(name: str) -> bool:
    parts = name.split(":")
    return (parts[0] in _TASKS and all(parts)
            and not any(part.lower() in _LONG_RUNNING_TASK_PARTS for part in parts[1:]))


_NPM_FLAGS = frozenset({
    "-s", "--silent", "-q", "--quiet", "--if-present", "--workspaces",
    "--include-workspace-root", "--offline", "--prefer-offline", "--prefer-online",
    "--foreground-scripts", "--ignore-scripts", "--color", "--no-color", "--json",
    "--global", "-g", "--audit", "--fund",
})
_NPM_VALUES = frozenset({
    "--prefix", "--workspace", "-w", "--cache", "--userconfig", "--globalconfig",
    "--registry", "--loglevel", "--script-shell", "--node-options", "--location",
})
_PNPM_FLAGS = frozenset({
    "-s", "--silent", "--if-present", "-r", "--recursive", "-w", "--workspace-root",
    "--parallel", "--stream", "--aggregate-output", "--no-bail", "--no-sort",
    "--sort", "--reverse", "--resume-from-start", "--offline", "--color", "--no-color",
    "--fail-if-no-match", "--include-workspace-root", "--shell-mode",
})
_PNPM_VALUES = frozenset({
    "-C", "--dir", "--prefix", "--filter", "--filter-prod", "--workspace-concurrency",
    "--reporter", "--config", "--store-dir", "--resume-from",
})
_YARN_FLAGS = frozenset({
    "-s", "--silent", "--offline", "--non-interactive", "--ignore-scripts",
    "--json", "--verbose", "--no-progress", "--emoji", "--no-emoji", "--ignore-engines",
    "-T", "--top-level", "-B", "--binaries-only",
})
_YARN_VALUES = frozenset({"--cwd", "--mutex", "--cache-folder", "--modules-folder", "--use-yarnrc"})


def _package_task(tool: str, args: tuple[str, ...]) -> bool:
    flags, values, attached = {
        "npm": (_NPM_FLAGS, _NPM_VALUES, frozenset({"-w"})),
        "pnpm": (_PNPM_FLAGS, _PNPM_VALUES, frozenset({"-C"})),
        "yarn": (_YARN_FLAGS, _YARN_VALUES, frozenset()),
    }[tool]
    index = _command_index(args, flags=flags, values=values, attached_values=attached)
    if index is None or index >= len(args):
        return False
    verb = args[index]
    run_verbs = {"run", "run-script", "rum", "urn"} if tool == "npm" else {"run"}
    if verb in run_verbs:
        index = _command_index(args, flags=flags, values=values, start=index + 1,
                               attached_values=attached)
        return index is not None and index < len(args) and _task(args[index])
    if tool == "npm":
        return verb in {"test", "t"}
    # Yarn's workspace selector takes a literal workspace name before the verb.
    if tool == "yarn" and verb == "workspace" and index + 2 < len(args):
        return _package_task("yarn", args[index + 2:])
    return _task(verb)


def _python_pytest(args: tuple[str, ...]) -> bool:
    index = 0
    flags = {"-b", "-bb", "-B", "-d", "-E", "-I", "-O", "-OO", "-P", "-q",
             "-s", "-S", "-u", "-v", "-vv", "-x"}
    while index < len(args):
        arg = args[index]
        if arg == "-m":
            return index + 1 < len(args) and args[index + 1] == "pytest"
        if arg.startswith("-m") and len(arg) > 2:
            return arg[2:] == "pytest"
        if arg in flags:
            index += 1
        elif arg in {"-W", "-X", "--check-hash-based-pycs"}:
            if index + 1 >= len(args):
                return False
            index += 2
        elif (arg.startswith(("-W", "-X")) and len(arg) > 2
              or arg.startswith("--check-hash-based-pycs=")):
            index += 1
        else:
            # -i, -c, a filename, stdin, and unknown switches are not pytest.
            return False
    return False


def _make_task(args: tuple[str, ...]) -> bool:
    flags = {"-B", "--always-make", "-e", "--environment-overrides", "-i", "--ignore-errors",
             "-k", "--keep-going", "-r", "--no-builtin-rules", "-R", "--no-builtin-variables",
             "-s", "--silent", "--quiet", "-S", "--no-keep-going", "--stop", "-w",
             "--print-directory", "--no-print-directory", "--trace"}
    values = {"-C", "--directory", "-f", "--file", "--makefile", "-I", "--include-dir", "--eval"}
    optional_numbers = {"-j", "--jobs", "-l", "--load-average", "--max-load"}
    targets = []
    index = 0
    literal = False
    while index < len(args):
        arg = args[index]
        option, separator, value = arg.partition("=")
        if arg == "--" and not literal:
            literal = True
        elif not literal and option in values:
            if not separator:
                if index + 1 >= len(args) or args[index + 1] == "-":
                    return False
                index += 1
        elif not literal and option in optional_numbers:
            if separator and not re.fullmatch(r"\d+(?:\.\d+)?", value):
                return False
            if not separator and index + 1 < len(args) and re.fullmatch(r"\d+(?:\.\d+)?", args[index + 1]):
                index += 1
        elif not literal and arg in flags:
            pass
        elif not literal and any(arg.startswith(short) and len(arg) > 2 for short in {"-C", "-f", "-I"}):
            pass
        elif not literal and re.fullmatch(r"-[jl]\d+(?:\.\d+)?", arg):
            pass
        elif not literal and arg.startswith("-"):
            return False
        elif re.match(r"[A-Za-z_][A-Za-z0-9_]*[:+?]?=", arg):
            pass
        else:
            targets.append(arg)
        index += 1
    if not targets:
        return True
    heavy = _TASKS | {"all"}
    return any(target in heavy for target in targets) and all(target in heavy | {"clean", "distclean"} for target in targets)


# Interpreter options that may precede -m/-c/script: `python3 -P -m unittest` must match the `-m unittest` rule.
_PY_FLAGS = {"-B", "-b", "-bb", "-d", "-E", "-i", "-I", "-O", "-OO", "-P", "-q", "-R", "-s", "-S", "-u", "-v", "-vv", "-x"}
_PY_VALUE_FLAGS = {"-W", "-X", "--check-hash-based-pycs"}


def _canonical_tool(tool: str) -> str:
    """python3.13, python3.12 … are the same tool as python3 for rules and defaults."""
    return "python3" if re.fullmatch(r"python3\.\d+", tool) else tool


def _after_python_flags(args: tuple[str, ...]) -> tuple[str, ...]:
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in _PY_VALUE_FLAGS:
            index += 2
        elif arg in _PY_FLAGS or arg.startswith(("-W", "-X")) and len(arg) > 2 or arg.startswith("--check-hash-based-pycs="):
            index += 1
        else:
            break
    return args[index:]


def classify(tool: str, argv: list[str], extra_rules: list[dict] | None = None) -> bool:
    """Whether this unchanged invocation should request the heavy-job grant.

    Default rules recognize finite test/build/check commands by convention. They
    cannot inspect arbitrary package scripts. Explicit watch/debug/stdin modes
    remain common. A custom exact-prefix registration intentionally overrides
    these defaults and must therefore be finite and noninteractive.
    """
    _validate_tool(tool)
    if not isinstance(argv, list) or any(not isinstance(arg, str) or "\0" in arg for arg in argv):
        raise ValueError("Arguments must be a list of literal strings without NUL bytes.")
    tool = _canonical_tool(tool)
    args = tuple(argv)
    variants = {args, _after_python_flags(args)} if tool in {"python", "python3"} else {args}
    for rule in validate_rules(extra_rules):
        prefix = tuple(rule["args"])
        if _canonical_tool(rule["tool"]) == tool and any(v[:len(prefix)] == prefix for v in variants):
            return True
    if tool not in DEFAULT_TOOLS:
        return False
    if any(arg in {"--help", "-h", "--version"} for arg in args) or _watching(args):
        return False
    # The current heavy executor has no stdin channel. Avoid changing explicit
    # stdin-consuming commands into requests that would receive an empty stream.
    if "-" in args or any(arg.partition("=")[0] in {"--stdin", "--stdin-filename"} for arg in args):
        return False
    if tool in {"npm", "pnpm", "yarn"}:
        return _package_task(tool, args)
    if tool in {"pytest", "py.test", "python", "python3"}:
        if "-V" in args or any(arg.partition("=")[0] in {"--pdb", "--trace", "--pdbcls"} for arg in args):
            return False
        return tool in {"pytest", "py.test"} or _python_pytest(args)
    if tool == "cargo":
        start = int(bool(args and args[0].startswith("+") and len(args[0]) > 1))
        index = _command_index(
            args, start=start,
            flags={"-v", "-vv", "--verbose", "-q", "--quiet", "--locked", "--offline", "--frozen"},
            values={"--color", "--config", "-Z", "--manifest-path", "-C"},
        )
        return index is not None and index < len(args) and args[index] in {
            "build", "b", "test", "t", "check", "c", "clippy", "bench",
        }
    if tool == "go":
        index = _command_index(args, flags=frozenset(), values={"-C"})
        return index is not None and index < len(args) and args[index] in {"test", "build", "vet"}
    if tool == "make":
        return _make_task(args)
    if tool == "cmake":
        return bool(args and args[0] == "--build")
    if tool == "vitest":
        if any(arg in {"-w", "--ui", "--inspect", "--inspect-brk"} for arg in args):
            return False
        index = _command_index(args, flags={"--run", "--coverage", "--no-color"},
                               values={"--config", "-c", "--root", "-r", "--project", "--mode"})
        return index is not None and ("--run" in args or index < len(args) and args[index] == "run")
    if tool == "ruff":
        index = _command_index(args, flags={"--isolated", "-v", "--verbose", "-q", "--quiet", "-s", "--silent"},
                               values={"--config"})
        return index is not None and index < len(args) and args[index] == "check"
    if tool == "pre-commit":
        index = _command_index(args, flags=frozenset(), values={"--color"})
        return index is not None and index < len(args) and args[index] == "run"
    if tool == "tsc" and any(arg in {"-w", "-v", "--init", "--showConfig"} for arg in args):
        return False
    if tool == "eslint" and any(arg in {"--init", "--inspect-config"} for arg in args):
        return False
    if tool == "mypy" and "-V" in args:
        return False
    return tool in {"ctest", "jest", "tsc", "eslint", "mypy", "lint-staged"}


def resolve_real_tool(tool: str, shim_dir: Path, env: Mapping[str, str] | None = None) -> str:
    """Resolve against the caller's PATH, excluding our own shim tree.

    The returned absolute path preserves the chosen symlink name, which matters
    for toolchain managers. Existing PATH and environment values are not changed.
    Removing equivalent directory aliases and shim-target symlinks prevents a
    recursive dispatch while preserving virtualenv/nvm precedence.
    """
    _validate_tool(tool)
    environment = os.environ if env is None else env
    path = environment.get("PATH", os.defpath)
    if not isinstance(path, str) or "\0" in path:
        raise ValueError("PATH must be a string without NUL bytes.")
    owned = Path(shim_dir).expanduser().resolve()
    try:
        shim_stat = (owned / tool).stat()
        shim_identity = (shim_stat.st_dev, shim_stat.st_ino)
    except OSError:
        shim_identity = None
    for entry in path.split(os.pathsep):
        directory = Path(entry or os.curdir)
        try:
            if directory.resolve() == owned:
                continue
            candidate = directory / tool
            resolved = candidate.resolve()
            if resolved == owned or owned in resolved.parents:
                continue
            if candidate.is_file() and os.access(candidate, os.X_OK):
                candidate_stat = candidate.stat()
                if (candidate_stat.st_dev, candidate_stat.st_ino) == shim_identity:
                    continue
                return os.path.abspath(candidate)
        except (OSError, RuntimeError):
            # Broken links, inaccessible entries and symlink loops are not tools.
            continue
    raise FileNotFoundError(f"Cannot find the original '{tool}' outside DevQueue's shims; install or activate that tool first.")
