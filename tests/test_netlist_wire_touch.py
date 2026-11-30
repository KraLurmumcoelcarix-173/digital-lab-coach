"""
Digital joins wires only where their ends meet. A wire that merely ends
on the middle of another wire, or crosses it there, is not connected.
"""

import importlib.util
from pathlib import Path

import pytest

from dlc.analyzer import check_all_l1
from dlc.parser.dig_parser import parse_dig_file
from dlc.parser.netlist import build_netlist
from dlc.testing.runner import find_digital_jar

_needs_jar = pytest.mark.skipif(
    find_digital_jar() is None, reason="Digital.jar not configured",
)


def _el(name, x, y, label):
    return (f"<visualElement><elementName>{name}</elementName><elementAttributes>"
            f"<entry><string>Label</string><string>{label}</string></entry>"
            f'</elementAttributes><pos x="{x}" y="{y}"/></visualElement>')


def _wire(x1, y1, x2, y2):
    return f'<wire><p1 x="{x1}" y="{y1}"/><p2 x="{x2}" y="{y2}"/></wire>'


def _circuit(elements, wires):
    return ('<?xml version="1.0" encoding="utf-8"?>'
            "<circuit><version>2</version><attributes/>"
            f'<visualElements>{"".join(elements)}</visualElements>'
            f'<wires>{"".join(wires)}</wires></circuit>')


# A runs left to right into X. B runs top to bottom into Y in two pieces
# that meet exactly on A's wire, at (200, 100).
_CROSSING = _circuit(
    [_el("In", 100, 100, "A"), _el("Out", 300, 100, "X"),
     _el("In", 200, 40, "B"), _el("Out", 200, 160, "Y")],
    [_wire(100, 100, 300, 100),
     _wire(200, 40, 200, 100), _wire(200, 100, 200, 160)])

# C only runs down to A's wire and ends on it.
_TOUCHING = _circuit(
    [_el("In", 100, 100, "A"), _el("Out", 300, 100, "X"),
     _el("In", 200, 40, "C")],
    [_wire(100, 100, 300, 100), _wire(200, 40, 200, 100)])

# The same picture drawn the way Digital draws a real junction: A's wire
# is split where B's wire ends on it.
_JUNCTION = _circuit(
    [_el("In", 100, 100, "A"), _el("Out", 300, 100, "X"),
     _el("Out", 200, 160, "Y")],
    [_wire(100, 100, 200, 100), _wire(200, 100, 300, 100),
     _wire(200, 100, 200, 160)])


def _groups(path):
    circuit = parse_dig_file(str(path))
    nl = build_netlist(circuit)
    return sorted(sorted(circuit.components[p.component_index].label for p in net.pins)
                  for net in nl.nets)


def test_two_wire_ends_meeting_on_another_wire_do_not_join_it(tmp_path):
    p = tmp_path / "crossing.dig"
    p.write_text(_CROSSING, encoding="utf-8")
    assert _groups(p) == [["A", "X"], ["B", "Y"]]
    assert [i.kind for i in check_all_l1(parse_dig_file(str(p))).issues] == []


def test_a_wire_end_on_the_middle_of_another_wire_does_not_join_it(tmp_path):
    p = tmp_path / "touching.dig"
    p.write_text(_TOUCHING, encoding="utf-8")
    assert ["A", "X"] in _groups(p)
    kinds = [i.kind for i in check_all_l1(parse_dig_file(str(p))).issues]
    assert "multi_driver" not in kinds


def test_wires_that_share_an_end_still_join(tmp_path):
    p = tmp_path / "junction.dig"
    p.write_text(_JUNCTION, encoding="utf-8")
    assert _groups(p) == [["A", "X", "Y"]]


@_needs_jar
def test_digital_itself_draws_the_same_groups(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "digital_oracle", Path("scripts/digital_oracle/oracle.py"))
    oracle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(oracle)
    paths = []
    for name, text in (("crossing.dig", _CROSSING), ("touching.dig", _TOUCHING),
                       ("junction.dig", _JUNCTION)):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        paths.append(str(p))
    views = oracle.digital_view(paths)
    for path, view in zip(paths, views):
        assert oracle.differences(path, view) == [], path
    labels = {i: c.label for i, c in enumerate(parse_dig_file(paths[0]).components)}
    crossing = sorted(sorted(labels[p[0]] for p in net["pins"])
                      for net in views[0]["nets"] if net["pins"])
    assert crossing == [["A", "X"], ["B", "Y"]]
