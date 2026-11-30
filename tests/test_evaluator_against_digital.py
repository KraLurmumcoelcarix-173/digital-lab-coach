"""
DLC's own evaluator against Digital, for the components whose reading
changed: each small circuit carries a testcase whose expected values are
computed by DLC, and Digital must pass it.
"""

import itertools

import pytest

from dlc.parser.dig_parser import parse_dig_file
from dlc.parser.models import Component, Position
from dlc.parser.pin_geometry import absolute_pin_positions
from dlc.sim.simulator import (
    _eval_barrel_shifter, _eval_bitextender, _eval_splitter, _rom_words,
)
from dlc.facts.width import pin_width
from dlc.testing.runner import find_digital_jar, run_digital_cli

pytestmark = pytest.mark.skipif(
    find_digital_jar() is None, reason="Digital.jar not configured",
)

X0, Y0 = 400, 400


def _attr(key, value) -> str:
    if isinstance(value, bool):
        body = f"<boolean>{'true' if value else 'false'}</boolean>"
    elif isinstance(value, int):
        body = f"<int>{value}</int>"
    elif key == "Data":
        body = f"<data>{value}</data>"
    elif key in ("direction", "barrelShifterMode", "intFormat"):
        body = f"<{key}>{value}</{key}>"
    else:
        body = f"<string>{value}</string>"
    return f"<entry><string>{key}</string>{body}</entry>"


def _el(name, x, y, attrs) -> str:
    return (f"<visualElement><elementName>{name}</elementName><elementAttributes>"
            f'{"".join(_attr(k, v) for k, v in attrs.items())}'
            f'</elementAttributes><pos x="{x}" y="{y}"/></visualElement>')


def _bench(tmp_path, name, attrs, rows, header):
    """One component at (X0, Y0); every input pin fed by an In to its left,
    every output pin read by an Out to its right; `rows` is the testcase."""
    comp = Component(element_name=name, position=Position(X0, Y0),
                     attributes=dict(attrs), label=None)
    elements, wires = [_el(name, X0, Y0, attrs)], []
    for pos, spec in absolute_pin_positions(comp):
        bits = pin_width(comp, spec.name) or 1
        if spec.direction == "in":
            elements.append(_el("In", pos.x - 100, pos.y,
                                {"Label": spec.name, "Bits": bits}))
            wires.append((pos.x - 100, pos.y, pos.x, pos.y))
        else:
            elements.append(_el("Out", pos.x + 100, pos.y,
                                {"Label": spec.name, "Bits": bits}))
            wires.append((pos.x, pos.y, pos.x + 100, pos.y))
    data = header + "\n" + "\n".join(" ".join(str(v) for v in r) for r in rows) + "\n"
    elements.append(
        '<visualElement><elementName>Testcase</elementName><elementAttributes>'
        f'<entry><string>Testdata</string><testData><dataString>{data}'
        '</dataString></testData></entry></elementAttributes>'
        '<pos x="100" y="100"/></visualElement>')
    path = tmp_path / f"{name}.dig"
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?><circuit><version>2</version>'
        f'<attributes/><visualElements>{"".join(elements)}</visualElements><wires>'
        + "".join(f'<wire><p1 x="{a}" y="{b}"/><p2 x="{c}" y="{d}"/></wire>'
                  for a, b, c, d in wires)
        + "</wires></circuit>", encoding="utf-8")
    return path, comp


def _digital_passes(path):
    code, output = run_digital_cli(str(path), find_digital_jar(), timeout=90)
    assert code == 0 and "passed" in output, output[-600:]


@pytest.mark.parametrize("mode,direction,signed", list(itertools.product(
    ("logical", "rotate", "arithmetic"), ("left", "right"), (False, True))))
def test_barrel_shifter_matches_digital(tmp_path, mode, direction, signed):
    attrs = {"Bits": 8}
    if mode != "logical":
        attrs["barrelShifterMode"] = mode
    if direction != "left":
        attrs["direction"] = direction
    if signed:
        attrs["barrelSigned"] = True
    comp = Component(element_name="BarrelShifter", position=Position(X0, Y0),
                     attributes=dict(attrs), label=None)
    sh_bits = pin_width(comp, "sh")
    assert sh_bits == (5 if signed else 4)
    rows = []
    for x in (0x01, 0x80, 0xA5, 0xFF):
        for sh in range(1 << sh_bits):
            rows.append((x, sh, _eval_barrel_shifter(comp, {"in": x, "sh": sh})["out"]))
    path, _ = _bench(tmp_path, "BarrelShifter", attrs, rows, "in sh out")
    _digital_passes(path)


@pytest.mark.parametrize("bits,expected", [(1, 1), (2, 2), (3, 2), (4, 3), (32, 6)])
def test_barrel_shifter_shift_input_width_matches_digital(tmp_path, bits, expected):
    attrs = {"Bits": bits}
    comp = Component(element_name="BarrelShifter", position=Position(X0, Y0),
                     attributes=dict(attrs), label=None)
    assert pin_width(comp, "sh") == expected
    path, _ = _bench(tmp_path, "BarrelShifter", attrs, [(1, 0, 1)], "in sh out")
    _digital_passes(path)


@pytest.mark.parametrize("fmt", [None, "dec", "bin", "oct"])
def test_rom_words_are_hex_whatever_the_display_format(tmp_path, fmt):
    attrs = {"AddrBits": 3, "Bits": 12, "Data": "10,a,11,2*101,7ff"}
    if fmt:
        attrs["intFormat"] = fmt
    comp = Component(element_name="ROM", position=Position(X0, Y0),
                     attributes=dict(attrs), label=None)
    words = _rom_words(comp)
    assert words == [0x10, 0xA, 0x11, 0x101, 0x101, 0x7FF]
    rows = [(a, 1, words[a] if a < len(words) else 0) for a in range(8)]
    path, _ = _bench(tmp_path, "ROM", attrs, rows, "A sel D")
    _digital_passes(path)
    parsed = [c for c in parse_dig_file(str(path)).components if c.element_name == "ROM"][0]
    assert _rom_words(parsed) == words


def test_bit_extender_left_at_its_defaults_matches_digital(tmp_path):
    comp = Component(element_name="BitExtender", position=Position(X0, Y0),
                     attributes={}, label=None)
    rows = [(x, _eval_bitextender(comp, {"in": x})["out"])
            for x in (0, 1, 0x7F, 0x80, 0xA5, 0xFF)]
    path, _ = _bench(tmp_path, "BitExtender", {}, rows, "in out")
    _digital_passes(path)


@pytest.mark.parametrize("attrs", [
    {},
    {"Input Splitting": "1*8"},
    {"Input Splitting": "8", "Output Splitting": "4*2"},
    {"Input Splitting": "2*2,4", "Output Splitting": "1*8"},
])
def test_splitter_defaults_and_shorthand_match_digital(tmp_path, attrs):
    comp = Component(element_name="Splitter", position=Position(X0, Y0),
                     attributes=dict(attrs), label=None)
    pins = [spec for _pos, spec in absolute_pin_positions(comp)]
    ins = [p.name for p in pins if p.direction == "in"]
    outs = [p.name for p in pins if p.direction == "out"]
    rows = []
    for seed in (0x00, 0xFF, 0xA5, 0x3C, 0x81):
        values, shift = {}, 0
        for name in ins:
            w = pin_width(comp, name)
            values[name] = (seed >> shift) & ((1 << w) - 1)
            shift += w
        got = _eval_splitter(comp, values)
        rows.append([values[n] for n in ins] + [got[n] for n in outs])
    path, _ = _bench(tmp_path, "Splitter", attrs, rows, " ".join(ins + outs))
    _digital_passes(path)
