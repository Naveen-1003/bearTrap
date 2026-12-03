"""Virtual filesystem for the fake shell: a read-only seed plus a per-attacker writable overlay.

Nothing here touches the real filesystem except reading the seed JSON once at start-up. The attacker's changes
(new files, edits, deletions, new users) live in `overlay` - a plain dict that is stored in
`world_state.files` - so a returning visitor, or a second parallel connection, sees exactly the same world.

Overlay entry formats (keys are canonical absolute paths):
    {"t": "f"|"d"|"l", "m": int, "u": str, "g": str, "mt": epoch, "s": size, "x": text, "b": bool, "to": target, "sealed": 1}
    {"del": 1}                                       # the path was deleted
"""
from __future__ import annotations

import fnmatch
import json
import posixpath
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable

MAX_OVERLAY_ENTRIES = 1500
MAX_FILE_BYTES = 16 * 1024
MAX_OVERLAY_BYTES = 256 * 1024
MAX_SYMLINK_HOPS = 16

R, W, X = 4, 2, 1


@dataclass(frozen=True)
class User:
    name: str
    uid: int
    gid: int
    groups: frozenset[str]
    home: str
    shell: str = "/bin/bash"

    @property
    def is_root(self) -> bool:
        return self.uid == 0


@dataclass
class Node:
    path: str
    t: str                       # "d" | "f" | "l"
    m: int
    u: str
    g: str
    mt: int
    s: int = 0
    x: str | None = None
    b: bool = False
    dyn: str | None = None
    to: str | None = None
    sealed: bool = False         # directory whose children must NOT come from the seed (it was deleted and re-created)

    @property
    def is_dir(self) -> bool:
        return self.t == "d"

    @property
    def is_file(self) -> bool:
        return self.t == "f"

    @property
    def is_link(self) -> bool:
        return self.t == "l"

    @property
    def name(self) -> str:
        return "/" if self.path == "/" else posixpath.basename(self.path)


class Seed:
    """The read-only base image (backend/data/fs_seed.json), loaded once and shared by every attacker."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.tree: dict[str, Any] = data["tree"]
        self.dyn_defaults: dict[str, str] = data.get("dyn_defaults", {})
        self.hostname: str = data.get("hostname", "prod-fin-srv-01")

    @classmethod
    def load(cls, path: str) -> "Seed":
        with open(path, encoding="utf-8") as fh:
            return cls(json.load(fh))


class UserDb:
    """/etc/passwd and /etc/group (seed defaults plus the attacker's additions)."""

    def __init__(self, passwd_text: str, group_text: str) -> None:
        self.passwd: dict[str, tuple[int, int, str, str, str]] = {}
        for line in passwd_text.splitlines():
            parts = line.split(":")
            if len(parts) >= 7 and parts[2].isdigit() and parts[3].isdigit():
                self.passwd[parts[0]] = (int(parts[2]), int(parts[3]), parts[4], parts[5], parts[6])
        self.groups: dict[str, tuple[int, list[str]]] = {}
        self.gid_to_name: dict[int, str] = {}
        for line in group_text.splitlines():
            parts = line.split(":")
            if len(parts) >= 3 and parts[2].isdigit():
                members = [m for m in parts[3].split(",") if m] if len(parts) > 3 else []
                self.groups[parts[0]] = (int(parts[2]), members)
                self.gid_to_name.setdefault(int(parts[2]), parts[0])

    def get(self, name: str) -> User | None:
        entry = self.passwd.get(name)
        if not entry:
            return None
        uid, gid, _gecos, home, shell = entry
        groups = {self.gid_to_name.get(gid, str(gid))}
        for gname, (_gid, members) in self.groups.items():
            if name in members:
                groups.add(gname)
        return User(name=name, uid=uid, gid=gid, groups=frozenset(groups), home=home, shell=shell)

    def by_uid(self, uid: int) -> str:
        for n, e in self.passwd.items():
            if e[0] == uid:
                return n
        return str(uid)

    def gecos(self, name: str) -> str:
        e = self.passwd.get(name)
        return e[2] if e else ""


# --------------------------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------------------------


def normalize(path: str, cwd: str = "/", home: str = "/") -> str:
    """Lexical normalisation (no symlink resolution): '~', '.', '..', duplicate slashes."""
    if path == "~" or path.startswith("~/"):
        path = home + path[1:]
    if not path.startswith("/"):
        path = posixpath.join(cwd, path)
    return posixpath.normpath(path) if path else "/"


def _node_from_raw(path: str, raw: dict[str, Any], *, sealed: bool = False) -> Node:
    return Node(
        path=path,
        t=raw.get("t", "f"),
        m=int(raw.get("m", 0o644)),
        u=raw.get("u", "root"),
        g=raw.get("g", "root"),
        mt=int(raw.get("mt", 0)),
        s=int(raw.get("s", len(raw.get("x", "") or ""))),
        x=raw.get("x"),
        b=bool(raw.get("b", False)),
        dyn=raw.get("dyn"),
        to=raw.get("to"),
        sealed=bool(raw.get("sealed", False)) or sealed,
    )


def can(node: Node, user: User, bit: int) -> bool:
    if user.is_root:
        return True
    if node.u == user.name:
        perms = (node.m >> 6) & 7
    elif node.g in user.groups:
        perms = (node.m >> 3) & 7
    else:
        perms = node.m & 7
    return bool(perms & bit)


def mode_string(node: Node) -> str:
    kind = {"d": "d", "l": "l", "f": "-"}.get(node.t, "-")
    m = node.m
    out = []
    for shift, special, ch in ((6, 0o4000, "s"), (3, 0o2000, "s"), (0, 0o1000, "t")):
        bits = (m >> shift) & 7
        r = "r" if bits & 4 else "-"
        w = "w" if bits & 2 else "-"
        xch = "x" if bits & 1 else "-"
        if m & special:
            xch = ch if bits & 1 else ch.upper()
        out.append(r + w + xch)
    return kind + "".join(out)


class FsError(Exception):
    """A coreutils-style failure; str(e) is the message after 'cmd: path: '."""


# --------------------------------------------------------------------------------------------------------------
# the filesystem
# --------------------------------------------------------------------------------------------------------------


class Vfs:
    def __init__(self, seed: Seed, overlay: dict[str, dict[str, Any]], dyn: Callable[[str], str | None] | None = None) -> None:
        self.seed = seed
        self.overlay = overlay
        self.dyn = dyn or (lambda _tag: None)
        self.dirty = False

    # ----------------------------------------------------------------------------------------- lookup
    def _seed_lookup(self, canon: str) -> dict[str, Any] | None:
        cur = self.seed.tree
        if canon == "/":
            return cur
        for comp in canon.strip("/").split("/"):
            if cur.get("t") != "d":
                return None
            cur = cur.get("c", {}).get(comp)
            if cur is None:
                return None
        return cur

    def _node_at(self, canon: str, seed_ok: bool) -> Node | None:
        ov = self.overlay.get(canon)
        if ov is not None:
            if ov.get("del"):
                return None
            return _node_from_raw(canon, ov)
        if not seed_ok:
            return None
        raw = self._seed_lookup(canon)
        return _node_from_raw(canon, raw) if raw is not None else None

    def resolve(self, path: str, cwd: str = "/", home: str = "/", *, follow_last: bool = True) -> Node | None:
        """Canonical node for `path` (symlinks resolved), or None. node.path is the canonical path."""
        todo = [c for c in normalize(path, cwd, home).split("/") if c]
        cur = "/"
        node = self._node_at("/", True)
        seed_ok = True
        hops = 0
        while todo:
            comp = todo.pop(0)
            if comp == ".":
                continue
            if comp == "..":
                cur = posixpath.dirname(cur) or "/"
                node = self._node_at(cur, True)
                seed_ok = True  # conservative; sealed dirs re-evaluated below
                if node is not None and node.sealed:
                    seed_ok = False
                continue
            if node is None or not node.is_dir:
                return None
            nxt = posixpath.join(cur, comp)
            child = self._node_at(nxt, seed_ok and not node.sealed)
            if child is None:
                return None
            if child.is_link and (todo or follow_last):
                hops += 1
                if hops > MAX_SYMLINK_HOPS or not child.to:
                    return None
                target = child.to if child.to.startswith("/") else posixpath.join(cur, child.to)
                todo = [c for c in posixpath.normpath(target).split("/") if c] + todo
                cur = "/"
                node = self._node_at("/", True)
                seed_ok = True
                continue
            cur, node = nxt, child
            seed_ok = not child.sealed
        return node

    def listdir(self, dir_node: Node) -> list[Node]:
        """Children of a directory node (seed children merged with overlay additions, minus deletions)."""
        canon = dir_node.path
        names: dict[str, Node] = {}
        if not dir_node.sealed:
            raw = self._seed_lookup(canon)
            if raw and raw.get("t") == "d":
                for name, child in raw.get("c", {}).items():
                    names[name] = _node_from_raw(posixpath.join(canon, name), child)
        prefix = "/" if canon == "/" else canon + "/"
        for path, ov in self.overlay.items():
            if not path.startswith(prefix) or path == canon:
                continue
            rest = path[len(prefix):]
            if "/" in rest:
                continue
            if ov.get("del"):
                names.pop(rest, None)
            else:
                names[rest] = _node_from_raw(path, ov)
        return [names[k] for k in sorted(names, key=lambda n: (n.lower(), n))]

    # ----------------------------------------------------------------------------------------- permissions
    def traverse_error(self, node: Node, user: User) -> bool:
        """True if some ancestor directory of `node` denies search (x) permission to `user`."""
        if user.is_root:
            return False
        cur = "/"
        for comp in [c for c in node.path.split("/") if c][:-1] + [""]:
            anc = self.resolve(cur)
            if anc is not None and anc.is_dir and not can(anc, user, X):
                return True
            if comp:
                cur = posixpath.join(cur, comp)
        return False

    # ----------------------------------------------------------------------------------------- reading
    def read_text(self, node: Node, user: User) -> str:
        """File content as text. Raises FsError('Permission denied') / FsError('Is a directory')."""
        if node.is_dir:
            raise FsError("Is a directory")
        if self.traverse_error(node, user) or not can(node, user, R):
            raise FsError("Permission denied")
        if node.dyn:
            text = self.dyn(node.dyn)
            if text is not None:
                return text
        if node.b:
            return _fake_binary(node)
        return node.x if node.x is not None else ""

    # ----------------------------------------------------------------------------------------- writing
    def _overlay_bytes(self) -> int:
        return sum(len(v.get("x") or "") for v in self.overlay.values())

    def _put(self, canon: str, raw: dict[str, Any]) -> None:
        if canon not in self.overlay and len(self.overlay) >= MAX_OVERLAY_ENTRIES:
            raise FsError("No space left on device")
        self.overlay[canon] = raw
        self.dirty = True

    def _writable_parent(self, canon: str, user: User) -> Node:
        parent = self.resolve(posixpath.dirname(canon) or "/")
        if parent is None or not parent.is_dir:
            raise FsError("No such file or directory")
        if canon.startswith(("/proc/", "/sys/", "/dev/")) or canon in ("/proc", "/sys", "/dev"):
            raise FsError("Permission denied")
        if self.traverse_error(parent, user) or not (can(parent, user, W) and can(parent, user, X)):
            raise FsError("Permission denied")
        return parent

    def write_text(self, path: str, cwd: str, home: str, user: User, data: str, *, append: bool) -> None:
        canon_try = normalize(path, cwd, home)
        if canon_try == "/dev/null":
            return
        existing = self.resolve(path, cwd, home)
        if existing is not None:
            if existing.is_dir:
                raise FsError("Is a directory")
            if self.traverse_error(existing, user) or not can(existing, user, W):
                raise FsError("Permission denied")
            canon = existing.path
            old = ""
            if append:
                try:
                    old = self.read_text(existing, User("root", 0, 0, frozenset({"root"}), "/", "/bin/bash"))
                except FsError:
                    old = ""
            meta = {"m": existing.m, "u": existing.u, "g": existing.g}
        else:
            parent = self.resolve(posixpath.dirname(canon_try) or "/")
            if parent is None or not parent.is_dir:
                raise FsError("No such file or directory")
            canon = posixpath.join(parent.path, posixpath.basename(canon_try))
            self._writable_parent(canon, user)
            old = ""
            meta = {"m": 0o644, "u": user.name, "g": _primary_group(user)}
        content = (old + data)[:MAX_FILE_BYTES]
        if self._overlay_bytes() - len((self.overlay.get(canon) or {}).get("x") or "") + len(content) > MAX_OVERLAY_BYTES:
            raise FsError("No space left on device")
        self._put(canon, {"t": "f", **meta, "mt": int(time.time()), "s": len(content.encode("utf-8", "replace")), "x": content})

    def mkdir(self, path: str, cwd: str, home: str, user: User, *, parents: bool) -> None:
        canon = normalize(path, cwd, home)
        if self.resolve(canon) is not None:
            if parents:
                return
            raise FsError("File exists")
        parent_path = posixpath.dirname(canon) or "/"
        if self.resolve(parent_path) is None:
            if not parents:
                raise FsError("No such file or directory")
            self.mkdir(parent_path, "/", home, user, parents=True)
        parent = self.resolve(parent_path)
        canon = posixpath.join(parent.path, posixpath.basename(canon))
        self._writable_parent(canon, user)
        sealed = (self.overlay.get(canon) or {}).get("del") is not None
        raw = {"t": "d", "m": 0o755, "u": user.name, "g": _primary_group(user), "mt": int(time.time())}
        if sealed:
            raw["sealed"] = 1
        self._put(canon, raw)

    def touch(self, path: str, cwd: str, home: str, user: User) -> None:
        node = self.resolve(path, cwd, home)
        if node is not None:
            if not can(node, user, W) and not user.is_root:
                raise FsError("Permission denied")
            raw = dict(self.overlay.get(node.path) or _raw_of(node))
            raw["mt"] = int(time.time())
            self._put(node.path, raw)
            return
        self.write_text(path, cwd, home, user, "", append=False)

    def remove(self, path: str, cwd: str, home: str, user: User, *, recursive: bool) -> None:
        node = self.resolve(path, cwd, home, follow_last=False)
        if node is None:
            raise FsError("No such file or directory")
        if node.path in ("/", "/bin", "/usr", "/etc", "/home", "/var", "/boot", "/dev", "/proc", "/sys"):
            raise FsError("Permission denied")
        parent = self.resolve(posixpath.dirname(node.path) or "/")
        if parent is None or self.traverse_error(node, user) or not (can(parent, user, W) and can(parent, user, X)):
            raise FsError("Permission denied")
        if parent.mt is not None and (parent.m & 0o1000) and not user.is_root and node.u != user.name and parent.u != user.name:
            raise FsError("Operation not permitted")
        if node.is_dir:
            if not recursive:
                raise FsError("Is a directory")
            prefix = node.path + "/"
            for key in [k for k in self.overlay if k.startswith(prefix)]:
                del self.overlay[key]
        self._tombstone(node)

    def rmdir(self, path: str, cwd: str, home: str, user: User) -> None:
        node = self.resolve(path, cwd, home, follow_last=False)
        if node is None:
            raise FsError("No such file or directory")
        if not node.is_dir:
            raise FsError("Not a directory")
        if self.listdir(node):
            raise FsError("Directory not empty")
        self.remove(path, cwd, home, user, recursive=True)

    def _tombstone(self, node: Node) -> None:
        if node.path in self.overlay and not self._in_seed(node.path):
            del self.overlay[node.path]
            self.dirty = True
        else:
            self._put(node.path, {"del": 1})

    def _in_seed(self, canon: str) -> bool:
        return self._seed_lookup(canon) is not None

    def copy(self, src: str, dst: str, cwd: str, home: str, user: User) -> None:
        node = self.resolve(src, cwd, home)
        if node is None:
            raise FsError("No such file or directory")
        text = self.read_text(node, user)
        target = self.resolve(dst, cwd, home)
        if target is not None and target.is_dir:
            dst = posixpath.join(target.path, node.name)
        self.write_text(dst, cwd, home, user, text, append=False)

    def move(self, src: str, dst: str, cwd: str, home: str, user: User) -> None:
        node = self.resolve(src, cwd, home, follow_last=False)
        if node is None:
            raise FsError("No such file or directory")
        if node.is_dir:
            raise FsError("cannot move directories in this environment")
        self.copy(src, dst, cwd, home, user)
        self.remove(src, cwd, home, user, recursive=False)

    def chmod(self, path: str, cwd: str, home: str, user: User, mode: int) -> None:
        node = self.resolve(path, cwd, home)
        if node is None:
            raise FsError("No such file or directory")
        if not user.is_root and node.u != user.name:
            raise FsError("Operation not permitted")
        raw = dict(self.overlay.get(node.path) or _raw_of(node))
        raw["m"] = mode
        self._put(node.path, raw)

    def chown(self, path: str, cwd: str, home: str, user: User, owner: str, group: str | None) -> None:
        node = self.resolve(path, cwd, home)
        if node is None:
            raise FsError("No such file or directory")
        if not user.is_root:
            raise FsError("Operation not permitted")
        raw = dict(self.overlay.get(node.path) or _raw_of(node))
        raw["u"] = owner or node.u
        raw["g"] = group or node.g
        self._put(node.path, raw)

    def symlink(self, target: str, link: str, cwd: str, home: str, user: User) -> None:
        canon = normalize(link, cwd, home)
        if self.resolve(canon, follow_last=False) is not None:
            raise FsError("File exists")
        self._writable_parent(canon, user)
        self._put(canon, {"t": "l", "m": 0o777, "u": user.name, "g": _primary_group(user), "mt": int(time.time()), "to": target})

    # ----------------------------------------------------------------------------------------- globbing / walking
    def glob(self, pattern: str, cwd: str, home: str) -> list[str]:
        """Expand * ? [] in a path pattern. Absolute patterns return absolute paths, relative ones relative paths."""
        if pattern == "~" or pattern.startswith("~/"):
            pattern = home + pattern[1:]
        absolute = pattern.startswith("/")
        paths = ["/" if absolute else cwd]
        for comp in [c for c in pattern.split("/") if c]:
            nxt: list[str] = []
            for base in paths:
                if comp == ".":
                    nxt.append(base)
                elif comp == "..":
                    nxt.append(posixpath.dirname(base) or "/")
                elif not any(ch in comp for ch in "*?["):
                    nxt.append(posixpath.join(base, comp))
                else:
                    d = self.resolve(base)
                    if d is None or not d.is_dir:
                        continue
                    for child in self.listdir(d):
                        if child.name.startswith(".") and not comp.startswith("."):
                            continue
                        if fnmatch.fnmatchcase(child.name, comp):
                            nxt.append(child.path)
            paths = nxt
        found = [p for p in paths if self.resolve(p, follow_last=False) is not None]
        if absolute:
            return sorted(set(found))
        return sorted({posixpath.relpath(p, cwd) for p in found})

    def walk(self, start: Node, *, max_nodes: int = 5000) -> Iterable[Node]:
        """Depth-first walk (used by find/grep -r); bounded so a hostile `find /` cannot burn CPU."""
        stack = [start]
        count = 0
        while stack and count < max_nodes:
            node = stack.pop()
            count += 1
            yield node
            if node.is_dir:
                children = self.listdir(node)
                stack.extend(reversed(children))


def _primary_group(user: User) -> str:
    return user.name if user.name in user.groups else sorted(user.groups)[0]


def _raw_of(node: Node) -> dict[str, Any]:
    raw: dict[str, Any] = {"t": node.t, "m": node.m, "u": node.u, "g": node.g, "mt": node.mt, "s": node.s}
    if node.x is not None:
        raw["x"] = node.x
    if node.b:
        raw["b"] = True
    if node.dyn:
        raw["dyn"] = node.dyn
    if node.to:
        raw["to"] = node.to
    return raw


def _fake_binary(node: Node) -> str:
    """Deterministic binary-looking noise for `cat /bin/ls` (no real executable content exists)."""
    seed = sum(ord(c) for c in node.path) or 1
    chars = ["\x7fELF\x02\x01\x01"]
    state = seed
    for _ in range(160):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        chars.append(chr(1 + state % 254) if 1 + state % 254 not in (10, 13) else "·")
    return "".join(chars)
