"""Unit tests for bitfield variables: range check, neighbour bits and sign extension."""

import pytest

from pyx2cscope.variable.variable import VariableInfo, VariableInt16, VariableUint16

ADDRESS = 0x1000
WORD_BYTES = 2
WORD_BITS = 16
ALL_ONES = 0xFFFF


class FakeLNet:
    """Minimal in-memory replacement for LNet get_ram/put_ram."""

    def __init__(self):
        """Create an empty memory."""
        self.memory = bytearray(64)

    def get_ram(self, address, size):
        """Return size bytes starting at address."""
        offset = address - ADDRESS
        return bytearray(self.memory[offset : offset + size])

    def put_ram(self, address, size, data):
        """Write size bytes at address."""
        offset = address - ADDRESS
        self.memory[offset : offset + size] = data[:size]

    def word(self):
        """Return the 16-bit word at ADDRESS."""
        return int.from_bytes(self.memory[0:WORD_BYTES], "little")

    def set_word(self, value):
        """Set the 16-bit word at ADDRESS."""
        self.memory[0:WORD_BYTES] = value.to_bytes(WORD_BYTES, "little")


def make_field(variable_class, l_net, lsb, width):
    """Create a bitfield variable at bit position lsb with the given width.

    The parser stores DW_AT_bit_offset, which counts from the MSB of the container.
    """
    info = VariableInfo(
        name=f"field_{lsb}_{width}", type="short", byte_size=WORD_BYTES, bit_size=width,
        bit_offset=WORD_BITS - lsb - width, address=ADDRESS, array_size=0, valid_values={},
    )
    return variable_class(l_net, info)


@pytest.mark.parametrize(("lsb", "width"), [(0, 1), (1, 2), (3, 3), (7, 3), (10, 2)])
def test_unsigned_bitfield_keeps_neighbours(lsb, width):
    """Every value of the field can be written without changing the other bits."""
    l_net = FakeLNet()
    field = make_field(VariableUint16, l_net, lsb, width)
    mask = ((1 << width) - 1) << lsb
    for background in (0, ALL_ONES):
        for value in range(1 << width):
            l_net.set_word(background)
            field.set_value(value)
            assert l_net.word() == (background & ~mask) | (value << lsb)
            assert field.get_value() == value


@pytest.mark.parametrize(("width", "too_big"), [(1, 2), (2, 4), (3, 8)])
def test_unsigned_bitfield_rejects_out_of_range(width, too_big):
    """A value that does not fit in the field raises ValueError and nothing is written."""
    l_net = FakeLNet()
    field = make_field(VariableUint16, l_net, 3, width)
    with pytest.raises(ValueError):
        field.set_value(too_big)
    with pytest.raises(ValueError):
        field.set_value(-1)
    assert l_net.word() == 0


def test_signed_bitfield_range_and_sign_extension():
    """A signed 3-bit field holds -4..3 and reads negative values back sign-extended."""
    l_net = FakeLNet()
    width = 3
    lsb = 7
    field = make_field(VariableInt16, l_net, lsb, width)
    for value in range(-(1 << (width - 1)), 1 << (width - 1)):
        l_net.set_word(ALL_ONES)
        field.set_value(value)
        assert field.get_value() == value
        assert l_net.word() | (((1 << width) - 1) << lsb) == ALL_ONES  # neighbours untouched
    for too_big in (-(1 << (width - 1)) - 1, 1 << (width - 1)):
        with pytest.raises(ValueError):
            field.set_value(too_big)
