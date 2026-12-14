"""A failed read of a variable logs the real cause once and returns None."""

import logging
from unittest.mock import MagicMock

import pytest

from pyx2cscope.variable.variable import VariableFloat, VariableInfo, VariableUint16

ADDRESS = 0x1000


def _variable(cls, name):
    l_net = MagicMock()
    l_net.get_ram.side_effect = TimeoutError("no response from the device")
    info = VariableInfo(name=name, type="float", byte_size=4, bit_size=0, bit_offset=0, address=ADDRESS,
                        array_size=0, valid_values={})
    return cls(l_net, info)


def test_timeout_is_logged_once_with_the_variable(caplog):
    """The log names the variable and the timeout, not a follow-up error of converting None."""
    with caplog.at_level(logging.ERROR):
        assert _variable(VariableFloat, "motor.speed").get_value() is None
    messages = [r.getMessage() for r in caplog.records]
    assert messages == ["reading motor.speed: no response from the device"]


def test_bitfield_write_does_not_use_a_failed_read():
    """Writing a bitfield needs the current value: a failed read raises its error and nothing is written."""
    var = _variable(VariableUint16, "flags")
    var.info.bit_size, var.info.bit_offset = 1, 15
    with pytest.raises(TimeoutError):
        var.set_value(1)
    var.l_net.put_ram.assert_not_called()
