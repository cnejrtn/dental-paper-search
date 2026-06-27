@echo off
chcp 65001 >nul

REM ================================================
REM Dental Search — 互動式版本
REM 雙擊後輸入關鍵字與數量
REM ================================================

cd /d "%~dp0"

echo.
echo ============================================================
echo   牙科文獻檢索  —  互動式搜尋
echo   按下 Ctrl+C 可隨時取消
echo ============================================================
echo.

REM ── 問關鍵字 ──
set /p KEYWORD="請輸入 PubMed 搜尋關鍵字 (Enter=預設: dental implants): "
if "%KEYWORD%"=="" set KEYWORD=dental implants

echo.

REM ── 問數量 ──
set /p COUNT="請輸入文獻數量 (Enter=預設: 5): "
if "%COUNT%"=="" set COUNT=5

echo.

REM ── 問排序 ──
set /p SORT="排序方式 - date(最新) / relevance(最相關) (Enter=預設: date): "
if "%SORT%"=="" set SORT=date

echo.
echo ============================================================
echo   即將搜尋:
echo     關鍵字: %KEYWORD%
echo     數量:   %COUNT%
echo     排序:   %SORT%
echo ============================================================
echo.
pause

echo.
python search_agent.py --keyword "%KEYWORD%" --count %COUNT% --sort %SORT%

echo.
if %ERRORLEVEL% equ 0 (
    echo 搜尋完成！報告已儲存至 reports/ 資料夾。
    echo.
    REM 自動開啟 PDF（如果有的話）
    for %%f in ("reports\*%KEYWORD%*.pdf") do start "" "%%f" 2>nul
) else (
    echo [錯誤] 搜尋失敗。
)

echo.
echo 按任意鍵結束...
pause >nul
