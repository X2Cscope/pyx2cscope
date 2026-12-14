# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['pyx2cscope\\__main__.py'],
    # The submodule folder mchplnet\ in the project root is an empty namespace package for the analysis,
    # which hides an editable install of mchplnet: search the real package in the submodule first. On a
    # release the submodule is the released mchplnet of the pin in pyproject.toml.
    pathex=['mchplnet'],
    binaries=[],
    datas=[
      # the app: built frontend, icon, template of new scripts
      ('pyx2cscope\\app\\static', 'pyx2cscope\\app\\static'),
      ('pyx2cscope\\app\\img', 'pyx2cscope\\app\\img'),
      ('pyx2cscope\\app\\resources', 'pyx2cscope\\app\\resources'),
      ],
    hiddenimports=[
      'can',
      'can.interfaces',
      'can.interfaces.pcan',
      'can.interfaces.kvaser',
      'can.interfaces.vector',
      'can.interfaces.virtual',
      'serial',
      # the app: FastAPI/uvicorn backend, pywebview window (loaded lazily)
      'pyx2cscope.app.server',
      'pyx2cscope.app.launcher',
      'uvicorn.logging',
      'uvicorn.loops.auto',
      'uvicorn.protocols.http.auto',
      'uvicorn.protocols.websockets.auto',
      'uvicorn.protocols.websockets.websockets_impl',      # the live connection (WebSocket)
      'websockets',
      'uvicorn.lifespan.on',
      'webview',
      # stdlib modules excluded by PyInstaller but needed by user-installed packages
      'timeit',
      'doctest',
      'pdb',
      'profile',
      'cProfile',
      'pstats',
      'pickle',
      'shelve',
      'dbm',
      'fractions',
      'decimal',
      'statistics',
      'difflib',
      'textwrap',
      'html',
      'html.parser',
      'html.entities',
      'xml',
      'xml.etree',
      'xml.etree.ElementTree',
      'csv',
      'configparser',
      'netrc',
      'calendar',
      ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # pywebview uses Edge WebView2 on Windows: its Qt and GTK back-ends are not needed (Qt adds ~100 MB)
    # matplotlib, pandas and scipy are packages for scripts (pyx2cscope[examples], in every development
    # environment): not shipped, users add them with pyX2Cscope.exe --install, so a local build equals CI
    excludes=['PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'qtpy', 'gi', 'matplotlib', 'mpl_toolkits', 'pandas', 'scipy',
              'PIL', 'tzdata'],              # PIL, tzdata: only pulled in by those packages (and pygments)
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='pyX2Cscope',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    hide_console='hide-early',
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['pyx2cscope\\app\\img\\pyx2cscope.ico'],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='pyX2Cscope',
)
