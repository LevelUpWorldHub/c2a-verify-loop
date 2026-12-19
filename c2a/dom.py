# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""Tiny deterministic DOM for HTML and SVG artifacts (stdlib only).

Tags and attribute names are lower-cased so selectors are case-insensitive (viewBox -> viewbox).
Selector support: tag, #id, .class, [attr], [attr=value], compound (tag.class#id[attr]) and descendant (space).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from typing import Dict, Iterator, List, Optional

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr",
        "path", "rect", "circle", "line", "ellipse", "polygon", "polyline", "stop", "use"}


class Node:
    __slots__ = ("tag", "attrs", "children", "parent", "texts")

    def __init__(self, tag: str, attrs: Optional[Dict[str, str]] = None, parent: "Optional[Node]" = None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children: List[Node] = []
        self.parent = parent
        self.texts: List[str] = []  # direct text chunks (in order)

    def iter(self) -> Iterator["Node"]:
        yield self
        for c in self.children:
            yield from c.iter()

    def direct_text(self) -> str:
        return " ".join(" ".join(self.texts).split())

    def text(self) -> str:
        parts = [" ".join(self.texts)]
        for c in self.children:
            parts.append(c.text())
        return " ".join(" ".join(parts).split())

    def classes(self) -> List[str]:
        return self.attrs.get("class", "").split()

    def outer(self) -> str:
        """Normalised serialisation used for preservation (diff-free) comparison."""
        a = "".join(' %s="%s"' % (k, v) for k, v in sorted(self.attrs.items()))
        inner = self.direct_text() + "".join(c.outer() for c in self.children)
        return "<%s%s>%s</%s>" % (self.tag, a, inner, self.tag)

    def label(self) -> str:
        i = self.attrs.get("id")
        c = self.classes()
        return self.tag + ("#" + i if i else "") + ("." + ".".join(c) if c else "")


class _HP(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        n = Node(tag.lower(), {k.lower(): (v if v is not None else "") for k, v in attrs}, self.cur)
        self.cur.children.append(n)
        if tag.lower() not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        n = Node(tag.lower(), {k.lower(): (v if v is not None else "") for k, v in attrs}, self.cur)
        self.cur.children.append(n)

    def handle_endtag(self, tag):
        tag = tag.lower()
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        if data.strip():
            self.cur.texts.append(data.strip())


def parse_html(src: str) -> Node:
    p = _HP()
    p.feed(src)
    p.close()
    return p.root


def _strip_ns(t: str) -> str:
    return t.rsplit("}", 1)[-1].lower()


def _from_et(e: ET.Element, parent: Optional[Node]) -> Node:
    attrs = {_strip_ns(k): v for k, v in e.attrib.items()}
    n = Node(_strip_ns(e.tag), attrs, parent)
    if e.text and e.text.strip():
        n.texts.append(e.text.strip())
    for c in e:
        n.children.append(_from_et(c, n))
        if c.tail and c.tail.strip():
            n.texts.append(c.tail.strip())
    return n


class XmlRejected(ValueError):
    pass


def parse_svg(src: str) -> Node:
    """Parse SVG as XML. DTDs/entities are refused outright (no entity-expansion surface)."""
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", src, re.I):
        raise XmlRejected("DOCTYPE/ENTITY declarations are not allowed")
    try:
        root = ET.fromstring(src)
    except ET.ParseError as ex:
        raise XmlRejected("not well-formed XML: %s" % ex)
    top = Node("#root")
    top.children.append(_from_et(root, top))
    return top


_TOK = re.compile(r"([a-zA-Z][\w-]*|\*)?((?:[#.][\w-]+|\[[^\]]+\])*)$")


def _match_simple(n: Node, sel: str) -> bool:
    m = _TOK.match(sel)
    if not m:
        raise ValueError("unsupported selector: %r" % sel)
    tag, rest = m.group(1), m.group(2)
    if tag and tag != "*" and n.tag != tag.lower():
        return False
    for part in re.findall(r"#[\w-]+|\.[\w-]+|\[[^\]]+\]", rest):
        if part[0] == "#":
            if n.attrs.get("id") != part[1:]:
                return False
        elif part[0] == ".":
            if part[1:] not in n.classes():
                return False
        else:
            body = part[1:-1]
            if "=" in body:
                k, v = body.split("=", 1)
                if n.attrs.get(k.strip().lower()) != v.strip().strip("\"'"):
                    return False
            elif body.strip().lower() not in n.attrs:
                return False
    return True


def select(root: Node, selector: str) -> List[Node]:
    parts = selector.split()
    if not parts:
        raise ValueError("empty selector")
    out: List[Node] = []
    for n in root.iter():
        if n.tag == "#root" or not _match_simple(n, parts[-1]):
            continue
        cur, ok = n.parent, True
        for anc_sel in reversed(parts[:-1]):
            while cur is not None and (cur.tag == "#root" or not _match_simple(cur, anc_sel)):
                cur = cur.parent
            if cur is None:
                ok = False
                break
            cur = cur.parent
        if ok:
            out.append(n)
    return out
