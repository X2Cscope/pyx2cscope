"""Shared pytest fixtures for all tests.

This module provides the ELF files and the serial mocks used by many tests.
"""

import os

import pytest

from tests import data
from tests.utils.serial_stub import SerialStub, fake_serial

# Test data paths
TEST_DATA_DIR = os.path.dirname(data.__file__)
TEST_ELF_FILE = os.path.join(TEST_DATA_DIR, "mc_foc_sl_fip_dspic33ck_mclv48v300w.elf")
TEST_ELF_FILE_32BIT = os.path.join(TEST_DATA_DIR, "qspin_foc_same54.elf")


@pytest.fixture
def elf_file_path():
    """Provide path to test ELF file (16-bit)."""
    return TEST_ELF_FILE


@pytest.fixture
def elf_file_path_32bit():
    """Provide path to test ELF file (32-bit)."""
    return TEST_ELF_FILE_32BIT


@pytest.fixture
def mock_serial_16bit(mocker):
    """Mock serial connection for 16-bit device."""
    fake_serial(mocker, 16)


@pytest.fixture
def mock_serial_32bit(mocker):
    """Mock serial connection for 32-bit device."""
    fake_serial(mocker, 32)


@pytest.fixture
def serial_stub_16bit():
    """Create a SerialStub instance for 16-bit device."""
    return SerialStub(uc_width=16)


@pytest.fixture
def serial_stub_32bit():
    """Create a SerialStub instance for 32-bit device."""
    return SerialStub(uc_width=32)


@pytest.fixture
def mock_x2cscope(mocker):
    """Create a mock X2CScope instance."""
    from unittest.mock import MagicMock

    mock = MagicMock()
    mock.is_connected.return_value = False
    mock.get_variable_list.return_value = []
    mock.get_device_info.return_value = {
        "processor_id": "test",
        "uc_width": 16,
        "date": "Jan 12024",
        "time": "1200",
        "monitor_date": "Jan 12024",
        "monitor_time": "1200",
        "monitor_version": 5,
        "app_version": "1.0.0",
    }
    return mock
