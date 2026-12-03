"""A small bash-like parser/expander for the fake shell (parsing only: nothing here executes anything).

Supports: quotes ('..', ".." and backslash), comments, ; && || | and background &, redirections
(> >> < 2> 2>> &> 2>&1), $VAR ${VAR} ${VAR:-x} $? $$ ~, $(...) and `...` command substitution (executed by the
caller through a callback) and glob patterns (expanded by the caller through a callback).
Not supported (reported as a bash syntax error): here-documents, subshells (...), { } groups, arithmetic.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Awaitable, Callable

MAX_LINE = 4096
MAX_TOKENS = 400
MAX_EXPANSION_DEPTH = 3


class ParseError(Exception):
    """str(e) is the bash-style message (without the 'bash: ' prefix)."""


@dataclass
class Word:
    parts: list[tuple[str, str]] = field(default_factory=list)  # (text, "raw" | "single" | "double")

    def literal(self) -> str:
        return "".join(t for t, _m in self.parts)


@dataclass
class Redir:
    op: str                    # ">" ">>" "<" "2>" "2>>" "&>" "2>&1"
    target: Word | None = None


@dataclass
class SimpleCmd:
    words: list[Word] = field(default_factory=list)
    redirs: list[Redir] = field(default_factory=list)


@dataclass
class Pipeline:
    cmds: list[SimpleCmd] = field(default_factory=list)


@dataclass
class Segment:
    op: str                    # "" (first), ";", "&&", "||"
    pipeline: Pipeline


_REDIR_OPS = {">", ">>", "<", "2>", "2>>", "&>", "2>&1"}


def tokenize(line: str) -> list[tuple[str, object]]:
    if len(line) > MAX_LINE:
        raise ParseError("command line too long")
    toks: list[tuple[str, object]] = []
    parts: list[tuple[str, str]] = []
    buf: list[str] = []
    has_word = False
    i, n = 0, len(line)

    def flush_buf() -> None:
        if buf:
            parts.append(("".join(buf), "raw"))
            buf.clear()

    def flush_word() -> None:
        nonlocal parts, has_word
        flush_buf()
        if has_word or parts:
            toks.append(("word", Word(parts)))
        parts = []
        has_word = False

    while i < n:
        c = line[i]
        if len(toks) > MAX_TOKENS:
            raise ParseError("command line too complex")
        if c in " \t\r\n":
            flush_word()
            i += 1
        elif c == "#" and not buf and not parts:
            break
        elif c == "'":
            j = line.find("'", i + 1)
            if j < 0:
                raise ParseError("unexpected EOF while looking for matching `''")
            flush_buf()
            parts.append((line[i + 1:j], "single"))
            has_word = True
            i = j + 1
        elif c == '"':
            j = i + 1
            out: list[str] = []
            while j < n and line[j] != '"':
                if line[j] == "\\" and j + 1 < n and line[j + 1] in '"\\$`':
                    out.append("\\" + line[j + 1])
                    j += 2
                elif line[j] == "$" and j + 1 < n and line[j + 1] == "(":
                    k = _balanced(line, j + 1)
                    out.append(line[j:k])
                    j = k
                else:
                    out.append(line[j])
                    j += 1
            if j >= n:
                raise ParseError("unexpected EOF while looking for matching `\"'")
            flush_buf()
            parts.append(("".join(out), "double"))
            has_word = True
            i = j + 1
        elif c == "\\":
            if i + 1 < n:
                flush_buf()
                parts.append((line[i + 1], "single"))
                has_word = True
                i += 2
            else:
                i += 1
        elif c == "$" and i + 1 < n and line[i + 1] == "(":
            k = _balanced(line, i + 1)
            buf.append(line[i:k])
            has_word = True
            i = k
        elif c == "`":
            j = line.find("`", i + 1)
            if j < 0:
                raise ParseError("unexpected EOF while looking for matching ``'")
            buf.append(line[i:j + 1])
            has_word = True
            i = j + 1
        elif c in ";&|<>" or (c == "2" and line[i:i + 2] == "2>" and not buf and not parts):
            flush_word()
            two = line[i:i + 2]
            three = line[i:i + 3]
            if line[i:i + 4] == "2>&1":
                toks.append(("op", "2>&1"))
                i += 4
            elif three == "2>>":
                toks.append(("op", "2>>"))
                i += 3
            elif two in ("&&", "||", ">>", "2>", "&>"):
                toks.append(("op", two))
                i += 2
            elif two == "<<":
                raise ParseError("here-documents are not supported")
            else:
                toks.append(("op", c))
                i += 1
        elif c == "(" and not buf and not parts:
            # Subshell group: kept as one word whose text is run by the caller, e.g. (crontab -l; echo x) | crontab -
            k = _balanced(line, i)
            toks.append(("word", Word([(line[i + 1:k - 1], "group")])))
            i = k
        elif c in "(){}" and not buf and not parts:
            raise ParseError(f"syntax error near unexpected token `{c}'")
        else:
            buf.append(c)
            has_word = True
            i += 1
    flush_word()
    return toks


def _balanced(line: str, open_idx: int) -> int:
    """Index just after the ')' matching the '(' at open_idx."""
    depth = 0
    i = open_idx
    while i < len(line):
        if line[i] == "(":
            depth += 1
        elif line[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ParseError("unexpected EOF while looking for matching `)'")


def parse(line: str) -> list[Segment]:
    toks = tokenize(line)
    segments: list[Segment] = []
    cur = SimpleCmd()
    pipe = Pipeline()
    seg_op = ""
    want_target: Redir | None = None

    def end_cmd(token: str) -> None:
        nonlocal cur
        if not cur.words and not cur.redirs:
            raise ParseError(f"syntax error near unexpected token `{token}'")
        pipe.cmds.append(cur)
        cur = SimpleCmd()

    for kind, val in toks:
        if kind == "word":
            if want_target is not None:
                want_target.target = val  # type: ignore[assignment]
                want_target = None
            else:
                cur.words.append(val)  # type: ignore[arg-type]
            continue
        op = str(val)
        if op in _REDIR_OPS:
            if want_target is not None:
                raise ParseError(f"syntax error near unexpected token `{op}'")
            r = Redir(op)
            cur.redirs.append(r)
            if op != "2>&1":
                want_target = r
            continue
        if want_target is not None:
            raise ParseError(f"syntax error near unexpected token `{op}'")
        if op == "|":
            end_cmd("|")
        elif op in ("&&", "||"):
            end_cmd(op)
            segments.append(Segment(seg_op, pipe))
            pipe, seg_op = Pipeline(), op
        else:  # ';' or '&' (background is ignored)
            if cur.words or cur.redirs:
                pipe.cmds.append(cur)
                cur = SimpleCmd()
            if pipe.cmds:
                segments.append(Segment(seg_op, pipe))
                pipe, seg_op = Pipeline(), ";"
            elif op == ";" and not segments:
                raise ParseError("syntax error near unexpected token `;'")
    if want_target is not None:
        raise ParseError("syntax error near unexpected token `newline'")
    if cur.words or cur.redirs:
        pipe.cmds.append(cur)
    elif pipe.cmds:
        raise ParseError("syntax error near unexpected token `newline'")
    if pipe.cmds:
        segments.append(Segment(seg_op, pipe))
    elif seg_op in ("&&", "||"):
        raise ParseError("syntax error: unexpected end of file")
    return segments


# --------------------------------------------------------------------------------------------------------------
# expansion
# --------------------------------------------------------------------------------------------------------------

_VAR_RE = re.compile(r"\$(\{[^}]*\}|[A-Za-z_][A-Za-z0-9_]*|[?$!#@*0-9])")
_GLOB_CHARS = "*?["

Lookup = Callable[[str], str]
Subst = Callable[[str], Awaitable[str]]
Glob = Callable[[str], list[str]]


async def _expand_text(text: str, lookup: Lookup, subst: Subst, depth: int, *, in_double: bool) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\" and in_double and i + 1 < n and text[i + 1] in '"\\$`':
            out.append(text[i + 1])
            i += 2
        elif c == "$" and text[i:i + 2] == "$(":
            k = _balanced(text, i + 1)
            inner = text[i + 2:k - 1]
            out.append(await subst(inner) if depth < MAX_EXPANSION_DEPTH else "")
            i = k
        elif c == "`":
            j = text.find("`", i + 1)
            if j < 0:
                out.append(c)
                i += 1
            else:
                out.append(await subst(text[i + 1:j]) if depth < MAX_EXPANSION_DEPTH else "")
                i = j + 1
        elif c == "$":
            m = _VAR_RE.match(text, i)
            if not m:
                out.append(c)
                i += 1
                continue
            name = m.group(1)
            if name.startswith("{"):
                body = name[1:-1]
                if ":-" in body:
                    var, default = body.split(":-", 1)
                    out.append(lookup(var) or default)
                else:
                    out.append(lookup(body))
            else:
                out.append(lookup(name))
            i = m.end()
        else:
            out.append(c)
            i += 1
    return "".join(out)


async def expand_word(word: Word, lookup: Lookup, subst: Subst, glob: Glob, depth: int = 0) -> list[str]:
    """Expand one word into zero or more argument strings (field splitting is not performed on substitutions)."""
    pieces: list[str] = []
    has_glob = False
    quoted = False
    for idx, (text, mode) in enumerate(word.parts):
        if mode == "single":
            pieces.append(text)
            quoted = True
        elif mode == "double":
            pieces.append(await _expand_text(text, lookup, subst, depth, in_double=True))
            quoted = True
        else:
            if idx == 0 and (text == "~" or text.startswith("~/")):
                text = lookup("HOME") + text[1:]
            expanded = await _expand_text(text, lookup, subst, depth, in_double=False)
            if any(ch in expanded for ch in _GLOB_CHARS):
                has_glob = True
            pieces.append(expanded)
    value = "".join(pieces)
    if not value and not quoted:
        return []
    if has_glob:
        matches = glob(value)
        return matches if matches else [value]
    return [value]
