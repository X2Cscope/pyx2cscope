"""Tests for X2CScope.reset_device().

The reset request itself is handled and tested in mchplnet (LNet.reset_device()).
"""

import os

import pytest

from pyx2cscope.x2cscope import ServiceResult, X2CScope
from tests import data
from tests.utils.serial_stub import fake_serial

elf_file_16 = os.path.join(os.path.dirname(data.__file__), "mc_foc_sl_fip_dspic33ck_mclv48v300w.elf")

RESETTING = ServiceResult(0, "No error")
NOT_SUPPORTED = ServiceResult(0x21, "Service not available")


@pytest.fixture
def scope(mocker):
    """X2CScope on a fake serial port."""
    fake_serial(mocker, 16)
    return X2CScope(elf_file=elf_file_16, port="COM11")


@pytest.mark.parametrize("result", [RESETTING, NOT_SUPPORTED])
def test_reset_returns_mchplnet_result(scope, mocker, result):
    """reset_device() returns the (code, text) result of mchplnet unchanged."""
    mock = mocker.patch.object(scope.lnet, "reset_device", return_value=result)
    code, text = scope.reset_device()
    assert (code, text) == result
    mock.assert_called_once_with()


def test_reset_raises_mchplnet_errors(scope, mocker):
    """Errors that are not a device answer, e.g. a closed port, are raised."""
    mocker.patch.object(scope.lnet, "reset_device", side_effect=ConnectionError("port closed"))
    with pytest.raises(ConnectionError):
        scope.reset_device()
