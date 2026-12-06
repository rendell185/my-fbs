# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=['C:\\wb'],
    binaries=[],
    datas=[
        ('assets', 'assets'),
        ('sounds', 'sounds'),
        ('receipt_template.xlsx', '.'),
        ('pyarmor_runtime_000000', 'pyarmor_runtime_000000'),
    ],
    hiddenimports=[
        'flet',
        'flet_core',
        'openpyxl',
        'requests',
        'urllib3',
        'playwright',
        'pdfplumber',
        'PyPDF2',
        'xlrd',
        'customtkinter',
        'flet_theme',
        'flet_core_old',   # если есть
        'write_off_data',
        'write_off_utils',
        'write_off_api',
        'write_off_mappings',
        'write_off_user_mapping',
        'write_off_fbo',
        'write_off_receipt',
        'write_off_receipt_api',
        'write_off_receipt_export',
        'write_off_receipt_history',
        'write_off_receipt_picker',
        'write_off_revision',
        'write_off_revision_api',
        'flet_core',
        'flet_write_off',
        'flet_receipt',
        'flet_revision',
        'flet_mapping',
        'flet_mapping_editor',
        'flet_ozon',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='СписаниеFBS',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,          # True — если хочешь видеть консоль
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets\\icon.ico',   # если есть иконка
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='СписаниеFBS',
)