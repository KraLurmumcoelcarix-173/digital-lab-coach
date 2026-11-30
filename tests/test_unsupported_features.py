"""
A setting DLC reads but cannot simulate is reported as "not supported
yet", and input DLC cannot read never stops the analysis.
"""

from dlc.analyzer import check_all_l1
from dlc.analyzer.unsupported_element import check_unsupported_elements
from dlc.parser.dig_parser import parse_dig_file
from dlc.parser.xref import resolve_references
import xml.etree.ElementTree as ET


def _el(name, x, y, attrs=""):
    return (f"<visualElement><elementName>{name}</elementName>"
            f"<elementAttributes>{attrs}</elementAttributes>"
            f'<pos x="{x}" y="{y}"/></visualElement>')


def _s(key, value):
    return f"<entry><string>{key}</string><string>{value}</string></entry>"


def _i(key, value):
    return f"<entry><string>{key}</string><int>{value}</int></entry>"


def _wire(x1, y1, x2, y2):
    return f'<wire><p1 x="{x1}" y="{y1}"/><p2 x="{x2}" y="{y2}"/></wire>'


def _circuit(elements, wires=()):
    return ('<?xml version="1.0" encoding="utf-8"?>'
            "<circuit><version>2</version><attributes/>"
            f'<visualElements>{"".join(elements)}</visualElements>'
            f'<wires>{"".join(wires)}</wires></circuit>')


_INVERTED_CLOCK = ("<entry><string>inverterConfig</string>"
                   "<inverterConfig><string>C</string></inverterConfig></entry>")


def _register_circuit(clock_attrs, clock_x):
    # D at (300,300), C at (clock_x, 320), en at (300,340), Q at (360,320)
    return _circuit(
        [_el("In", 200, 300, _s("Label", "d")),
         _el("Clock", 200, 320, _s("Label", "clk")),
         _el("Const", 200, 340),
         _el("Register", 300, 300, clock_attrs),
         _el("Out", 420, 320, _s("Label", "q"))],
        [_wire(200, 300, 300, 300), _wire(200, 320, clock_x, 320),
         _wire(200, 340, 300, 340), _wire(360, 320, 420, 320)])


def test_register_with_inverted_clock_is_wired_right_and_reported_once(tmp_path):
    p = tmp_path / "falling.dig"
    p.write_text(_register_circuit(_INVERTED_CLOCK, 280), encoding="utf-8")
    circuit = parse_dig_file(str(p))
    assert [i.kind for i in check_all_l1(circuit).issues] == []
    cards = check_unsupported_elements(circuit)
    assert len(cards) == 1
    assert "Register with an inverted input" in cards[0].title


def test_plain_register_is_supported(tmp_path):
    p = tmp_path / "rising.dig"
    p.write_text(_register_circuit("", 300), encoding="utf-8")
    circuit = parse_dig_file(str(p))
    assert [i.kind for i in check_all_l1(circuit).issues] == []
    assert check_unsupported_elements(circuit) == []


def test_a_splitter_definition_dlc_cannot_read_does_not_stop_the_analysis(tmp_path):
    for bad in ("4;4", "4 4", "1x8", "0x4,4"):
        p = tmp_path / "typo.dig"
        p.write_text(_circuit(
            [_el("In", 200, 300, _s("Label", "a") + _i("Bits", 8)),
             _el("Splitter", 300, 300,
                 _s("Input Splitting", "8") + _s("Output Splitting", bad)),
             _el("Out", 400, 300, _s("Label", "y") + _i("Bits", 4))],
            [_wire(200, 300, 300, 300), _wire(320, 300, 400, 300)]),
            encoding="utf-8")
        issues = check_all_l1(parse_dig_file(str(p))).issues
        assert isinstance(issues, list), bad


def test_an_element_with_children_is_not_treated_as_a_pointer():
    root = ET.fromstring(
        '<circuit><a><b v="1"/></a>'
        '<a reference="../a"><keep v="2"/></a></circuit>')
    assert resolve_references(root) == 0
    second = root.findall("a")[1]
    assert [c.tag for c in second] == ["keep"]
