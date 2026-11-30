import pytest

from dlc.analyzer import check_all_l1
from dlc.parser.dig_parser import parse_dig_file
from dlc.parser.models import Component, Position
from dlc.parser.netlist import build_netlist
from dlc.parser.pin_geometry import absolute_pin_positions
from dlc.testing.runner import find_digital_jar, run_digital_cli


def _el(name, x, y, rotation=None, **attrs):
    entries = "".join(
        f"<entry><string>{k}</string>"
        + (f"<int>{v}</int>" if isinstance(v, int) else f"<string>{v}</string>")
        + "</entry>"
        for k, v in attrs.items())
    if rotation is not None:
        entries += ('<entry><string>rotation</string>'
                    f'<rotation rotation="{rotation}"/></entry>')
    return (f"<visualElement><elementName>{name}</elementName>"
            f"<elementAttributes>{entries}</elementAttributes>"
            f'<pos x="{x}" y="{y}"/></visualElement>')


def _test(data):
    return ("<visualElement><elementName>Testcase</elementName>"
            "<elementAttributes><entry><string>Testdata</string><testData>"
            f"<dataString>{data}</dataString></testData></entry>"
            '</elementAttributes><pos x="100" y="500"/></visualElement>')


def _wire(x1, y1, x2, y2):
    return f'<wire><p1 x="{x1}" y="{y1}"/><p2 x="{x2}" y="{y2}"/></wire>'


def _circuit(elements, wires):
    return ('<?xml version="1.0" encoding="utf-8"?>'
            "<circuit><version>2</version><attributes/>"
            f'<visualElements>{"".join(elements)}</visualElements>'
            f'<wires>{"".join(wires)}</wires></circuit>')


_AY = _test("A Y\n0 0\n1 1")
_ABY = _test("A B Y\n0 0 0\n0 1 0\n1 0 0\n1 1 1")

# An In and an Out have their one pin at their own position. A two-input
# And at (200, 100) has its inputs at (200, 100) and (200, 140) and its
# output at (260, 120).
_IN_A = _el("In", 100, 100, Label="A")
_IN_B = _el("In", 100, 140, Label="B")
_AND = _el("And", 200, 100)
_AND_IN_WIRES = [_wire(100, 100, 200, 100), _wire(100, 140, 200, 140)]


def _turned_and(step):
    """A two-input And turned by 90 degrees at (300, 300). Its inputs sit
    side by side; the wire to the second one ends `step` away from the pin
    along that row."""
    gate = Component(element_name="And", position=Position(300, 300),
                     attributes={"rotation": 1}, label=None)
    pins = {spec.name: (pos.x, pos.y) for pos, spec in absolute_pin_positions(gate)}
    (ax, ay), (bx, by), (yx, yy) = pins["in0"], pins["in1"], pins["Y"]
    assert ay == by and ax != bx, "inputs of a turned gate lie in one row"
    down = 100 if ay > yy else -100
    elements = [
        _el("And", 300, 300, rotation=1),
        _el("In", ax, ay + down, Label="A"),
        _el("In", bx + step, by + down, Label="B"),
        _el("Out", yx, yy - down, Label="Y"),
        _ABY,
    ]
    wires = [
        _wire(ax, ay + down, ax, ay),
        _wire(bx + step, by + down, bx + step, by),
        _wire(yx, yy, yx, yy - down),
    ]
    return elements, wires


# name -> (elements, wires, Digital passes)
CASES = {
    "wire_end_on_the_pin": (
        [_IN_A, _el("Out", 300, 100, Label="Y"), _AY],
        [_wire(100, 100, 300, 100)], True),
    "wire_stops_one_step_before_an_input_pin": (
        [_IN_A, _el("Out", 300, 100, Label="Y"), _AY],
        [_wire(100, 100, 280, 100)], False),
    "wire_starts_one_step_after_an_output_pin": (
        [_IN_A, _el("Out", 300, 100, Label="Y"), _AY],
        [_wire(120, 100, 300, 100)], False),
    "two_pins_touch_without_a_wire": (
        [_IN_A, _el("Out", 100, 100, Label="Y"), _AY], [], True),
    "tunnels_on_pins_without_a_wire": (
        [_IN_A, _el("Tunnel", 100, 100, NetName="t"),
         _el("Tunnel", 300, 100, NetName="t"),
         _el("Out", 300, 100, Label="Y"), _AY], [], True),
    "tunnels_on_wire_ends": (
        [_IN_A, _el("Tunnel", 140, 100, NetName="t"),
         _el("Tunnel", 260, 100, NetName="t"),
         _el("Out", 300, 100, Label="Y"), _AY],
        [_wire(100, 100, 140, 100), _wire(260, 100, 300, 100)], True),
    "input_pin_on_the_middle_of_a_wire": (
        [_IN_A, _el("Out", 200, 100, Label="Y"), _AY],
        [_wire(100, 100, 300, 100)], False),
    "output_pin_on_the_middle_of_a_wire": (
        [_el("In", 200, 100, Label="A"), _el("Out", 300, 100, Label="Y"), _AY],
        [_wire(100, 100, 300, 100)], False),
    "gate_wired_exactly": (
        [_IN_A, _IN_B, _AND, _el("Out", 400, 120, Label="Y"), _ABY],
        _AND_IN_WIRES + [_wire(260, 120, 400, 120)], True),
    "gate_input_wire_one_row_off": (
        [_IN_A, _el("In", 100, 120, Label="B"), _AND,
         _el("Out", 400, 120, Label="Y"), _ABY],
        [_wire(100, 100, 200, 100), _wire(100, 120, 200, 120),
         _wire(260, 120, 400, 120)], False),
    "gate_output_wire_starts_one_step_away": (
        [_IN_A, _IN_B, _AND, _el("Out", 400, 120, Label="Y"), _ABY],
        _AND_IN_WIRES + [_wire(280, 120, 400, 120)], False),
    "gate_output_touches_the_out_pin": (
        [_IN_A, _IN_B, _AND, _el("Out", 260, 120, Label="Y"), _ABY],
        _AND_IN_WIRES, True),
    "tunnel_one_step_from_a_gate_output": (
        [_IN_A, _IN_B, _AND, _el("Tunnel", 280, 120, NetName="t"),
         _el("Tunnel", 380, 120, NetName="t"),
         _el("Out", 400, 120, Label="Y"), _ABY],
        _AND_IN_WIRES + [_wire(380, 120, 400, 120)], False),
    "tunnel_on_a_gate_output": (
        [_IN_A, _IN_B, _AND, _el("Tunnel", 260, 120, NetName="t"),
         _el("Tunnel", 380, 120, NetName="t"),
         _el("Out", 400, 120, Label="Y"), _ABY],
        _AND_IN_WIRES + [_wire(380, 120, 400, 120)], True),
    "turned_gate_wired_exactly": (*_turned_and(0), True),
    "turned_gate_input_wire_one_step_along_the_row": (*_turned_and(20), False),
}


def _load(tmp_path, name):
    elements, wires, _passes = CASES[name]
    path = tmp_path / f"{name}.dig"
    path.write_text(_circuit(elements, wires), encoding="utf-8")
    circuit = parse_dig_file(str(path))
    return path, circuit, build_netlist(circuit)


def _errors(circuit):
    return [i for i in check_all_l1(circuit).issues if i.severity.value == "error"]


def _partners(circuit, netlist, element_name, pin_name):
    """The other pins on the net of the first `element_name` pin `pin_name`,
    as (element name, pin name)."""
    for net in netlist.nets:
        for pin in net.pins:
            if pin.element_name == element_name and pin.pin_name == pin_name:
                return {(p.element_name, p.pin_name) for p in net.pins if p is not pin}
    raise AssertionError(f"no pin {element_name}.{pin_name}")


@pytest.mark.parametrize("name", sorted(CASES))
def test_dlc_reports_an_error_exactly_where_digital_refuses(tmp_path, name):
    _path, circuit, _netlist = _load(tmp_path, name)
    passes = CASES[name][2]
    errors = _errors(circuit)
    if passes:
        assert not errors, [(i.kind, i.title) for i in errors]
    else:
        assert errors, "Digital refuses this circuit; DLC found nothing"


def test_gate_input_one_row_off_is_left_unconnected(tmp_path):
    _path, circuit, netlist = _load(tmp_path, "gate_input_wire_one_row_off")
    assert _partners(circuit, netlist, "And", "in1") == set()
    assert _partners(circuit, netlist, "And", "in0") == {("In", "out")}
    assert "dangling_input" in [i.kind for i in _errors(circuit)]


def test_gate_output_does_not_reach_for_a_wire_end_nearby(tmp_path):
    _path, circuit, netlist = _load(tmp_path, "gate_output_wire_starts_one_step_away")
    assert _partners(circuit, netlist, "And", "Y") == set()


def test_gate_output_does_not_reach_for_a_tunnel_nearby(tmp_path):
    _path, circuit, netlist = _load(tmp_path, "tunnel_one_step_from_a_gate_output")
    assert _partners(circuit, netlist, "And", "Y") == set()


def test_touching_pins_and_tunnels_are_connected(tmp_path):
    _path, circuit, netlist = _load(tmp_path, "gate_output_touches_the_out_pin")
    assert _partners(circuit, netlist, "And", "Y") == {("Out", "in")}
    _path, circuit, netlist = _load(tmp_path, "tunnel_on_a_gate_output")
    assert ("Out", "in") in _partners(circuit, netlist, "And", "Y")


def test_turned_gate_follows_the_same_rule(tmp_path):
    _path, circuit, netlist = _load(tmp_path, "turned_gate_wired_exactly")
    assert _partners(circuit, netlist, "And", "in1") == {("In", "out")}
    _path, circuit, netlist = _load(
        tmp_path, "turned_gate_input_wire_one_step_along_the_row")
    assert _partners(circuit, netlist, "And", "in1") == set()


@pytest.mark.skipif(find_digital_jar() is None,
                    reason="Digital.jar not configured")
@pytest.mark.parametrize("name", sorted(CASES))
def test_digital_gives_the_recorded_answer(tmp_path, name):
    path, _circuit_obj, _netlist = _load(tmp_path, name)
    code, output = run_digital_cli(str(path), find_digital_jar(), timeout=90)
    passed = code == 0 and "passed" in output
    assert passed == CASES[name][2], output[-400:]
