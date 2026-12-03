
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

## Creating executables
```bash
pyinstaller --noconfirm .\pyx2cscope_win.spec 
```

## Creating artifacts to upload to Github release page
This script will execute the pyinstaller command listed above,
include the script file to start the app in browser mode, zip
the contents of the dist folder and add the whell file
available on pypi in the dist folder.

```bash
python scripts/build.py
```
