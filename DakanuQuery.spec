# -*- mode: python ; coding: utf-8 -*-
"""打包配置：只收录程序真正用到的 Qt 组件和 OCR 依赖，避免整包几百 MB。

collect_all 会把包里所有文件（测试、文档、用不到的 Qt 模块、附属后端）一起带走，
所以这里在 Analysis 之后按路径过滤，剔除运行时不会加载的部分。
"""
from runpy import run_path
from pathlib import Path

from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct,
    VSVersionInfo,
)

app_info = run_path(str(Path(SPECPATH) / "appinfo.py"))
version = app_info["VERSION"].removeprefix("v")
major, minor = map(int, version.split("."))
version_code = app_info["VERSION_CODE"]
file_version = (major, minor, 0, version_code)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=file_version, prodvers=file_version,
                      mask=0x3F, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable("080404B0", [
            StringStruct("FileDescription", app_info["APP_NAME"]),
            StringStruct("ProductName", app_info["APP_NAME"]),
            StringStruct("FileVersion", ".".join(map(str, file_version))),
            StringStruct("ProductVersion", version),
            StringStruct("OriginalFilename", "DakanuQuery.exe"),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0804, 1200])]),
    ],
)

datas = [('DakanuQuery.ico', '.'), ('check.png', '.'), ('github.png', '.'), ('globe.png', '.'),
         ('gear.png', '.'), ('sun.png', '.'), ('monitor.png', '.'), ('moon.png', '.'),
         ('chevron.png', '.'), ('cursors', 'cursors')]
binaries = []
hiddenimports = ['webview.platforms.win32']
for package in ('rapidocr_onnxruntime', 'numpy', 'onnxruntime', 'cv2',
                'webview', 'pythonnet', 'clr_loader'):
    tmp_ret = collect_all(package)
    datas += tmp_ret[0]
    binaries += tmp_ret[1]
    hiddenimports += tmp_ret[2]

# 用不到的顶层包：程序只跑 Qt Widgets + 内置 OCR + WebView2。
EXCLUDES = ['matplotlib', 'contourpy', 'kiwisolver', 'tkinter',
            'gevent', 'greenlet', 'zope', 'cryptography',
            'PySide6.QtQuick', 'PySide6.QtQml', 'PySide6.QtPdf', 'PySide6.QtSvg',
            'PySide6.QtVirtualKeyboard', 'PySide6.QtNetwork', 'PySide6.QtOpenGL']

# 收集进来但运行时不会加载的文件（按打包后的相对路径判断）。
# setuptools 不能删：PyInstaller 的运行时钩子会导入 pkg_resources。
DROP_DIRS = (
    'matplotlib', 'contourpy', 'kiwisolver', 'gevent', 'greenlet', 'zope',
    'cryptography', '_tcl_data', '_tk_data', 'tcl8',
    'PySide6/translations',
    'PySide6/plugins/platforminputcontexts',
    'PySide6/plugins/tls',
    'PySide6/plugins/networkinformation',
    'onnxruntime/transformers', 'onnxruntime/tools', 'onnxruntime/quantization',
    'onnxruntime/datasets',
    'numpy/tests', 'numpy/_core/tests', 'numpy/lib/tests', 'numpy/ma/tests',
    'numpy/random/tests', 'numpy/testing/tests', 'numpy/f2py/tests',
    'numpy/polynomial/tests',
)
DROP_FILES = (
    'tcl86t.dll', 'tk86t.dll', '_tkinter.pyd',
    'cv2/opencv_videoio_ffmpeg510_64.dll',  # 只做图像处理，不解码视频
    'PIL/_avif.cp312-win_amd64.pyd', 'PIL/_imagingtk.cp312-win_amd64.pyd',
    'PySide6/opengl32sw.dll',  # 软件 OpenGL 兜底，Qt Widgets 不需要
    'PySide6/Qt6Network.dll', 'PySide6/QtNetwork.pyd',
    'PySide6/Qt6OpenGL.dll',
    'PySide6/Qt6Quick.dll', 'PySide6/Qt6Qml.dll', 'PySide6/Qt6QmlMeta.dll',
    'PySide6/Qt6QmlModels.dll', 'PySide6/Qt6QmlWorkerScript.dll',
    'PySide6/Qt6VirtualKeyboard.dll',
    'PySide6/Qt6Pdf.dll', 'PySide6/Qt6Svg.dll',
    'PySide6/plugins/imageformats/qsvg.dll',
    'PySide6/plugins/imageformats/qpdf.dll',
    'PySide6/plugins/imageformats/qtiff.dll',
    'PySide6/plugins/iconengines/qsvgicon.dll',
    'PySide6/plugins/generic/qtuiotouchplugin.dll',
)


def _keep(dest):
    dest = dest.replace('\\', '/')
    if dest.endswith('.pyi'):
        return False
    if dest in DROP_FILES:
        return False
    return not any(dest == name or dest.startswith(name + '/') for name in DROP_DIRS)


def _filter(entries):
    return [entry for entry in entries if _keep(entry[0])]


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=_filter(binaries),
    datas=_filter(datas),
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='DakanuQuery',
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
    icon=['DakanuQuery.ico'],
    version=version_info,
)
coll = COLLECT(
    exe,
    _filter(a.binaries),
    _filter(a.datas),
    strip=False,
    upx=True,
    upx_exclude=[],
    name='DakanuQuery',
)
