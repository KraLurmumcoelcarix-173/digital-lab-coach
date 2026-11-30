"""
Digital leaves a setting out of the file when it still has its default
value. DLC must then assume Digital's default, not its own guess. The
values below are what Digital v0.31 itself reports.
"""

from dlc.facts.width import pin_width
from dlc.parser import defaults
from dlc.parser.models import Component, Position
from dlc.parser.pin_geometry import absolute_pin_positions
from dlc.sim.simulator import _eval_bitextender, _eval_splitter
from dlc.web.graph_export import _node_display_label

DIGITAL_V0_31 = {
    "INPUT_SPLITTING": "4,4",
    "OUTPUT_SPLITTING": "8",
    "BIT_EXTENDER_INPUT_BITS": 8,
    "BIT_EXTENDER_OUTPUT_BITS": 16,
    "ROM_ADDR_BITS": 2,
    "REGISTER_FILE_ADDR_BITS": 2,
    "CONST_VALUE": 1,
}


def _mk(element_name, **attrs) -> Component:
    return Component(element_name=element_name, position=Position(x=0, y=0),
                     attributes=attrs, label=attrs.get("Label"))


def test_dlc_uses_the_defaults_digital_reports():
    assert {k: getattr(defaults, k) for k in DIGITAL_V0_31} == DIGITAL_V0_31


def test_splitter_left_at_its_defaults_joins_two_nibbles_into_a_byte():
    comp = _mk("Splitter")
    pins = [(spec.name, pos.x, pos.y) for pos, spec in absolute_pin_positions(comp)]
    assert pins == [("in0", 0, 0), ("in1", 0, 20), ("out0", 20, 0)]
    assert [pin_width(comp, n) for n in ("in0", "in1", "out0")] == [4, 4, 8]
    assert _eval_splitter(comp, {"in0": 0xA, "in1": 0x5}) == {"out0": 0x5A}


def test_splitter_with_only_one_side_set_keeps_the_other_default():
    only_in = _mk("Splitter", **{"Input Splitting": "1*8"})
    assert [s.name for _p, s in absolute_pin_positions(only_in)] == (
        [f"in{i}" for i in range(8)] + ["out0"])
    assert pin_width(only_in, "out0") == 8
    only_out = _mk("Splitter", **{"Output Splitting": "4,4"})
    assert [s.name for _p, s in absolute_pin_positions(only_out)] == (
        ["in0", "in1", "out0", "out1"])
    assert pin_width(only_out, "in1") == 4


def test_bit_extender_left_at_its_defaults_extends_8_bits_to_16():
    comp = _mk("BitExtender")
    assert (pin_width(comp, "in"), pin_width(comp, "out")) == (8, 16)
    assert _eval_bitextender(comp, {"in": 0x80}) == {"out": 0xFF80}
    assert _eval_bitextender(comp, {"in": 0x7F}) == {"out": 0x007F}


def test_bit_extender_with_only_one_width_set_keeps_the_other_default():
    to32 = _mk("BitExtender", outputBits=32)
    assert (pin_width(to32, "in"), pin_width(to32, "out")) == (8, 32)
    assert _eval_bitextender(to32, {"in": 0xFF}) == {"out": 0xFFFFFFFF}
    from1 = _mk("BitExtender", inputBits=1)
    assert (pin_width(from1, "in"), pin_width(from1, "out")) == (1, 16)
    assert _eval_bitextender(from1, {"in": 1}) == {"out": 0xFFFF}


def test_rom_and_register_file_left_at_default_have_two_address_bits():
    assert pin_width(_mk("ROM"), "A") == 2
    assert pin_width(_mk("ROM", AddrBits=10), "A") == 10
    for pin in ("Rw", "Ra", "Rb"):
        assert pin_width(_mk("RegisterFile"), pin) == 2
        assert pin_width(_mk("RegisterFile", AddrBits=5), pin) == 5


def test_a_constant_left_at_its_default_is_shown_as_one():
    assert _node_display_label(3, _mk("Const")).startswith("Const(1)")
    assert _node_display_label(3, _mk("Const", Value=0)).startswith("Const(0)")
