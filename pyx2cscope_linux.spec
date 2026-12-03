# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['pyx2cscope/__main__.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('pyx2cscope/gui/web/static', 'pyx2cscope/gui/web/static'),
        ('pyx2cscope/gui/web/templates', 'pyx2cscope/gui/web/templates'),
        ('pyx2cscope/gui/img', 'pyx2cscope/gui/img'),
        ('pyx2cscope/gui/resources', 'pyx2cscope/gui/resources'),
        # new app (issue #165): built frontend
        ('pyx2cscope/app/static', 'pyx2cscope/app/static'),
    ],
    hiddenimports=[
        'engineio.async_drivers.threading',
        'engineio.async_server',
        'engineio.async_socket',
        'can',
        'can.interfaces',
        'can.interfaces.socketcan',
        'can.interfaces.pcan',
        'can.interfaces.kvaser',
        'can.interfaces.vector',
        'can.interfaces.virtual',
        'serial',
        # new app (issue #165): FastAPI/uvicorn backend, pywebview window (loaded lazily)
        'pyx2cscope.app.server',
        'pyx2cscope.app.launcher',
        'uvicorn.logging',
        'uvicorn.loops.auto',
        'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets.auto',
        'uvicorn.lifespan.on',
        'webview',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='pyX2Cscope_linux',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['pyx2cscope/gui/img/pyx2cscope.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='pyX2Cscope_linux',
)
