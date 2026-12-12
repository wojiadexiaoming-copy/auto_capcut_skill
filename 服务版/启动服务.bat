@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   门店视频混剪服务
echo ============================================
echo.
echo 启动后浏览器打开: http://127.0.0.1:8765
echo 局域网用户: http://本机IP:8765  (或用内网穿透映射到公网)
echo 停止服务: 按 Ctrl+C
echo.
python server.py
pause
