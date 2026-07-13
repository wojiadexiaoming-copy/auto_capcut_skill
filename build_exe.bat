@echo off
chcp 65001 > nul
echo =======================================================
echo          AI 自动剪辑与智能导演草稿工具打包脚本
echo =======================================================
echo.

echo [1/5] 检测打包依赖环境 (PyInstaller)...
python -c "import PyInstaller" 2>nul
if errorlevel 1 (
    echo 未安装 PyInstaller，正在为您自动下载安装...
    pip install pyinstaller
) else (
    echo PyInstaller 已就绪。
)

echo.
echo [2/5] 清理旧的编译临时缓存...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo.
echo [3/5] 正在打包 main.py (视频/音频合成独立引擎)...
pyinstaller --clean -y -F main.py

echo.
echo [4/5] 正在打包 web_gui.py (Flask 协同操作面板)...
pyinstaller --clean -y -D --add-data "templates;templates" --add-data "config.template.yaml;." web_gui.py

echo.
echo [5/5] 组装成品分发包...
if exist dist\main.exe (
    copy dist\main.exe dist\web_gui\ > nul
    echo [成功] 已成功将编译好的 main.exe 组装至 web_gui 目录。
) else (
    echo [错误] 编译 main.exe 失败，请检查上方编译日志！
)

echo.
echo [6/6] 正在构建向导安装包 (Setup Installer)...
set "ISCC_PATH=ISCC.exe"
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" (
    set "ISCC_PATH=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
)

"%ISCC_PATH%" setup.iss > nul 2>nul
if errorlevel 1 (
    echo [提示] 未在系统中检测到 Inno Setup 编译器。
    echo.
    echo 粉丝需要的【安装向导包】需要借助免费工具 Inno Setup 打包：
    echo 1. 请前往官网下载 Inno Setup 6: https://jrsoftware.org/isdl.php
    echo 2. 安装后，右键点击项目根目录下的 setup.iss，选择 "Compile"
    echo 3. 编译完成后，会在根目录下自动生成单文件的安装向导程序：
    echo    AIAutoEditor_Setup_v2.1.4.exe
) else (
    echo [成功] 已成功为您在根目录生成安装向导程序：AIAutoEditor_Setup_v2.1.4.exe
)

echo.
echo =======================================================
echo                 打包编译流程圆满结束！
echo =======================================================
echo 您的粉丝内测免安装文件夹位于: dist\web_gui
if exist AIAutoEditor_Setup_v2.1.4.exe (
    echo 您的粉丝内测安装向导位于: AIAutoEditor_Setup_v2.1.4.exe
)
echo.
echo 【如何使用】:
echo 1. 将向导程序 AIAutoEditor_Setup_v2.1.4.exe 直接发给粉丝。
echo 2. 粉丝双击即可像普通软件一样执行安装（默认安装在 AppData 个人目录下，免管理员权限，带桌面快捷方式和卸载功能）。
echo 3. 安装完成后，程序会自动运行并初始化配置。
echo =======================================================
pause
