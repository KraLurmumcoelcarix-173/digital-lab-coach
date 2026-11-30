"""
Several ROM outputs on one wire are a bus in Digital: a ROM that is not
selected lets go of the wire. DLC does not model that, so it must say so
instead of calling the wiring a short circuit.
"""

from dlc.analyzer import check_all_l1
from dlc.parser.dig_parser import parse_dig_file


def _el(name, x, y, **attrs):
    entries = "".join(
        f"<entry><string>{k}</string>"
        + (f"<int>{v}</int>" if isinstance(v, int) else f"<string>{v}</string>")
        + "</entry>"
        for k, v in attrs.items())
    return (f"<visualElement><elementName>{name}</elementName>"
            f"<elementAttributes>{entries}</elementAttributes>"
            f'<pos x="{x}" y="{y}"/></visualElement>')


def _wire(x1, y1, x2, y2):
    return f'<wire><p1 x="{x1}" y="{y1}"/><p2 x="{x2}" y="{y2}"/></wire>'


def _circuit(elements, wires):
    return ('<?xml version="1.0" encoding="utf-8"?>'
            "<circuit><version>2</version><attributes/>"
            f'<visualElements>{"".join(elements)}</visualElements>'
            f'<wires>{"".join(wires)}</wires></circuit>')


# ROM pins: A at the anchor, sel 40 below it, D at (+60, +20).
_ROM1 = [
    _el("In", 100, 100, Label="addr", Bits=2),
    _el("In", 160, 140, Label="s1"),
    _el("ROM", 200, 100, AddrBits=2, Bits=8),
]
_ROM1_WIRES = [
    _wire(100, 100, 140, 100), _wire(140, 100, 200, 100),
    _wire(160, 140, 200, 140),
]


def _issues(tmp_path, elements, wires):
    path = tmp_path / "bus.dig"
    path.write_text(_circuit(elements, wires), encoding="utf-8")
    return check_all_l1(parse_dig_file(str(path))).issues


def test_two_rom_outputs_on_one_wire_are_reported_as_not_supported(tmp_path):
    elements = _ROM1 + [
        _el("In", 160, 240, Label="s2"),
        _el("ROM", 200, 200, AddrBits=2, Bits=8),
        _el("Out", 340, 120, Label="bus", Bits=8),
    ]
    wires = _ROM1_WIRES + [
        _wire(140, 100, 140, 200), _wire(140, 200, 200, 200),
        _wire(160, 240, 200, 240),
        _wire(260, 120, 300, 120), _wire(300, 120, 300, 220),
        _wire(260, 220, 300, 220), _wire(300, 120, 340, 120),
    ]
    issues = _issues(tmp_path, elements, wires)
    kinds = [i.kind for i in issues]
    assert "multi_driver" not in kinds, [i.title for i in issues]
    card = [i for i in issues if i.kind == "unsupported_element"]
    assert len(card) == 1
    assert card[0].severity.value == "error"
    assert "three-state" in card[0].title
    assert "not a mistake in your circuit" in card[0].message


def test_a_rom_output_tied_to_a_gate_output_is_still_a_short(tmp_path):
    elements = _ROM1 + [
        _el("In", 160, 300, Label="p", Bits=8),
        _el("In", 160, 340, Label="q", Bits=8),
        _el("And", 200, 300, Bits=8),
        _el("Out", 340, 120, Label="bus", Bits=8),
    ]
    wires = _ROM1_WIRES + [
        _wire(160, 300, 200, 300), _wire(160, 340, 200, 340),
        _wire(260, 120, 300, 120), _wire(300, 120, 300, 320),
        _wire(260, 320, 300, 320), _wire(300, 120, 340, 120),
    ]
    issues = _issues(tmp_path, elements, wires)
    shorts = [i for i in issues if i.kind == "multi_driver"]
    assert len(shorts) == 1 and shorts[0].severity.value == "error"
    assert "unsupported_element" not in [i.kind for i in issues]


def test_one_rom_alone_is_not_a_bus(tmp_path):
    elements = _ROM1 + [_el("Out", 340, 120, Label="bus", Bits=8)]
    wires = _ROM1_WIRES + [_wire(260, 120, 340, 120)]
    kinds = [i.kind for i in _issues(tmp_path, elements, wires)]
    assert "multi_driver" not in kinds and "unsupported_element" not in kinds


def test_the_summary_does_not_count_a_rom_bus_as_a_short(tmp_path):
    from dlc.parser.netlist import build_netlist
    from dlc.web.graph_export import circuit_summary

    elements = _ROM1 + [
        _el("In", 160, 240, Label="s2"),
        _el("ROM", 200, 200, AddrBits=2, Bits=8),
        _el("Out", 340, 120, Label="bus", Bits=8),
    ]
    wires = _ROM1_WIRES + [
        _wire(140, 100, 140, 200), _wire(140, 200, 200, 200),
        _wire(160, 240, 200, 240),
        _wire(260, 120, 300, 120), _wire(300, 120, 300, 220),
        _wire(260, 220, 300, 220), _wire(300, 120, 340, 120),
    ]
    path = tmp_path / "bus.dig"
    path.write_text(_circuit(elements, wires), encoding="utf-8")
    circuit = parse_dig_file(str(path))
    summary = circuit_summary(circuit, build_netlist(circuit))
    assert summary["net_stats"]["multi_driver"] == 0
