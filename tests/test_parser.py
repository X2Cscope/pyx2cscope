"""Execute unit tests related to the parser class for 16 and 32 bits."""

import os

from pyx2cscope.parser import generic_parser
from pyx2cscope.parser.generic_parser import GenericParser
from pyx2cscope.variable.variable_factory import FileType
from pyx2cscope.x2cscope import X2CScope
from tests import data
from tests.utils.serial_stub import DEVICE_PROFILE_ARM, DEVICE_PROFILE_DSPIC33A, fake_serial


class TestParser:
    """Parser related unit tests."""

    LATE3_BIT_MASK = 0x0008
    DMA0CH_ADDRESS = 8976
    DMA0STAT_ADDRESS = 8984
    DMA0CH_BYTE_SIZE = 4

    elf_file_16 = os.path.join(
        os.path.dirname(data.__file__), "MCAF_ZSMT_dsPIC33CK.elf"
    )
    elf_file_32 = os.path.join(
        os.path.dirname(data.__file__), "qspin_foc_same54.elf"
    )

    elf_file_dspic33ak = os.path.join(
        os.path.dirname(data.__file__), "dsPIC33ak128mc106_foc.elf"
    )

    def test_sfr_bitfield_aliases_dspic33ck(self, mocker):
        """Check dsPIC33CK SFR bitfields are exposed with nested and flat aliases."""
        serial_stub = fake_serial(mocker, 16)
        x2c_scope = X2CScope(port="COM14", elf_file=self.elf_file_16)
        late_bit = x2c_scope.get_variable("LATE3", sfr=True)
        late_bit_nested = x2c_scope.get_variable("LATEbits.LATE3", sfr=True)

        assert late_bit is not None
        assert late_bit_nested is not None
        assert late_bit.info.address == late_bit_nested.info.address
        assert late_bit.info.bit_size == 1

        serial_stub.mock_memory[late_bit.info.address] = 0
        late_bit.set_value(int("1"))
        assert serial_stub.mock_memory[late_bit.info.address] == self.LATE3_BIT_MASK
        assert late_bit.get_value() == 1

    def test_sfr_bitfield_aliases_dspic33a(self, mocker):
        """Check dsPIC33A SFR bitfields are exposed with nested and flat aliases."""
        fake_serial(mocker, 32, device_profile=DEVICE_PROFILE_DSPIC33A)
        x2c_scope = X2CScope(port="COM14")
        x2c_scope.import_variables(self.elf_file_dspic33ak)

        ansela_bit = x2c_scope.get_variable("ANSELA0", sfr=True)
        ansela_bit_nested = x2c_scope.get_variable("ANSELAbits.ANSELA0", sfr=True)

        assert ansela_bit is not None
        assert ansela_bit_nested is not None
        assert ansela_bit.info.address == ansela_bit_nested.info.address
        assert ansela_bit.info.bit_size == 1

    def test_symbol_only_sfr_is_listed_with_address(self, mocker):
        """Check symbol-only SFRs like DMA0CH are exposed with their absolute address."""
        fake_serial(mocker, 32, device_profile=DEVICE_PROFILE_DSPIC33A)
        x2c_scope = X2CScope(port="COM14")
        x2c_scope.import_variables(self.elf_file_dspic33ak)

        dma0ch = x2c_scope.get_variable("DMA0CH", sfr=True)
        dma0stat = x2c_scope.get_variable("DMA0STAT", sfr=True)

        assert dma0ch is not None
        assert dma0stat is not None
        assert dma0ch.info.address == self.DMA0CH_ADDRESS
        assert dma0stat.info.address == self.DMA0STAT_ADDRESS
        assert dma0ch.info.byte_size == self.DMA0CH_BYTE_SIZE

    def test_variable_16_does_not_exist(self, mocker):
        """Given a valid 16 bit elf file, check if an invalid variable outputs the expected behavior."""
        fake_serial(mocker, 16)
        x2c_scope = X2CScope(port="COM14", elf_file=self.elf_file_16)
        variable = x2c_scope.get_variable("wrong_variable_name")
        assert variable is None

    def test_variable_32_does_not_exist(self, mocker):
        """Given a valid 32 bit elf file, check if an invalid variable outputs the expected behavior."""
        fake_serial(mocker, 32, device_profile=DEVICE_PROFILE_ARM)
        x2c_scope = X2CScope(port="COM14", elf_file=self.elf_file_32)
        variable = x2c_scope.get_variable("wrong_variable_name")
        assert variable is None

    def test_array_variable_16(self, mocker, array_size_test=4):
        """Given a valid 16 bit elf file, check if an array variable is read correctly."""
        fake_serial(mocker, 16)
        x2c_scope = X2CScope(port="COM14", elf_file=self.elf_file_16)
        variable = x2c_scope.get_variable("motor.estimator.zsmt.iqHistory")
        assert variable is not None, "variable name not found"
        assert variable.is_array() is True, "variable should be an array"
        assert len(variable) == array_size_test, "array has wrong length"  # noqa: PLR2004

    def test_array_variable_32(self, mocker, array_size_test=255):
        """Given a valid 32 bit elf file, check if an array variable is read correctly."""
        fake_serial(mocker, 32, device_profile=DEVICE_PROFILE_ARM)
        x2c_scope = X2CScope(port="COM14", elf_file=self.elf_file_32)
        variable = x2c_scope.get_variable("bufferLNet")
        assert variable is not None, "variable name not found"
        assert variable.is_array() == True, "variable should be an array"
        assert len(variable) == array_size_test, "array has wrong length"

    def test_union_variable_16(self, mocker):
        """Given a valid 32 bit elf file, check if an array variable is read correctly."""
        fake_serial(mocker, 16)
        x2c_scope = X2CScope(port="COM14", elf_file=self.elf_file_16)
        variable_lo = x2c_scope.get_variable("motor.vqFiltered.state.x16.lo")
        variable_hi = x2c_scope.get_variable("motor.vqFiltered.state.x16.hi")
        variable_union = x2c_scope.get_variable("motor.vqFiltered.state.x32")
        assert variable_lo is not None, "variable name not found"
        assert variable_hi is not None, "variable name not found"
        assert variable_union is not None, "variable name not found"
        assert variable_lo.info.address == variable_union.info.address, "variable union should have the same address as segment"
        assert variable_hi.info.address == variable_union.info.address + 2, "variable high should have address + 2"

    def test_variable_dspic33ak(self, mocker, array_size_test=4900, address=22122):
        """Given a valid dspic33ak elf file, check if an array variable is read correctly."""
        fake_serial(mocker, 32, device_profile=DEVICE_PROFILE_DSPIC33A)
        x2c_scope = X2CScope(port="COM14")
        x2c_scope.import_variables(self.elf_file_dspic33ak)
        variable = x2c_scope.get_variable("measureInputs.current.Ia")
        assert variable is not None, "variable name not found"
        assert variable.is_array() == False, "variable should be an array"
        assert variable.info.address == address, "variable has wrong address, check offset calculation"
        # test array
        variable_array = x2c_scope.get_variable("X2C_BUFFER")
        assert variable_array is not None, "variable name not found"
        assert variable_array.is_array() == True, "variable should be an array"
        assert len(variable_array) == array_size_test, "array has wrong length"

    def test_nested_array_variable_32(self, mocker, array_size_test=3):
        """Given a valid 32 bit elf file, check if an array variable is read correctly."""
        fake_serial(mocker, 32, device_profile=DEVICE_PROFILE_ARM)
        x2c_scope = X2CScope(port="COM14", elf_file=self.elf_file_32)
        variable = x2c_scope.get_variable("mcFocI_ModuleData_gds.dOutput.duty")
        assert variable is not None, "variable name not found"
        assert variable.is_array() == True, "variable should be an array"
        assert len(variable) == array_size_test, "array has wrong length"

    def test_variable_enum_32(self, mocker, size6=6, size3=3):
        """Given a valid dspic33ck elf file, check if an enum variable is read correctly."""
        fake_serial(mocker, 32, device_profile=DEVICE_PROFILE_ARM)
        x2c_scope = X2CScope(port="COM14", elf_file=self.elf_file_32)
        # test simple variable enum
        variable = x2c_scope.get_variable("nextGlobalState")
        assert variable is not None, "variable name not found"
        assert variable.is_array() == False, "variable should not be an array"
        assert len(variable.info.valid_values) == size6, "enum size should be 6"
        # test nested enum inside a structure
        variable = x2c_scope.get_variable("mcFoc_State_mds.FocState")
        assert variable is not None, "variable name not found"
        assert variable.is_array() == False, "variable should not be an array"
        assert len(variable.info.valid_values) == size3, "enum size should be 3"

    def test_variable_enum_16(self, mocker, size6=6):
        """Given a valid dspic33ck elf file, check if an enum variable is read correctly."""
        fake_serial(mocker, 16)
        x2c_scope = X2CScope(port="COM14", elf_file=self.elf_file_16)
        # test nested enum inside a structure
        variable = x2c_scope.get_variable("motor.apiData.motorStatus")
        assert variable is not None, "variable name not found"
        assert variable.is_array() == False, "variable should not be an array"
        assert len(variable.info.valid_values) == size6, "enum size should be 3"

    def test_variable_export_import(self, mocker, tmp_path, monkeypatch):
        """Given a valid 32 bit elf file, check if export and import functions for variables are working."""
        monkeypatch.chdir(tmp_path)
        fake_serial(mocker, 32, device_profile=DEVICE_PROFILE_ARM)
        x2c_scope = X2CScope(port="COM14")
        # try to import elf file instead of loading directly from the constructor
        x2c_scope.import_variables(self.elf_file_32)
        variable = x2c_scope.get_variable("mcFocI_ModuleData_gds.dOutput.elecSpeed")
        # store all variables with custom name and default yaml file format
        x2c_scope.export_variables(filename="my_variables")
        assert os.path.exists("my_variables.yml") == True, "custom export yaml file name not found"
        # store all variables with default name and default file format
        x2c_scope.export_variables()
        assert os.path.exists("qspin_foc_same54.yml") == True, "default export yaml file name not found"
        # store a pickle file with only one variable
        x2c_scope.export_variables("my_single_variable", ext=FileType.PICKLE, items=[variable])
        assert os.path.exists("my_single_variable.pkl") == True, "default export pickle file name not found"
        x2c_scope.disconnect()

        # load generated yaml file and try
        x2c_reloaded = X2CScope(port="COM14")
        x2c_reloaded.import_variables(filename="my_variables.yml")
        variable_reloaded = x2c_scope.get_variable("mcFocI_ModuleData_gds.dOutput.elecSpeed")
        assert variable.info.name == variable_reloaded.info.name, "variables don't have the same name"
        assert variable.info.address == variable_reloaded.info.address, "variables don't have the same address"
        assert variable.info.array_size == variable_reloaded.info.array_size, "variables don't have the same array size"
        x2c_reloaded.disconnect()

        # load generated pickle file with single variable
        x2c_reloaded = X2CScope(port="COM14")
        x2c_reloaded.import_variables(filename="my_single_variable.pkl")
        variable_reloaded = x2c_scope.get_variable("mcFocI_ModuleData_gds.dOutput.elecSpeed")
        assert len(x2c_reloaded.variable_factory.parser.variable_map) == 1, "import loaded more than 1 variable"
        assert variable.info.name == variable_reloaded.info.name, "variables don't have the same name"
        assert variable.info.address == variable_reloaded.info.address, "variables don't have the same address"
        assert variable.info.array_size == variable_reloaded.info.array_size, "variables don't have the same array size"
        x2c_reloaded.disconnect()

    def test_sfr_export_import(self, mocker, tmp_path, monkeypatch):
        """Check exported SFR entries can be re-imported and resolved as registers."""
        monkeypatch.chdir(tmp_path)
        fake_serial(mocker, 32, device_profile=DEVICE_PROFILE_DSPIC33A)
        x2c_scope = X2CScope(port="COM14")
        x2c_scope.import_variables(self.elf_file_dspic33ak)

        sfr_list = x2c_scope.list_sfr()
        assert sfr_list, "expected at least one SFR in the imported ELF"

        sfr_name = sfr_list[0]
        x2c_scope.export_variables("my_sfr_variable", items=[(sfr_name, True)])
        assert os.path.exists("my_sfr_variable.yml") == True, "SFR export yaml file name not found"

        x2c_reloaded = X2CScope(port="COM14")
        x2c_reloaded.import_variables(filename="my_sfr_variable.yml")
        sfr_reloaded = x2c_reloaded.get_variable(sfr_name, sfr=True)

        assert sfr_reloaded is not None, "reloaded SFR should be available"
        assert sfr_reloaded.info.name == sfr_name, "reloaded SFR name mismatch"
        assert len(x2c_reloaded.list_sfr()) == 1, "import loaded more than one SFR"


def test_dwarf_expression_parser_is_reused(mocker):
    """The DWARF expression parser is created once per DWARF format, not once per expression."""
    max_parsers = 2
    spy = mocker.spy(generic_parser, "DWARFExprParser")
    parser = GenericParser(os.path.join(os.path.dirname(data.__file__), "MCAF_ZSMT_dsPIC33CK.elf"))
    assert parser.get_var_info("motor.dalphabetaOut[1].beta") is not None
    assert 0 < spy.call_count <= max_parsers


class TestArrayOfStructs:
    """Array element naming and addressing for arrays of structs (issue #150)."""

    ALPHABETA_BASE = 19356      # motor.dalphabetaOut in MCAF_ZSMT_dsPIC33CK.elf
    ALPHABETA_STRIDE = 4        # struct {int16 alpha; int16 beta;}
    ALPHABETA_LENGTH = 3
    INPORT_BASE = 47546         # inportParamIdTable in mc_foc_sl_fip_dspic33ck_mclv48v300w.elf
    INPORT_STRIDE = 6           # struct {uint16 id; uint8 size;} padded to 6 bytes on dsPIC
    BLOCK_TABLE_BASE = 47462    # blockFunctionTable, struct with pointer members
    BLOCK_TABLE_STRIDE = 12

    @classmethod
    def setup_class(cls):
        """Parse the ELF files once for all tests of this class."""
        data_dir = os.path.dirname(data.__file__)
        cls.mcaf = GenericParser(os.path.join(data_dir, "MCAF_ZSMT_dsPIC33CK.elf"))
        cls.fip = GenericParser(os.path.join(data_dir, "mc_foc_sl_fip_dspic33ck_mclv48v300w.elf"))

    def test_index_follows_array_name(self):
        """The index is placed after the array, not after the struct member."""
        names = self.mcaf.get_var_list()
        assert "motor.dalphabetaOut[0].alpha" in names
        assert "motor.dalphabetaOut[2].beta" in names
        assert not any(name.startswith("motor.dalphabetaOut.alpha") for name in names)

    def test_array_of_structs_addresses(self):
        """Each element is one struct size further than the previous one."""
        for i in range(self.ALPHABETA_LENGTH):
            alpha = self.mcaf.get_var_info(f"motor.dalphabetaOut[{i}].alpha")
            beta = self.mcaf.get_var_info(f"motor.dalphabetaOut[{i}].beta")
            assert alpha.address == self.ALPHABETA_BASE + i * self.ALPHABETA_STRIDE
            assert beta.address == alpha.address + alpha.byte_size

    def test_element_stride_includes_padding(self):
        """The element stride is the struct size from DWARF, including padding and pointers."""
        assert self.fip.get_var_info("inportParamIdTable[1].id").address == self.INPORT_BASE + self.INPORT_STRIDE
        block_id = self.fip.get_var_info("blockFunctionTable[1].iBlockID")
        assert block_id.address == self.BLOCK_TABLE_BASE + self.BLOCK_TABLE_STRIDE
