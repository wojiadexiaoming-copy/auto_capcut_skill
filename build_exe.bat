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
echo =======================================================
echo                 打包编译流程圆满结束！
echo =======================================================
echo 您的粉丝内测免安装分发文件夹位于:
echo dist\web_gui
echo.
echo 【如何使用】:
echo 1. 将整个 dist\web_gui 文件夹打包成 zip 发送给粉丝内测。
echo 2. 粉丝解压后，双击运行 dist\web_gui\web_gui.exe 即可打开控制台。
echo 3. 程序启动时，会自动将内置的 config.yaml 默认模板复制在同级工作目录下，便于粉丝直接用记事本修改和填写他们自己的 Gemini Key。
echo =======================================================
pause
