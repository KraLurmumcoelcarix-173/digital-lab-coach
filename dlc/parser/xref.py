"""
Digital saves its files with XStream. When two elements share one value
(a copied gate keeps the rotation of the gate it was copied from), the
value is written once and the second place only points to it:

    <rotation reference="../../../../visualElement[3]/elementAttributes/entry/rotation"/>

resolve_references() replaces every such pointer by a copy of what it
points to, so the rest of DLC never has to follow one, and a file DLC
rewrites cannot be left with a pointer that names the wrong element.
"""

from __future__ import annotations

import copy
import re

_STEP = re.compile(r"^(?P<tag>[^\[\]]+)(?:\[(?P<n>\d+)\])?$")


def _is_inside(el, ancestor, parent: dict) -> bool:
    while el is not None:
        if el is ancestor:
            return True
        el = parent.get(el)
    return False


def resolve_references(root) -> int:
    """Replace each pointer under `root` by a copy of its target, in place.
    Works on lxml and on xml.etree trees. Returns how many were replaced.

    A pointer whose target cannot be found is left as it is. XStream writes
    a pointer as an empty element, so an element that has children of its
    own is never treated as one. Inside a copied target, a pointer that
    could not be resolved loses its `reference` (at its new place the path
    would name something else)."""
    parent = {child: el for el in root.iter() for child in el}
    same_tag: dict = {}
    state: dict = {}
    replaced = 0

    def children(el, tag: str) -> list:
        by_tag = same_tag.setdefault(el, {})
        got = by_tag.get(tag)
        if got is None:
            got = by_tag[tag] = [
                c for c in el if isinstance(c.tag, str) and c.tag == tag]
        return got

    def follow(el, path: str):
        steps = [s for s in path.strip().split("/") if s != ""]
        if path.strip().startswith("/"):
            if not steps or steps[0] != root.tag:
                return None
            cur, steps = root, steps[1:]
        else:
            cur = el
        for step in steps:
            if step == "..":
                cur = parent.get(cur)
            elif step != ".":
                m = _STEP.match(step)
                if m is None:
                    return None
                same = children(cur, m.group("tag"))
                n = int(m.group("n")) if m.group("n") else 1
                cur = same[n - 1] if 1 <= n <= len(same) else None
            if cur is None:
                return None
        return cur

    def settle(el) -> None:
        nonlocal replaced
        if el in state:
            return
        state[el] = "busy"
        ref = el.get("reference") if isinstance(el.tag, str) else None
        if ref is not None and len(el) == 0:
            target = follow(el, ref)
            if (target is not None and target is not el
                    and not _is_inside(el, target, parent)):
                settle(target)
                if state.get(target) == "done" and target.get("reference") is None:
                    for key in list(el.attrib):
                        del el.attrib[key]
                    for key, value in target.attrib.items():
                        el.set(key, value)
                    el.text = target.text
                    for child in target:
                        clone = copy.deepcopy(child)
                        el.append(clone)
                        parent[clone] = el
                        for sub in clone.iter():
                            state[sub] = "done"
                            if isinstance(sub.tag, str) and sub.get("reference") is not None:
                                del sub.attrib["reference"]
                            for grand in sub:
                                parent[grand] = sub
                    same_tag.pop(el, None)
                    replaced += 1
        for child in list(el):
            settle(child)
        state[el] = "done"

    try:
        settle(root)
    except RecursionError:
        pass
    return replaced
