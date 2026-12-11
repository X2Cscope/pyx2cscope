
# Development

There is a mailing group to receive your inputs and questions: MotorControl@microchip.com

## Contribution
Contribute to source code, documentation, examples and report issues: https://github.com/X2Cscope/pyx2cscope

If you want to contribute to the project, please follow these steps:

1. Fork the pyX2Cscope repository.
2. Create a new branch for your changes.
3. Make the necessary changes and commit them. 
4. Push your changes to your forked repository. 
5. Open a pull request on the main pyX2Cscope repository, describing your changes.

We appreciate your contribution!

## Set-up the dev system

Create virtual envrionment with make venv

```bash
git clone https://github.com/X2Cscope/pyx2cscope.git
cd pyx2cscope
python -m venv .venv

#Windows
.venv\Scripts\activate

#linux
source .venv\bin\activate
```

## Installing dev requirements

```bash
pip install -e ".[dev,docs,build]"
```

The `dev` and `build` extras include `app` (the pyX2Cscope app), which the tests and the
executable need. The core library (`x2cscope`, `parser`, `variable`, `utils`) must not import any of
the optional packages; `tests/test_optional_dependencies.py` checks this.

## Publishing a release

Package releases are handled by GitHub Actions as part of the maintainer release workflow.

## Running tests

### ruff syntax check
```bash
ruff check .
```

### pytest
```bash
pytest
```

## Building docs
```bash
sphinx-build -M html doc build --keep-going  
```

## Building the Windows executable

There is one executable, for Windows; Linux and the Raspberry Pi install with pip (see {doc}`install`).
`scripts/build.py` builds it the same way locally and in the release workflow (`buildexe.yml`, which
attaches the zip to the GitHub release; the wheel is published on PyPI by `release.yml`):

```bash
python scripts/build.py                  # dist/pyX2Cscope/ and dist/pyX2Cscope_win_amd64_v<version>.zip
python scripts/build.py --tag v0.7.5     # the release tag; must match the version in pyproject.toml
```

It runs PyInstaller with `pyx2cscope_win.spec`, then a smoke test: `pyX2Cscope.exe --version`, and
`pyX2Cscope.exe -w --demo` must answer `/api/status` connected to the simulated target. `--no-test`
skips it. The zip name is the one the update check of the app looks for.

The spec takes mchplnet from the submodule folder (an editable install of it is hidden by the folder
`mchplnet/` in the project root during the analysis), so the executable contains the mchplnet commit the
submodule points to.
