"""
Digital writes its files with XStream. A value that two elements share
(for example the rotation of a copied gate) is stored once, and the second
place holds a pointer to it:

    <rotation reference="../../../../visualElement[3]/elementAttributes/entry/rotation"/>

DLC must read the pointer as the value it points to, and must not break
the pointer when it rewrites a file.
"""

import xml.etree.ElementTree as ET

import pytest
from lxml import etree

from dlc.analyzer import check_all_l1
from dlc.l3 import official_store
from dlc.l3.patch import apply_patch
from dlc.parser.dig_parser import parse_dig_file
from dlc.parser.xref import resolve_references
from dlc.testing.inject import cleanup_injected, prepare_injected_run
from dlc.testing.runner import find_digital_jar, run_digital_cli

_needs_jar = pytest.mark.skipif(
    find_digital_jar() is None, reason="Digital.jar not configured",
)


def _el(name, x, y, attrs=""):
    return (f"<visualElement><elementName>{name}</elementName>"
            f"<elementAttributes>{attrs}</elementAttributes>"
            f'<pos x="{x}" y="{y}"/></visualElement>')


def _label(text):
    return f"<entry><string>Label</string><string>{text}</string></entry>"


def _rot(value=None, ref=None):
    inner = (f'<rotation rotation="{value}"/>' if ref is None
             else f'<rotation reference="{ref}"/>')
    return f"<entry><string>rotation</string>{inner}</entry>"


def _ref(position, entry=""):
    return (f"../../../../visualElement{position}/elementAttributes/"
            f"entry{entry}/rotation")


def _wire(x1, y1, x2, y2):
    return f'<wire><p1 x="{x1}" y="{y1}"/><p2 x="{x2}" y="{y2}"/></wire>'


def _circuit(elements, wires=()):
    return ('<?xml version="1.0" encoding="utf-8"?>'
            "<circuit><version>2</version><attributes/>"
            f'<visualElements>{"".join(elements)}</visualElements>'
            f'<wires>{"".join(wires)}</wires></circuit>')


# Two inverters that point down. A feeds the first, B the second; each
# drives an output below it. Digital puts a down-pointing inverter's
# output 40 below its input.
_WIRES = [
    _wire(200, 140, 220, 140), _wire(220, 180, 220, 220),
    _wire(260, 140, 280, 140), _wire(280, 180, 280, 220),
]
_TESTCASE = _el("Testcase", 100, 400, (
    "<entry><string>Testdata</string><testData>"
    "<dataString>A B X Y\n0 0 1 1\n1 1 0 0\n</dataString></testData></entry>"))


def _two_inverters(second_rotation, lead=()):
    return _circuit([
        *lead,
        _el("In", 200, 140, _label("A")),
        _el("Not", 220, 140, _rot(3)),
        _el("In", 260, 140, _label("B")),
        _el("Not", 280, 140, second_rotation),
        _el("Out", 220, 220, _label("X")),
        _el("Out", 280, 220, _label("Y")),
    ], _WIRES)


def _rotations(path):
    return [c.attributes.get("rotation") for c in parse_dig_file(str(path)).components
            if c.element_name == "Not"]


def test_a_rotation_stored_as_a_pointer_is_read_as_the_rotation(tmp_path):
    p = tmp_path / "two.dig"
    p.write_text(_two_inverters(_rot(ref=_ref("[2]"))), encoding="utf-8")
    assert _rotations(p) == [3, 3]


def test_a_gate_rotated_by_pointer_is_wired_like_in_digital(tmp_path):
    p = tmp_path / "two.dig"
    p.write_text(_two_inverters(_rot(ref=_ref("[2]"))), encoding="utf-8")
    issues = check_all_l1(parse_dig_file(str(p)))
    assert [i.kind for i in issues.issues] == []


def test_the_same_circuit_without_a_pointer_gives_the_same_reading(tmp_path):
    a, b = tmp_path / "a.dig", tmp_path / "b.dig"
    a.write_text(_two_inverters(_rot(ref=_ref("[2]"))), encoding="utf-8")
    b.write_text(_two_inverters(_rot(3)), encoding="utf-8")
    assert _rotations(a) == _rotations(b)
    from dlc.parser.netlist import build_netlist

    def nets(path):
        nl = build_netlist(parse_dig_file(str(path)))
        return sorted(sorted((q.component_index, q.pin_name) for q in n.pins)
                      for n in nl.nets)
    assert nets(a) == nets(b)


def test_a_pointer_to_the_first_element_has_no_index(tmp_path):
    p = tmp_path / "first.dig"
    p.write_text(_circuit([
        _el("Not", 220, 140, _rot(3)),
        _el("Not", 280, 140, _rot(ref=_ref(""))),
    ]), encoding="utf-8")
    assert _rotations(p) == [3, 3]


def test_a_pointer_can_name_the_second_entry_of_the_element(tmp_path):
    p = tmp_path / "entry.dig"
    p.write_text(_circuit([
        _el("Not", 220, 140, _label("n1") + _rot(1)),
        _el("Not", 280, 140, _rot(ref=_ref("", "[2]"))),
    ]), encoding="utf-8")
    assert _rotations(p) == [1, 1]


def test_a_pointer_that_leads_nowhere_reads_as_not_rotated(tmp_path):
    p = tmp_path / "lost.dig"
    p.write_text(_circuit([
        _el("Not", 220, 140, _rot(ref="../../nowhere/rotation")),
        _el("Not", 280, 140, _rot(ref=_ref("[9]"))),
    ]), encoding="utf-8")
    assert _rotations(p) == [0, 0]


def test_resolve_references_works_on_both_xml_libraries():
    text = _two_inverters(_rot(ref=_ref("[2]")))
    for parse in (ET.fromstring, lambda s: etree.fromstring(s.encode("utf-8"))):
        root = parse(text)
        assert resolve_references(root) == 1
        rots = [r.get("rotation") for r in root.iter("rotation")]
        assert rots == ["3", "3"]
        assert all(r.get("reference") is None for r in root.iter("rotation"))
        assert resolve_references(root) == 0


def test_resolve_references_copies_nested_content_and_absolute_paths():
    root = ET.fromstring(
        "<circuit><visualElements>"
        "<visualElement><elementAttributes><entry><string>inverterConfig</string>"
        "<inverterConfig><string>in0</string><string>in2</string></inverterConfig>"
        "</entry></elementAttributes></visualElement>"
        "<visualElement><elementAttributes><entry><string>inverterConfig</string>"
        '<inverterConfig reference="/circuit/visualElements/visualElement/'
        'elementAttributes/entry/inverterConfig"/>'
        "</entry></elementAttributes></visualElement>"
        "</visualElements></circuit>")
    assert resolve_references(root) == 1
    configs = [[s.text for s in c] for c in root.iter("inverterConfig")]
    assert configs == [["in0", "in2"], ["in0", "in2"]]


def test_injecting_the_official_test_keeps_a_pointed_to_rotation(tmp_path):
    """The file's own testcase sits before the gate the pointer names.
    Replacing the testcase moves every later element up by one place."""
    p = tmp_path / "refcase.dig"
    p.write_text(_two_inverters(_rot(ref=_ref("[3]")), lead=[_TESTCASE]),
                 encoding="utf-8")
    assert _rotations(p) == [3, 3]
    official_store.save_test("refcase.dig", "A B X Y\n0 0 1 1\n0 1 1 0\n")
    temp, notes = prepare_injected_run(str(p), "refcase.dig")
    try:
        assert temp is not None and notes
        assert "reference=" not in open(temp, encoding="utf-8").read()
        assert _rotations(temp) == [3, 3]
        assert [i.kind for i in check_all_l1(parse_dig_file(temp)).issues] == []
    finally:
        cleanup_injected(temp)


@_needs_jar
def test_digital_itself_accepts_the_injected_copy(tmp_path):
    p = tmp_path / "refcase.dig"
    p.write_text(_two_inverters(_rot(ref=_ref("[3]")), lead=[_TESTCASE]),
                 encoding="utf-8")
    official_store.save_test("refcase.dig", "A B X Y\n0 0 1 1\n0 1 1 0\n")
    temp, _notes = prepare_injected_run(str(p), "refcase.dig")
    try:
        code, output = run_digital_cli(temp, find_digital_jar(), timeout=60)
        assert code == 0, output
        assert "passed" in output
    finally:
        cleanup_injected(temp)


def test_a_fix_that_deletes_an_element_keeps_a_pointed_to_rotation(tmp_path):
    """Deleting the stray constant moves every later element up by one."""
    p = tmp_path / "patchcase.dig"
    stray = _el("Const", 600, 600)
    p.write_text(_two_inverters(_rot(ref=_ref("[3]")), lead=[stray]),
                 encoding="utf-8")
    temp, report = apply_patch(str(p), [
        {"op": "delete_component", "component_index": 0},
    ])
    try:
        assert temp is not None, report.warning
        assert "reference=" not in open(temp, encoding="utf-8").read()
        assert _rotations(temp) == [3, 3]
        assert [i.kind for i in check_all_l1(parse_dig_file(temp)).issues] == []
    finally:
        if temp:
            import os
            os.unlink(temp)
