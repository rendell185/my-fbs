@echo off
setlocal EnableExtensions EnableDelayedExpansion

rem ============================================================
rem WRITE OFF — ЕДИНЫЙ BUILD INSTALLER
rem
rem Один BAT выполняет весь pipeline:
rem
rem   1. Проверка Python 3.14 x64
rem   2. Создание отдельного venv
rem   3. Установка PyArmor + PyInstaller
rem   4. Установка зависимостей приложения
rem   5. PyArmor -> .obfuscated
rem   6. Генерация PyInstaller .spec
rem   7. PyInstaller --onefile
rem   8. Генерация installer.iss
rem   9. Inno Setup -> WriteOff_Setup.exe
rem
rem На входе рядом с BAT должен находиться:
rem
rem   write_off.py
rem   icon.ico
rem
rem При наличии:
rem   requirements.txt
rem   resources\
rem   assets\
rem   static\
rem   stocks\
rem
rem Реальные секреты credentials/session НЕ включаются.
rem
rem ============================================================

cd /d "%~dp0"

rem UTF-8 console for readable diagnostics
chcp 65001 >nul 2>&1

set "ROOT=%CD%"
set "VENV=%ROOT%\.build_venv"
set "PYTHON=%VENV%\Scripts\python.exe"
set "BASE_PYTHON="

set "OBF=%ROOT%\.obfuscated"
set "BUILD=%ROOT%\build"
set "DIST=%ROOT%\dist"
set "INSTALLER=%ROOT%\installer_output"
set "SPEC=%ROOT%\.generated_write_off.spec"
set "ISS=%ROOT%\.generated_installer.iss"

set "APP_EXE=%DIST%\write_off.exe"
set "SETUP_EXE=%INSTALLER%\WriteOff_Setup.exe"

set "APP_NAME=Write Off"
set "APP_VERSION=1.0.0"
set "APP_PUBLISHER=Write Off"
set "APP_EXE_NAME=write_off.exe"

echo.
echo ============================================================
echo                 WRITE OFF BUILD
echo ============================================================
echo.

rem ============================================================
rem 1. Проверка исходных файлов
rem ============================================================

echo [1/10] Проверка проекта...

if not exist "%ROOT%\write_off.py" (
    echo.
    echo [ERROR] Не найден write_off.py
    echo.
    pause
    exit /b 1
)

if not exist "%ROOT%\icon.ico" (
    echo.
    echo [ERROR] Не найден icon.ico
    echo.
    pause
    exit /b 1
)

echo OK
echo.

rem ============================================================
rem 2. Проверка Python 3.14 x64
rem ============================================================

echo [2/10] Проверка Python 3.14 x64...

rem Сначала пытаемся получить точный путь к Python 3.14 через py.exe.
where py >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%A in ('py -3.14 -c "import sys; print(sys.executable)" 2^>nul') do set "BASE_PYTHON=%%A"
)

rem Если py.exe отсутствует или не знает Python 3.14 — используем обычный python.exe.
if not defined BASE_PYTHON (
    where python >nul 2>&1
    if not errorlevel 1 (
        for /f "delims=" %%A in ('python -c "import sys; print(sys.executable if sys.version_info[:2] == (3,14) else '')" 2^>nul') do set "BASE_PYTHON=%%A"
    )
)

if not defined BASE_PYTHON (
    echo.
    echo [ERROR] Python 3.14 не найден.
    echo Проверь: py -3.14 --version
    echo или:     python --version
    echo.
    pause
    exit /b 1
)

"%BASE_PYTHON%" --version
if errorlevel 1 (
    echo.
    echo [ERROR] Не удалось запустить найденный Python:
    echo !BASE_PYTHON!
    echo.
    pause
    exit /b 1
)

for /f "delims=" %%A in ('"%BASE_PYTHON%" -c "import struct; print(struct.calcsize('P') * 8)"') do set "PY_BITS=%%A"

if not "!PY_BITS!"=="64" (
    echo.
    echo [ERROR] Нужен 64-bit Python.
    echo Текущая архитектура: !PY_BITS!-bit
    echo.
    pause
    exit /b 1
)

echo Base Python: !BASE_PYTHON!
echo Python 3.14 x64: OK
echo.

rem ============================================================
rem 3. Создание build venv
rem ============================================================

echo [3/10] Подготовка build environment...

rem Если остался битый venv от предыдущего запуска — удаляем его.
if exist "%VENV%" if not exist "%PYTHON%" (
    echo Найден неполный .build_venv — удаляем...
    rmdir /s /q "%VENV%"
)

if not exist "%PYTHON%" (
    echo Создание venv из:
    echo !BASE_PYTHON!
    "%BASE_PYTHON%" -m venv --clear "%VENV%"
    if errorlevel 1 (
        echo.
        echo ============================================================
        echo [ERROR] Python не смог создать venv.
        echo ============================================================
        echo.
        echo Попробуй вручную выполнить:
        echo "!BASE_PYTHON!" -m venv "%VENV%"
        echo.
        echo Если команда тоже падает — пришли ее полный вывод.
        echo.
        pause
        exit /b 1
    )
)

if not exist "%PYTHON%" (
    echo.
    echo [ERROR] После создания venv файл не найден:
    echo %PYTHON%
    echo.
    pause
    exit /b 1
)

"%PYTHON%" --version
if errorlevel 1 (
    echo.
    echo [ERROR] Созданный venv поврежден или Python недоступен.
    echo.
    pause
    exit /b 1
)

"%PYTHON%" -m pip install --upgrade pip
if errorlevel 1 (
    echo.
    echo [ERROR] Не удалось обновить pip.
    pause
    exit /b 1
)

echo.

rem ============================================================
rem 4. Установка инструментов
rem ============================================================

echo [4/10] Установка PyArmor 9.2.7 и PyInstaller 6.22.3...

"%PYTHON%" -m pip install ^
    "PyArmor==9.2.7" ^
    "PyInstaller==6.22.3"

if errorlevel 1 (
    echo.
    echo [ERROR] Не удалось установить инструменты сборки.
    pause
    exit /b 1
)

echo.
echo Версии:
"%PYTHON%" --version
"%PYTHON%" -m pyarmor --version
"%PYTHON%" -m PyInstaller --version
echo.

rem ============================================================
rem 5. Установка зависимостей приложения
rem ============================================================

echo [5/10] Установка зависимостей приложения...

if exist "%ROOT%\requirements.txt" (
    "%PYTHON%" -m pip install -r "%ROOT%\requirements.txt"
    if errorlevel 1 (
        echo.
        echo [ERROR] Ошибка установки requirements.txt
        pause
        exit /b 1
    )
) else (
    echo requirements.txt не найден.
    echo Устанавливаем зависимости, обнаруженные в проекте:
    echo   customtkinter
    echo   openpyxl
    echo   requests
    echo   urllib3
    echo   playwright

    "%PYTHON%" -m pip install ^
        "customtkinter" ^
        "openpyxl" ^
        "requests" ^
        "urllib3" ^
        "playwright"

    if errorlevel 1 (
        echo.
        echo [ERROR] Не удалось установить зависимости приложения.
        pause
        exit /b 1
    )
)

echo.

rem ============================================================
rem 6. PyArmor
rem ============================================================

echo [6/10] Обфускация через PyArmor...

if exist "%OBF%" rmdir /s /q "%OBF%"
mkdir "%OBF%"

"%PYTHON%" -m pyarmor gen ^
    --recursive ^
    --output "%OBF%" ^
    "%ROOT%\write_off.py"

if errorlevel 1 (
    echo.
    echo [ERROR] PyArmor завершился с ошибкой.
    pause
    exit /b 1
)

if not exist "%OBF%\write_off.py" (
    echo.
    echo [ERROR] PyArmor не создал .obfuscated\write_off.py
    pause
    exit /b 1
)

echo PyArmor: OK
echo.

rem ============================================================
rem Копируем необходимые локальные ресурсы в .obfuscated.
rem Секретные файлы намеренно НЕ копируются.
rem ============================================================

for %%D in (resources assets static stocks) do (
    if exist "%ROOT%\%%D" (
        echo Копирование %%D...
        xcopy "%ROOT%\%%D" "%OBF%\%%D\" /E /I /Y /Q >nul
    )
)

rem ============================================================
rem 7. Генерируем PyInstaller spec
rem ============================================================

echo [7/10] Генерация PyInstaller spec...

if exist "%SPEC%" del /q "%SPEC%"

> "%SPEC%" (
    echo # -*- mode: python ; coding: utf-8 -*-
    echo.
    echo from pathlib import Path
    echo from PyInstaller.utils.hooks import collect_all
    echo.
    echo ROOT = Path(SPEC).resolve().parent / ".obfuscated"
    echo PROJECT = Path(SPEC).resolve().parent
    echo.
    echo datas = []
    echo binaries = []
    echo hiddenimports = []
    echo.
    echo # customtkinter
    echo try:
    echo     tmp = collect_all("customtkinter")
    echo     datas += tmp[0]
    echo     binaries += tmp[1]
    echo     hiddenimports += tmp[2]
    echo except Exception:
    echo     pass
    echo.
    echo # playwright
    echo try:
    echo     tmp = collect_all("playwright")
    echo     datas += tmp[0]
    echo     binaries += tmp[1]
    echo     hiddenimports += tmp[2]
    echo except Exception:
    echo     pass
    echo.
    echo # openpyxl
    echo try:
    echo     tmp = collect_all("openpyxl")
    echo     datas += tmp[0]
    echo     binaries += tmp[1]
    echo     hiddenimports += tmp[2]
    echo except Exception:
    echo     pass
    echo.
    echo # requests
    echo try:
    echo     tmp = collect_all("requests")
    echo     datas += tmp[0]
    echo     binaries += tmp[1]
    echo     hiddenimports += tmp[2]
    echo except Exception:
    echo     pass
    echo.
    echo # urllib3
    echo try:
    echo     tmp = collect_all("urllib3")
    echo     datas += tmp[0]
    echo     binaries += tmp[1]
    echo     hiddenimports += tmp[2]
    echo except Exception:
    echo     pass
    echo.
    echo # PyArmor runtime
    echo for runtime_dir in ROOT.glob("pyarmor_runtime_*"):
    echo     if runtime_dir.is_dir():
    echo         datas.append((str(runtime_dir), runtime_dir.name))
    echo.
    echo # Local resources
    echo for dirname in ("resources", "assets", "static", "stocks"):
    echo     directory = ROOT / dirname
    echo     if directory.exists():
    echo         datas.append((str(directory), dirname))
    echo.
    echo hiddenimports += [
    echo     "asyncio",
    echo     "asyncio.subprocess",
    echo     "concurrent.futures",
    echo     "sqlite3",
    echo     "ssl",
    echo     "hashlib",
    echo     "json",
    echo     "subprocess",
    echo     "threading",
    echo     "multiprocessing",
    echo     "playwright.sync_api",
    echo ]
    echo hiddenimports = sorted(set(hiddenimports))
    echo.
    echo a = Analysis(
    echo     [str(ROOT / "write_off.py")],
    echo     pathex=[str(ROOT), str(PROJECT)],
    echo     binaries=binaries,
    echo     datas=datas,
    echo     hiddenimports=hiddenimports,
    echo     hookspath=[],
    echo     hooksconfig={},
    echo     runtime_hooks=[],
    echo     excludes=[
    echo         "pytest",
    echo         "unittest",
    echo         "tkinter.test",
    echo     ],
    echo     noarchive=False,
    echo     optimize=0,
    echo )
    echo.
    echo pyz = PYZ(a.pure)
    echo.
    echo exe = EXE(
    echo     pyz,
    echo     a.scripts,
    echo     a.binaries,
    echo     a.datas,
    echo     [],
    echo     name="write_off",
    echo     debug=False,
    echo     bootloader_ignore_signals=False,
    echo     strip=False,
    echo     upx=False,
    echo     console=False,
    echo     disable_windowed_traceback=False,
    echo     argv_emulation=False,
    echo     target_arch="x64",
    echo     codesign_identity=None,
    echo     entitlements_file=None,
    echo     icon=str(PROJECT / "icon.ico"),
    echo )
)

if errorlevel 1 (
    echo.
    echo [ERROR] Не удалось создать spec.
    pause
    exit /b 1
)

echo Spec: OK
echo.

rem ============================================================
rem 8. PyInstaller onefile
rem ============================================================

echo [8/10] Сборка write_off.exe...

if exist "%BUILD%" rmdir /s /q "%BUILD%"
if exist "%DIST%" rmdir /s /q "%DIST%"

mkdir "%BUILD%"
mkdir "%DIST%"

"%PYTHON%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --distpath "%DIST%" ^
    --workpath "%BUILD%" ^
    "%SPEC%"

if errorlevel 1 (
    echo.
    echo ============================================================
    echo [ERROR] PyInstaller завершился с ошибкой.
    echo ============================================================
    echo.
    pause
    exit /b 1
)

if not exist "%APP_EXE%" (
    echo.
    echo [ERROR] write_off.exe не создан.
    pause
    exit /b 1
)

for %%A in ("%APP_EXE%") do set "APP_SIZE=%%~zA"

echo.
echo write_off.exe создан.
echo Размер: !APP_SIZE! bytes
echo.

rem ============================================================
rem 9. Генерируем Inno Setup script
rem ============================================================

echo [9/10] Генерация Inno Setup...

if exist "%ISS%" del /q "%ISS%"
if exist "%INSTALLER%" rmdir /s /q "%INSTALLER%"
mkdir "%INSTALLER%"

> "%ISS%" (
    echo #define AppName "Write Off"
    echo #define AppVersion "1.0.0"
    echo #define AppPublisher "Write Off"
    echo #define AppExeName "write_off.exe"
    echo #define AppId "WriteOffApplication"
    echo.
    echo [Setup]
    echo AppId={{#AppId}}
    echo AppName={#AppName}
    echo AppVersion={#AppVersion}
    echo AppVerName={#AppName} {#AppVersion}
    echo AppPublisher={#AppPublisher}
    echo AppPublisherURL=https://nowtrack.me/
    echo DefaultDirName={localappdata}\WriteOff
    echo DefaultGroupName={#AppName}
    echo PrivilegesRequired=lowest
    echo PrivilegesRequiredOverridesAllowed=commandline
    echo OutputDir=installer_output
    echo OutputBaseFilename=WriteOff_Setup
    echo ArchitecturesAllowed=x64compatible
    echo ArchitecturesInstallIn64BitMode=x64compatible
    echo Compression=lzma2/max
    echo SolidCompression=yes
    echo WizardStyle=modern
    echo DisableProgramGroupPage=yes
    echo SetupIconFile=icon.ico
    echo MinVersion=10.0
    echo UninstallDisplayName={#AppName}
    echo Uninstallable=yes
    echo.
    echo [Languages]
    echo Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
    echo.
    echo [Tasks]
    echo Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительные ярлыки:"; Flags: unchecked
    echo.
    echo [Files]
    echo Source: "dist\write_off.exe"; DestDir: "{app}"; DestName: "{#AppExeName}"; Flags: ignoreversion
    echo Source: "icon.ico"; DestDir: "{app}"; DestName: "icon.ico"; Flags: ignoreversion
    echo.
    echo [Dirs]
    echo Name: "{app}\incoming"
    echo Name: "{app}\incoming\processed"
    echo.
    echo [Icons]
    echo Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"; Comment: "{#AppName}"
    echo Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"; Comment: "{#AppName}"; Tasks: desktopicon
    echo.
    echo [Run]
    echo Filename: "{app}\{#AppExeName}"; Description: "Запустить {#AppName}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
    echo.
    echo [UninstallDelete]
    echo Type: files; Name: "{app}\icon.ico"
)

if errorlevel 1 (
    echo.
    echo [ERROR] Не удалось создать installer.iss
    pause
    exit /b 1
)

echo Inno Setup script: OK
echo.

rem ============================================================
rem 10. Ищем ISCC.exe
rem ============================================================

echo [10/10] Поиск Inno Setup Compiler...

set "ISCC="

if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" (
    set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
)

if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" (
    set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
)

if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" (
    set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
)

if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" (
    set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
)

if not defined ISCC (
    for /f "delims=" %%A in ('where ISCC.exe 2^>nul') do (
        if not defined ISCC set "ISCC=%%A"
    )
)

if not defined ISCC (
    echo.
    echo ============================================================
    echo [ERROR] Inno Setup Compiler не найден.
    echo ============================================================
    echo.
    echo Установи Inno Setup:
    echo https://jrsoftware.org/isdl.php
    echo.
    echo После установки повторно запусти этот BAT.
    echo.
    pause
    exit /b 1
)

echo ISCC:
echo !ISCC!
echo.

rem ============================================================
rem Компилируем installer
rem ============================================================

"%ISCC%" ^
    /Qp ^
    "/O%INSTALLER%" ^
    "%ISS%"

if errorlevel 1 (
    echo.
    echo ============================================================
    echo [ERROR] Inno Setup завершился с ошибкой.
    echo ============================================================
    echo.
    pause
    exit /b 1
)

if not exist "%SETUP_EXE%" (
    echo.
    echo [ERROR] WriteOff_Setup.exe не найден.
    pause
    exit /b 1
)

for %%A in ("%SETUP_EXE%") do set "SETUP_SIZE=%%~zA"

echo.
echo ============================================================
echo                 СБОРКА ЗАВЕРШЕНА
echo ============================================================
echo.
echo Готовый установщик:
echo.
echo %SETUP_EXE%
echo.
echo Размер installer: !SETUP_SIZE! bytes
echo.
echo Приложение устанавливается в:
echo %%LOCALAPPDATA%%\WriteOff
echo.
echo Создаются:
echo   - Write Off.exe
echo   - ярлык меню Пуск
echo   - опциональный ярлык рабочего стола
echo   - деинсталлятор
echo   - incoming\
echo   - incoming\processed\
echo.
echo Секретные файлы НЕ упаковываются:
echo   credentials.txt
echo   wb_credentials.txt
echo   session.txt
echo   wb_cookie.txt
echo.
echo ============================================================
echo.

pause
endlocal
exit /b 0
