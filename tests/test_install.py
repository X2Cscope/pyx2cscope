"""Integration test to check if after install, PyX2CScope outputs the expected behavior."""

import os
import subprocess
import sys

import pyx2cscope
from mchplnet.services.frame_device_info import DeviceInfo
from mchplnet.services.frame_load_parameter import LoadScopeData
from pyx2cscope.x2cscope import X2CScope
from tests import data
from tests.utils.serial_stub import DEVICE_PROFILE_ARM, fake_serial

elf_file_16 = os.path.join(
    os.path.dirname(data.__file__), "mc_foc_sl_fip_dspic33ck_mclv48v300w.elf"
)
elf_file_32 = os.path.join(os.path.dirname(data.__file__), "qspin_foc_same54.elf")

PROCESSOR_16_BIT_LENGTH = 2
PROCESSOR_32_BIT_LENGTH = 4


def test_x2cscope_install_serial_16(mocker):
    """Using a fake serial interface with a 16 bit device, check the device_info and scope_data frames."""
    fake_serial(mocker, 16)
    pyx2cscope = X2CScope(elf_file=elf_file_16, port="COM11")
    device_info: DeviceInfo = pyx2cscope.lnet.device_info
    assert device_info.uc_width == PROCESSOR_16_BIT_LENGTH, "wrong processor bit length"
    assert (
        device_info.processor_id == "__GENERIC_MICROCHIP_DSPIC__"
    ), "unknown processor"
    scope_data: LoadScopeData = pyx2cscope.lnet.scope_data
    assert scope_data.scope_state == 0, "wrong scope state value"
    assert scope_data.data_array_size == 15000, "wrong scope data size"  # noqa: PLR2004


def test_x2cscope_install_serial_32(mocker):
    """Using a fake serial interface with a 32 bit device, check the device_info and scope_data frames."""
    fake_serial(mocker, 32, device_profile=DEVICE_PROFILE_ARM)
    pyx2cscope = X2CScope(elf_file=elf_file_32, port="COM11")
    device_info: DeviceInfo = pyx2cscope.lnet.device_info
    assert device_info.uc_width == PROCESSOR_32_BIT_LENGTH, "wrong processor bit length"
    assert (
        device_info.processor_id == "__GENERIC_ARM_ARMV7__"
    ), "unknown processor"
    scope_data: LoadScopeData = pyx2cscope.lnet.scope_data
    assert scope_data.scope_state == 0, "wrong scope state value"
    assert scope_data.data_array_size == 8192, "wrong scope array size"  # noqa: PLR2004


def test_x2cscope_install_script_bin():
    """Test if the script scripts/pyx2cscope executable is installed correctly."""
    result = subprocess.run(
        [sys.executable, "-m", "pyx2cscope", "-v"],
        capture_output=True,
        text=True, check=False,
    )
    version = result.stdout.strip().split(" ")[-1].strip()
    assert version == pyx2cscope.__version__, "x2cscope script not working"


def test_required_libraries_importable():
    """Check that the libraries of the dev install (core, app and examples extras) are importable."""
    import importlib

    required = {
        "serial": "pyserial",
        "can": "python-can",
        "yaml": "pyyaml",
        "numpy": "numpy",
        "matplotlib": "matplotlib",
        "fastapi": "fastapi",
        "uvicorn": "uvicorn",
        "webview": "pywebview",
        "elftools": "pyelftools",
        "pandas": "pandas",
    }
    missing = []
    for module, package in required.items():
        if importlib.util.find_spec(module) is None:
            missing.append(package)
    assert not missing, f"Missing required packages: {', '.join(missing)}"
