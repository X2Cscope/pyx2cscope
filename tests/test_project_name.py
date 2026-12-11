"""Tests for showing the project name of the loaded ELF file beside the version (issue #127).

Tests cover pyx2cscope.utils.get_project_name for MPLAB X, VS Code and plain file paths.
"""

from pyx2cscope.utils import get_project_name


def _touch(path):
    """Create an empty file and its parent folders."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    return path


def test_utils_public_imports():
    """The helpers documented as pyx2cscope.utils are re-exported from their modules."""
    from pyx2cscope import utils
    from pyx2cscope.utils import config, project

    assert utils.get_project_name is project.get_project_name
    for name in ("get_config_file", "get_elf_file_path", "get_com_port", "get_host_address", "get_can_config"):
        assert getattr(utils, name) is getattr(config, name)
    assert sorted(utils.__all__) == sorted(
        ["get_project_name", "get_config_file", "get_elf_file_path", "get_com_port", "get_host_address",
         "get_can_config"]
    )


class TestGetProjectName:
    """Tests for get_project_name."""

    def test_empty_path(self):
        """Test an empty path gives an empty name."""
        assert get_project_name("") == ""
        assert get_project_name(None) == ""

    def test_plain_file_name(self):
        """Test a file name without folders gives its stem."""
        assert get_project_name("motor_control.elf") == "motor_control"
        assert get_project_name("variables.yml") == "variables"

    def test_mplabx_project_folder(self, tmp_path):
        """Test an ELF inside an MPLAB X project gives the project name without .X."""
        elf = _touch(tmp_path / "my_motor.X" / "dist" / "default" / "production" / "my_motor.X.production.elf")

        assert get_project_name(str(elf)) == "my_motor"

    def test_vscode_project_file(self, tmp_path):
        """Test an ELF inside a VS Code MPLAB project gives the name of the .mplab.json file."""
        project = tmp_path / "MyProject"
        _touch(project / ".vscode" / "launch.json")
        _touch(project / ".vscode" / "MyProject.mplab.json")
        elf = _touch(project / "out" / "myproject" / "default.elf")

        assert get_project_name(str(elf)) == "MyProject"

    def test_no_project_found_gives_file_name(self, tmp_path):
        """Test the file name without extension is used when no project folder is found."""
        elf = _touch(tmp_path / "workspace" / "out" / "dspic33_demo" / "default.elf")

        assert get_project_name(str(elf)) == "default"

    def test_reference_elf_file(self, elf_file_path):
        """Test a committed reference ELF file gives its stem."""
        assert get_project_name(elf_file_path) == "mc_foc_sl_fip_dspic33ck_mclv48v300w"
