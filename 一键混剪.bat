@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   门店视频一键混剪  v2
echo ============================================
echo.
echo 把要混剪的视频放进「素材」文件夹，然后运行本程序。
echo.
echo 请选择字幕样式：
echo   1. 经典白字   2. 综艺黄字   3. 红字醒目   4. 底部色块
echo   5. 顶部标题   6. 居中花字   7. 青色清新   8. 打字机
echo.
set /p STYLENO=输入样式序号（1-8，默认1）:
if "%STYLENO%"=="" set STYLENO=1

set STYLE=
if "%STYLENO%"=="1" set STYLE=经典白字
if "%STYLENO%"=="2" set STYLE=综艺黄字
if "%STYLENO%"=="3" set STYLE=红字醒目
if "%STYLENO%"=="4" set STYLE=底部色块
if "%STYLENO%"=="5" set STYLE=顶部标题
if "%STYLENO%"=="6" set STYLE=居中花字
if "%STYLENO%"=="7" set STYLE=青色清新
if "%STYLENO%"=="8" set STYLE=打字机
if "%STYLE%"=="" set STYLE=经典白字

echo.
set /p SHOP=请输入店名（如 街角咖啡，可直接回车跳过）:
set /p SELL=请输入卖点/优惠，逗号分隔（如 手冲9.9,第二杯半价，可跳过）:
set /p PROMPT=或直接输入完整口播文案（留空则用店名+卖点自动生成）:
echo.
echo 正在生成（字幕样式：%STYLE%，约 1-2 分钟）...
if "%PROMPT%"=="" (
  python 门店混剪.py --src "素材" --shop "%SHOP%" --sell "%SELL%" --style "%STYLE%" --out "输出/门店成片.mp4"
) else (
  python 门店混剪.py --src "素材" --prompt "%PROMPT%" --style "%STYLE%" --out "输出/门店成片.mp4"
)
echo.
if exist "输出\门店成片.mp4" (
  echo 完成！已打开输出文件夹。
  explorer "输出"
) else (
  echo 生成失败，请查看上方错误信息。
)
pause
