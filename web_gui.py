import os
import sys

def setup_system_proxy():
    import os
    import sys
    if os.environ.get("HTTP_PROXY") or os.environ.get("HTTPS_PROXY") or os.environ.get("http_proxy") or os.environ.get("https_proxy"):
        return
    if sys.platform != 'win32':
        return
    try:
        import winreg
        reg = winreg.ConnectRegistry(None, winreg.HKEY_CURRENT_USER)
        key = winreg.OpenKey(reg, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
        proxy_enable, _ = winreg.QueryValueEx(key, "ProxyEnable")
        if proxy_enable:
            proxy_server, _ = winreg.QueryValueEx(key, "ProxyServer")
            if proxy_server:
                proxy_url = proxy_server
                if not proxy_url.startswith("http://") and not proxy_url.startswith("https://"):
                    proxy_url = f"http://{proxy_url}"
                os.environ["HTTP_PROXY"] = proxy_url
                os.environ["HTTPS_PROXY"] = proxy_url
                print(f"[Proxy Auto-Config] 已自动检测并应用 Windows 系统代理: {proxy_url}")
    except Exception:
        pass

setup_system_proxy()
import yaml
import json
import threading
import subprocess
import webbrowser
from flask import Flask, render_template, jsonify, request

def get_resource_path(relative_path):
    """ 获取打包后资源的绝对路径 """
    if getattr(sys, 'frozen', False):
        base_path = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
        return os.path.join(base_path, relative_path)
    return os.path.abspath(relative_path)

app = Flask(__name__, template_folder=get_resource_path("templates"))

# 屏蔽 Werkzeug 烦人的 HTTP 请求轮询日志，保持终端控制台清爽
import logging
log = logging.getLogger('werkzeug')
log.setLevel(logging.ERROR)

# 全局运行状态与日志缓存
process_running = False
log_buffer = []
log_lock = threading.Lock()

def load_config():
    config_path = "config.yaml"
    if not os.path.exists(config_path):
        # 如果当前工作目录下没有 config.yaml，尝试从打包后的只读目录中复制一份模板
        import shutil
        default_config = get_resource_path("config.template.yaml")
        if os.path.exists(default_config):
            try:
                shutil.copy(default_config, config_path)
                print(f"[Web Config] 已成功从打包模板自动初始化当前工作目录下的 config.yaml 配置文件。")
            except Exception as e:
                print(f"[Web Config] [警告] 自动初始化 config.yaml 失败: {e}")
        else:
            return {}
    
    if not os.path.exists(config_path):
        return {}
        
    with open(config_path, "r", encoding="utf-8") as f:
        try:
            return yaml.safe_load(f) or {}
        except Exception:
            return {}

def save_config(config_data):
    config_path = "config.yaml"
    with open(config_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config_data, f, allow_unicode=True, default_flow_style=False)

def get_drafts_root():
    config_data = load_config()
    drafts_root = config_data.get("jianying", {}).get("drafts_root")
    if drafts_root:
        return os.path.abspath(drafts_root)
    from utils.jianying_helper import get_jianying_drafts_dir
    sys_drafts = get_jianying_drafts_dir()
    if sys_drafts:
        return sys_drafts
    return os.path.abspath("jianying_drafts")

def run_subprocess_pipeline(cmd):
    global process_running, log_buffer
    process_running = True
    with log_lock:
        log_buffer.clear()
        log_buffer.append(">>> 启动剪辑流水线中...\n")
        log_buffer.append(f">>> 执行命令: {' '.join(cmd)}\n\n")
    
    try:
        # 启动进程，并将 stderr 合并到 stdout
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            shell=False
        )
        
        # 逐行读取输出并追加到全局日志缓存
        for line in proc.stdout:
            with log_lock:
                log_buffer.append(line)
            print(line, end="") # 打印在控制台
            
        proc.wait()
        process_running = False
        with log_lock:
            log_buffer.append(f"\n>>> 任务结束！退出码: {proc.returncode} <<<\n")
    except Exception as e:
        process_running = False
        with log_lock:
            log_buffer.append(f"\n>>> [错误] 进程启动或执行失败: {e} <<<\n")
        print(f"[Web GUI] 子进程启动失败: {e}")

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/config", methods=["GET", "POST"])
def manage_config():
    if request.method == "GET":
        return jsonify(load_config())
    else:
        new_config = request.json
        save_config(new_config)
        return jsonify({"success": True, "message": "配置保存成功！"})

@app.route("/api/select_file", methods=["POST"])
def select_file():
    # 采用 Tkinter 打开系统级原生文件对话框
    file_type = request.json.get("type", "video") # video, audio, image, directory
    
    import tkinter as tk
    from tkinter import filedialog
    
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True) # 置顶防止被网页遮挡
    
    file_path = ""
    if file_type == "video":
        file_path = filedialog.askopenfilename(
            title="选择视频文件",
            filetypes=[("视频文件", "*.mp4;*.mov;*.avi;*.mkv"), ("所有文件", "*.*")]
        )
    elif file_type == "audio":
        file_path = filedialog.askopenfilename(
            title="选择音频文件",
            filetypes=[("音频文件", "*.mp3;*.wav;*.m4a;*.aac"), ("所有文件", "*.*")]
        )
    elif file_type == "image":
        file_path = filedialog.askopenfilename(
            title="选择站位肖像图",
            filetypes=[("图片文件", "*.png;*.jpg;*.jpeg;*.webp"), ("所有文件", "*.*")]
        )
    elif file_type == "directory":
        file_path = filedialog.askdirectory(
            title="选择剪映草稿存放根目录"
        )
        
    root.destroy()
    
    if file_path:
        # 统一把斜杠替换为正斜杠方便处理
        file_path = file_path.replace("\\", "/")
        return jsonify({"success": True, "path": file_path})
    return jsonify({"success": False, "path": ""})

@app.route("/api/run", methods=["POST"])
def run_pipeline():
    global process_running
    if process_running:
        return jsonify({"success": False, "message": "流水线当前正在运行中，请勿重复提交！"})
        
    data = request.json
    video_path = data.get("video", "recording.mp4").strip()
    bgm_path = data.get("bgm", "").strip()
    avatar_path = data.get("avatar", "").strip()
    project_name = data.get("project_name", "").strip()
    mode = data.get("mode", "director") # director: 智能导演+剪辑, compile: 仅执行拼接合成
    
    # 视频剪裁与比例新配置
    video_mode = data.get("video_mode", "long").strip()
    aspect_ratio = data.get("aspect_ratio", "16:9").strip()
    layout_style = data.get("layout_style", "fit_blur").strip()
    
    if not video_path or not os.path.exists(video_path):
        return jsonify({"success": False, "message": f"未找到输入视频文件: {video_path}"})
        
    # 保存配置
    config_data = load_config()
    if bgm_path:
        if "bgm" not in config_data:
            config_data["bgm"] = {}
        config_data["bgm"]["url"] = bgm_path
    if avatar_path:
        if "avatar" not in config_data:
            config_data["avatar"] = {}
        config_data["avatar"]["path"] = avatar_path
        
    if "video" not in config_data:
        config_data["video"] = {}
    config_data["video"]["mode"] = video_mode
    config_data["video"]["aspect_ratio"] = aspect_ratio
    config_data["video"]["layout_style"] = layout_style
    save_config(config_data)
    
    # 构造执行命令
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(sys.executable)
        main_path = os.path.join(exe_dir, "main.exe")
        cmd = [main_path, "--video", video_path]
    else:
        cmd = [sys.executable, "-u", "main.py", "--video", video_path]
    if bgm_path:
        cmd.extend(["--bgm", bgm_path])
    if avatar_path:
        cmd.extend(["--avatar", avatar_path])
    if project_name:
        cmd.extend(["--project-name", project_name])
    if video_mode:
        cmd.extend(["--video-mode", video_mode])
    if aspect_ratio:
        cmd.extend(["--aspect-ratio", aspect_ratio])
    if layout_style:
        cmd.extend(["--layout-style", layout_style])
        
    # 如果是“仅执行拼接”模式，代表剧本已存在，我们需要确保不触发大模型导演。
    if mode == "compile":
        if not project_name:
            # 根据视频名称，推导默认项目名进行脚本查找
            video_base = os.path.splitext(os.path.basename(video_path))[0]
            project_name_resolved = f"{video_base}_自动剪辑"
        else:
            project_name_resolved = project_name
            
        drafts_root = get_drafts_root()
        script_path = os.path.join(drafts_root, project_name_resolved, "script.txt")
            
        if not os.path.exists(script_path):
            return jsonify({"success": False, "message": f"模式为【仅剪辑拼接】，但在项目路径下未找到剪辑剧本 {script_path}！请先执行智能导演生成剧本。"})
        cmd.extend(["--script", script_path])
        
    # 在后台线程运行，防止阻塞 Flask 服务
    thread = threading.Thread(target=run_subprocess_pipeline, args=(cmd,))
    thread.start()
    
    return jsonify({"success": True, "message": "流水线启动成功，请查看日志！"})

@app.route("/api/logs", methods=["GET"])
def get_logs():
    global process_running, log_buffer
    with log_lock:
        return jsonify({
            "running": process_running,
            "logs": "".join(log_buffer)
        })

@app.route("/api/projects", methods=["GET"])
def get_projects():
    projects_dir = get_drafts_root()
    project_list = []
    if os.path.exists(projects_dir) and os.path.isdir(projects_dir):
        for name in os.listdir(projects_dir):
            sub_dir = os.path.join(projects_dir, name)
            if os.path.isdir(sub_dir):
                video_file = os.path.join(sub_dir, f"{name}.mp4")
                script_file = os.path.join(sub_dir, "script.txt")
                # 只有包含这几个特征（如包含 draft_content.json 或 script.txt）的文件夹才被识别为剪辑工程，避免误判
                if os.path.exists(script_file) or os.path.exists(os.path.join(sub_dir, "draft_content.json")):
                    has_video = os.path.exists(video_file)
                    has_script = os.path.exists(script_file)
                    has_cover_prompts = os.path.exists(os.path.join(sub_dir, "cover_prompts.json"))
                    has_social_prompts = os.path.exists(os.path.join(sub_dir, "social_media_prompts.json"))
                    
                    import time
                    mtime = os.path.getmtime(sub_dir)
                    time_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime))
                    
                    project_list.append({
                        "name": name,
                        "folder": sub_dir.replace("\\", "/"),
                        "has_video": has_video,
                        "has_script": has_script,
                        "has_cover_prompts": has_cover_prompts,
                        "has_social_prompts": has_social_prompts,
                        "time": time_str
                    })
    project_list.sort(key=lambda x: x["time"], reverse=True)
    return jsonify(project_list)

@app.route("/api/cover_prompts", methods=["GET"])
def get_cover_prompts():
    project_name = request.args.get("project_name", "")
    if not project_name:
        return jsonify({"success": False, "message": "Missing project_name parameter"}), 400
    
    drafts_root = get_drafts_root()
    prompts_path = os.path.join(drafts_root, project_name, "cover_prompts.json")
    if not os.path.exists(prompts_path):
        return jsonify({"success": False, "message": "该项目尚未生成封面提示词文件。"}), 404
        
    try:
        with open(prompts_path, "r", encoding="utf-8") as f:
            prompts = json.load(f)
        return jsonify({"success": True, "cover_prompts": prompts})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route("/api/save_cover_prompts", methods=["POST"])
def save_cover_prompts_api():
    data = request.json
    project_name = data.get("project_name", "")
    cover_prompts = data.get("cover_prompts", {})
    if not project_name or not cover_prompts:
        return jsonify({"success": False, "message": "Missing parameters"}), 400
        
    drafts_root = get_drafts_root()
    prompts_path = os.path.join(drafts_root, project_name, "cover_prompts.json")
    txt_path = os.path.join(drafts_root, project_name, "cover_prompts.txt")
    try:
        os.makedirs(os.path.dirname(prompts_path), exist_ok=True)
        with open(prompts_path, "w", encoding="utf-8") as f:
            json.dump(cover_prompts, f, ensure_ascii=False, indent=2)
            
        from utils.gemini_helper import save_cover_prompts_txt
        save_cover_prompts_txt(cover_prompts, txt_path)
        
        return jsonify({"success": True, "message": "封面提示词保存成功（同步更新TXT记事本）！"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route("/api/social_prompts", methods=["GET"])
def get_social_prompts():
    project_name = request.args.get("project_name", "")
    if not project_name:
        return jsonify({"success": False, "message": "Missing project_name parameter"}), 400
    
    drafts_root = get_drafts_root()
    social_path = os.path.join(drafts_root, project_name, "social_media_prompts.json")
    if not os.path.exists(social_path):
        return jsonify({"success": False, "message": "该项目尚未生成社交发布建议文案。"}), 404
        
    try:
        with open(social_path, "r", encoding="utf-8") as f:
            prompts = json.load(f)
        return jsonify({"success": True, "social_prompts": prompts})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route("/api/save_social_prompts", methods=["POST"])
def save_social_prompts_api():
    data = request.json
    project_name = data.get("project_name", "")
    social_prompts = data.get("social_prompts", {})
    if not project_name or not social_prompts:
        return jsonify({"success": False, "message": "Missing parameters"}), 400
        
    drafts_root = get_drafts_root()
    social_path = os.path.join(drafts_root, project_name, "social_media_prompts.json")
    txt_path = os.path.join(drafts_root, project_name, "social_media_prompts.txt")
    try:
        os.makedirs(os.path.dirname(social_path), exist_ok=True)
        with open(social_path, "w", encoding="utf-8") as f:
            json.dump(social_prompts, f, ensure_ascii=False, indent=2)
            
        from utils.gemini_helper import save_social_prompts_txt
        save_social_prompts_txt(social_prompts, txt_path)
        
        return jsonify({"success": True, "message": "社交文案建议保存成功（同步更新TXT记事本）！"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route("/api/regenerate_covers", methods=["POST"])
def regenerate_covers_api():
    data = request.json
    project_name = data.get("project_name", "")
    if not project_name:
        return jsonify({"success": False, "message": "Missing project_name parameter"}), 400
        
    drafts_root = get_drafts_root()
    project_dir = os.path.join(drafts_root, project_name)
    config_data = load_config()
    
    # 启动后台线程生图
    from utils.cover_helper import generate_covers_async
    t = threading.Thread(
        target=generate_covers_async,
        args=(project_dir, config_data, True),
        name="CoverGeneratorThread"
    )
    t.start()
    return jsonify({"success": True, "message": "已在后台启动强制更新封面生图任务！请查看终端控制台日志，或刷新目录查看新生成的封面文件。"})

# 全局缓存活跃的 chat 会话对象
active_chat_sessions = {}

def parse_project_version_and_basename(folder_name):
    import re
    # 匹配时间戳后缀 _YYYYMMDD_HHMMSS
    ts_match = re.search(r'_(\d{8}_\d{6})$', folder_name)
    if ts_match:
        name_without_ts = folder_name[:ts_match.start()]
    else:
        name_without_ts = folder_name

    # 匹配末尾的版本编号，如 _01, _02 等
    version_match = re.search(r'_(\d+)$', name_without_ts)
    if version_match:
        version_num = int(version_match.group(1))
        basename = name_without_ts[:version_match.start()]
    else:
        version_num = 0
        basename = name_without_ts
        
    return basename, version_num

@app.route("/api/chat_feedback", methods=["POST"])
def chat_feedback_api():
    global active_chat_sessions
    data = request.json
    project_name = data.get("project_name", "")
    feedback_text = data.get("feedback", "").strip()
    video_path = data.get("video_path", "").strip()
    version_mode = data.get("version_mode", "overwrite").strip() # overwrite 或 new_version
    
    if not project_name or not feedback_text:
        return jsonify({"success": False, "message": "项目名称和反馈内容不能为空！"}), 400
        
    drafts_root = get_drafts_root()
    project_dir = os.path.join(drafts_root, project_name)
    if not os.path.exists(project_dir):
        return jsonify({"success": False, "message": f"项目目录不存在: {project_dir}"}), 404
        
    config_data = load_config()
    
    # 1. 尝试获取或从 chat_history.json 恢复 chat 会话
    chat = active_chat_sessions.get(project_name)
    if not chat:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip() or config_data.get("gemini", {}).get("api_key", "").strip()
        if not api_key:
            return jsonify({"success": False, "message": "未检测到已配置的 API Key，无法与 AI 导演对话。"}), 400
            
        api_type = config_data.get("gemini", {}).get("api_type", "gemini")
        if api_type == "openai_proxy":
            from utils.gemini_helper import load_chat_history
            chat = load_chat_history(project_dir, config=config_data)
        else:
            import google.generativeai as genai
            from utils.gemini_helper import configure_genai, load_chat_history
            configure_genai(config_data)
            model_name = config_data.get("gemini", {}).get("model", "gemini-flash-lite-latest")
            model = genai.GenerativeModel(model_name=model_name)
            chat = load_chat_history(project_dir, model, config=config_data)
            
        active_chat_sessions[project_name] = chat

    # 1.5 如果选择“新建版本”迭代，复制整个项目文件夹到全新带版本号的目录中，并切换上下文
    if version_mode == "new_version":
        basename, version_num = parse_project_version_and_basename(project_name)
        new_version_num = version_num + 1
        import time
        new_timestamp = time.strftime("%Y%m%d_%H%M%S")
        new_project_name = f"{basename}_{new_version_num:02d}_{new_timestamp}"
        new_project_dir = os.path.join(drafts_root, new_project_name)
        
        try:
            import shutil
            shutil.copytree(project_dir, new_project_dir)
            # 切换项目路径与项目名称上下文
            project_dir = new_project_dir
            project_name = new_project_name
            # 将当前会话句柄继承转移给新项目
            active_chat_sessions[new_project_name] = chat
        except Exception as e_copy:
            print(f"[Web GUI] [警告] 新建对比版本复制文件夹失败: {e_copy}")
            return jsonify({"success": False, "message": f"新建对比版本时，复制项目文件夹失败: {str(e_copy)}"}), 500
        
    # 2. 构造反馈 Prompt，并施加结构化 Schema 约束
    prompt = f"""
    用户对当前版剧本提出了以下微调意见：
    「{feedback_text}」

    请结合先前的对话历史与视频上下文，对原剧本进行修改，并输出最新完整的视频分段剧本 JSON。
    你必须遵守以下铁律：
    1. 严格以 JSON 格式输出，禁止在 JSON 之外夹杂任何解释文字或 Markdown 标签。
    2. 返回的 JSON 必须是一个对象，包含以下字段：
       - project_name: 当前项目的名称
       - segments: 数组，数组每一项必须包含以下字段：
         * visual_event_title: 章节简短标题 (3-6个汉字)
         * visual_event_description: 画面动作说明
         * start_time: 开始时间
         * end_time: 结束时间
         * action_duration_seconds: 动作持续秒数
         * script_draft: 经过你修改或精简后的台词草稿 (字数必须与动作持续时间匹配)
         * requires_freeze: 是否定格 (boolean)
         * freeze_last_frame_seconds: 定格时长（浮点数，秒。如 0.0）
         * mode: 展示模式 ("avatar"、"freeze" 或 "typewriter")
       - cover_prompts: 对象，必须包含 version_1, version_2, version_3 三个字段的中文封面设计提示词
       - social_media_prompts: 对象，必须包含 version_1, version_2, version_3 三个字段的社交平台发布建议。每个版本必须包含 title, content, topics 三个子字段。
    """
    
    # 3. 发送给会话，带有 API 级 JSON 强行格式约束
    from utils.gemini_helper import send_message_with_retry, save_chat_history, save_cover_prompts_txt, save_social_prompts_txt
    try:
        response = send_message_with_retry(
            chat,
            prompt,
            generation_config={"response_mime_type": "application/json"}
        )
        
        res_json = json.loads(response.text.strip())
        
        # 4. 覆盖写入本地的所有对应剧本与文本资产
        script_path = os.path.join(project_dir, "script.txt")
        prompts_path = os.path.join(project_dir, "cover_prompts.json")
        prompts_txt_path = os.path.join(project_dir, "cover_prompts.txt")
        social_path = os.path.join(project_dir, "social_media_prompts.json")
        social_txt_path = os.path.join(project_dir, "social_media_prompts.txt")
        
        segments = res_json.get("segments", [])
        cover_prompts = res_json.get("cover_prompts", {})
        social_prompts = res_json.get("social_media_prompts", {})
        proj_name_actual = res_json.get("project_name", project_name)
        
        # 写入 script.txt
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(f"# name: {proj_name_actual}\n\n")
            for item in segments:
                start = item.get("start_time", "0:00")
                end = item.get("end_time", "0:00")
                freeze_seconds = float(item.get("freeze_last_frame_seconds", 0.0))
                mode = item.get("mode", "freeze").strip()
                title = item.get("visual_event_title", "").strip()
                narration = item.get("script_draft", "").strip()
                
                if freeze_seconds > 0.0:
                    f.write(f"[{start} - {end}, freeze={freeze_seconds:.2f}, mode={mode}, title=\"{title}\"]\n")
                else:
                    f.write(f"[{start} - {end}, mode={mode}, title=\"{title}\"]\n")
                f.write(f"{narration}\n\n")
                
        # 写入 JSON 与 TXT 封面/社媒文件
        with open(prompts_path, "w", encoding="utf-8") as pf:
            json.dump(cover_prompts, pf, ensure_ascii=False, indent=2)
        save_cover_prompts_txt(cover_prompts, prompts_txt_path)
        
        with open(social_path, "w", encoding="utf-8") as sf:
            json.dump(social_prompts, sf, ensure_ascii=False, indent=2)
        save_social_prompts_txt(social_prompts, social_txt_path)
        
        # 5. 持久化保存 chat 历史状态
        save_chat_history(project_dir, chat)
        
        # 6. 后台自动触发快速重剪视频 (以 compile 模式运行)
        resolved_video_path = video_path
        if not resolved_video_path:
            assets_dir = os.path.join(project_dir, "assets")
            if os.path.exists(assets_dir):
                for item in os.listdir(assets_dir):
                    if item.lower().endswith(".mp4"):
                        resolved_video_path = os.path.join(assets_dir, item)
                        break
                        
        if not resolved_video_path or not os.path.exists(resolved_video_path):
            return jsonify({
                "success": True, 
                "message": "AI 剧本和配音已成功重新微调修改！由于未在工程目录中匹配到原始视频文件，已跳过本地自动编译重剪，您可以手动点击执行拼接。",
                "new_project_name": project_name
            })
            
        config_data = load_config()
        v_mode = config_data.get("video", {}).get("mode", "long")
        v_ratio = config_data.get("video", {}).get("aspect_ratio", "16:9")
        v_layout = config_data.get("video", {}).get("layout_style", "fit_blur")

        if getattr(sys, 'frozen', False):
            exe_dir = os.path.dirname(sys.executable)
            main_path = os.path.join(exe_dir, "main.exe")
            cmd = [
                main_path,
                "--video", resolved_video_path,
                "--project-name", project_name,
                "--script", script_path,
                "--video-mode", v_mode,
                "--aspect-ratio", v_ratio,
                "--layout-style", v_layout
            ]
        else:
            cmd = [
                sys.executable, "-u",
                "main.py",
                "--video", resolved_video_path,
                "--project-name", project_name,
                "--script", script_path,
                "--video-mode", v_mode,
                "--aspect-ratio", v_ratio,
                "--layout-style", v_layout
            ]
        
        thread = threading.Thread(target=run_subprocess_pipeline, args=(cmd,))
        thread.start()
        
        return jsonify({
            "success": True,
            "message": "AI 导演微调重写成功！后台快速重新剪辑合并任务已启动，请在下方的日志面板查看进度！",
            "new_project_name": project_name
        })
        
    except Exception as e:
        return jsonify({"success": False, "message": f"AI 协同微调过程出错: {str(e)}"}), 500

@app.route("/api/open_folder", methods=["POST"])
def open_folder():
    folder_path = request.json.get("folder", "")
    if folder_path and os.path.exists(folder_path):
        abs_path = os.path.abspath(folder_path)
        try:
            os.startfile(abs_path)
            return jsonify({"success": True, "message": "已打开资源管理器！"})
        except Exception as e:
            return jsonify({"success": False, "message": f"打开文件夹失败: {e}"})
    return jsonify({"success": False, "message": "路径不存在！"})

def optimize_script_internal(project_name, feedback_text, video_path):
    import json
    import sys
    from utils.gemini_helper import save_cover_prompts_txt, save_social_prompts_txt, save_chat_history
    
    drafts_root = get_drafts_root()
    project_dir = os.path.join(drafts_root, project_name)
    if not os.path.exists(project_dir):
        return False, f"项目目录不存在: {project_dir}"
        
    config_data = load_config()
    
    # 1. 尝试从 chat_history.json 恢复 chat 会话
    api_key = os.environ.get("GEMINI_API_KEY", "").strip() or config_data.get("gemini", {}).get("api_key", "").strip()
    if not api_key:
        return False, "未检测到已配置的 API Key，无法与 AI 导演对话。"
        
    api_type = config_data.get("gemini", {}).get("api_type", "gemini")
    if api_type == "openai_proxy":
        from utils.gemini_helper import load_chat_history
        chat = load_chat_history(project_dir, config=config_data)
    else:
        import google.generativeai as genai
        from utils.gemini_helper import configure_genai, load_chat_history
        configure_genai(config_data)
        model_name = config_data.get("gemini", {}).get("model", "gemini-flash-lite-latest")
        model = genai.GenerativeModel(model_name=model_name)
        chat = load_chat_history(project_dir, model, config=config_data)
        
    # 2. 构造反馈 Prompt
    prompt = f"""
    用户对当前版剧本提出了以下微调意见：
    「{feedback_text}」

    请结合先前的对话历史与视频上下文，对原剧本进行修改，并输出最新完整的视频分段剧本 JSON。
    你必须遵守以下铁律：
    1. 严格以 JSON 格式输出，禁止在 JSON 之外夹杂任何解释文字或 Markdown 标签。
    2. 返回的 JSON 必须是一个对象，包含以下字段：
       - project_name: 当前项目的名称
       - segments: 数组，数组每一项必须包含以下字段：
         * visual_event_title: 章节简短标题 (3-6个汉字)
         * visual_event_description: 画面动作说明
         * start_time: 开始时间
         * end_time: 结束时间
         * action_duration_seconds: 动作持续秒数
         * script_draft: 经过你修改或精简后的台词草稿 (字数必须与动作持续时间匹配)
         * requires_freeze: 是否定格 (boolean)
         * freeze_last_frame_seconds: 定格时长（浮点数，秒。如 0.0）
         * mode: 展示模式 ("avatar"、"freeze" 或 "typewriter")
       - cover_prompts: 对象，必须包含 version_1, version_2, version_3 三个字段的中文封面设计提示词
       - social_media_prompts: 对象，必须包含 version_1, version_2, version_3 三个字段的社交平台发布建议。每个版本必须包含 title, content, topics 三个子字段。
    """
    
    try:
        response_text = ""
        if api_type == "openai_proxy":
            response = chat.send_message(prompt)
            response_text = response.text.strip()
        else:
            import google.generativeai as genai
            response = chat.send_message(
                prompt,
                generation_config=genai.types.GenerationConfig(response_mime_type="application/json")
            )
            response_text = response.text.strip()
            
        if response_text.startswith("```json"):
            response_text = response_text[7:]
        if response_text.endswith("```"):
            response_text = response_text[:-3]
        response_text = response_text.strip()
        
        parsed_data = json.loads(response_text)
        
        segments = parsed_data.get("segments", [])
        cover_prompts = parsed_data.get("cover_prompts", {})
        social_prompts = parsed_data.get("social_media_prompts", {})
        
        script_path = os.path.join(project_dir, "script.txt")
        prompts_path = os.path.join(project_dir, "cover_prompts.json")
        prompts_txt_path = os.path.join(project_dir, "cover_prompts.txt")
        social_path = os.path.join(project_dir, "social_media_prompts.json")
        social_txt_path = os.path.join(project_dir, "social_media_prompts.txt")
        
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(f"# project_name: {project_name}\n\n")
            for item in segments:
                start = item.get("start_time", "00:00")
                end = item.get("end_time", "00:00")
                freeze_seconds = float(item.get("freeze_last_frame_seconds", 0.0))
                mode = item.get("mode", "freeze").strip()
                title = item.get("visual_event_title", "").strip()
                narration = item.get("script_draft", "").strip()
                
                if freeze_seconds > 0.0:
                    f.write(f"[{start} - {end}, freeze={freeze_seconds:.2f}, mode={mode}, title=\"{title}\"]\n")
                else:
                    f.write(f"[{start} - {end}, mode={mode}, title=\"{title}\"]\n")
                f.write(f"{narration}\n\n")
                
        with open(prompts_path, "w", encoding="utf-8") as pf:
            json.dump(cover_prompts, pf, ensure_ascii=False, indent=2)
        save_cover_prompts_txt(cover_prompts, prompts_txt_path)
        
        with open(social_path, "w", encoding="utf-8") as sf:
            json.dump(social_prompts, sf, ensure_ascii=False, indent=2)
        save_social_prompts_txt(social_prompts, social_txt_path)
        
        save_chat_history(project_dir, chat)
        
        resolved_video_path = video_path
        if not resolved_video_path:
            assets_dir = os.path.join(project_dir, "assets")
            if os.path.exists(assets_dir):
                for item in os.listdir(assets_dir):
                    if item.lower().endswith(".mp4"):
                        resolved_video_path = os.path.join(assets_dir, item)
                        break
                        
        if not resolved_video_path or not os.path.exists(resolved_video_path):
            return True, f"剧本优化完成。未匹配到原始视频，已跳过合成阶段。\n剧本文件: {script_path}"
            
        if getattr(sys, 'frozen', False):
            exe_dir = os.path.dirname(sys.executable)
            main_path = os.path.join(exe_dir, "main.exe")
            cmd = [main_path, "--video", resolved_video_path, "--script", script_path, "--project-name", project_name]
        else:
            cmd = [sys.executable, "main.py", "--video", resolved_video_path, "--script", script_path, "--project-name", project_name]
            
        import subprocess
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
        if proc.returncode == 0 or "最终成品视频已输出至" in proc.stdout:
            return True, f"二次优化成功并已重新编译成品！\nStdout:\n{proc.stdout}"
        else:
            return False, f"剧本已优化写回，但渲染合并失败。\nStdout:\n{proc.stdout}\nStderr:\n{proc.stderr}"
            
    except Exception as e:
        return False, f"微调重剪失败: {str(e)}"

def run_mcp_server():
    import json
    import sys
    
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stdin.reconfigure(encoding='utf-8')
    except Exception:
        pass
    
    original_stdout = sys.stdout
    sys.stdout = sys.stderr
    
    def send_response(response_obj):
        original_stdout.write(json.dumps(response_obj, ensure_ascii=False) + "\n")
        original_stdout.flush()

    while True:
        try:
            line = sys.stdin.readline()
            if not line:
                break
            
            req = json.loads(line)
            method = req.get("method")
            req_id = req.get("id")
            
            if method == "initialize":
                res = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {
                            "tools": {}
                        },
                        "serverInfo": { "name": "ai-video-editor", "version": "2.1.4" }
                    }
                }
                send_response(res)
                
            elif method == "tools/list":
                # 全量配置 Schema 声明
                tool_properties = {
                    "video_path": { "type": "string", "description": "原始视频绝对路径" },
                    "project_name": { "type": "string", "description": "项目英文或数字标识名" },
                    "video_mode": { "type": "string", "enum": ["long", "short"], "description": "视频剪辑模式，short为竖版快剪模版，long为常规长视频" },
                    "aspect_ratio": { "type": "string", "enum": ["16:9", "9:16"], "description": "输出画面比例，9:16为竖屏，16:9为横屏" },
                    "layout_style": { "type": "string", "enum": ["fit_blur", "fill", "fit_black"], "description": "竖屏填充样式，fit_blur为自适应高斯模糊背板" },
                    "smart_trim": { "type": "string", "enum": ["true", "false"], "description": "是否开启无操作/静止废片裁剪" },
                    "smart_trim_duration": { "type": "number", "description": "静止废片裁剪时长阈值(秒)" },
                    "smart_trim_threshold": { "type": "number", "description": "静止废片裁剪灰度变化度阈值" },
                    "progress_bar_enabled": { "type": "string", "enum": ["true", "false"], "description": "是否添加绿幕进度条贴片" },
                    "progress_bar_type": { "type": "string", "enum": ["chapter", "classic"], "description": "进度条类型，chapter为章节分段进度条" },
                    "progress_bar_pos": { "type": "string", "enum": ["top", "bottom"], "description": "进度条垂直位置" },
                    "voice_cloning_enabled": { "type": "string", "enum": ["true", "false"], "description": "是否开启极速声音克隆" },
                    "voice_cloning_provider": { "type": "string", "description": "声音克隆厂商，如 fishaudio" },
                    "voice_cloning_key": { "type": "string", "description": "声音克隆接口 API Key" },
                    "voice_cloning_id": { "type": "string", "description": "声音克隆 Voice ID" },
                    "voice_cloning_ref": { "type": "string", "description": "声音克隆本地参考音频路径/文件名" },
                    "subtitle_style": { "type": "string", "enum": ["stroke", "capsule", "classic"], "description": "字幕类型，stroke为现代文字描边" },
                    "subtitle_font_size": { "type": "integer", "description": "字幕字号大小" }
                }
                
                res = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {
                                "name": "analyze_video",
                                "description": "分析视频，自动提取运动关键帧并产生解说词/剧本大纲结构。适用于视频处理的首轮分析（若不传剧本可全自动跑通）。",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": tool_properties,
                                    "required": ["video_path", "project_name"]
                                }
                            },
                            {
                                "name": "compile_video",
                                "description": "根据传入的 script.txt 剧本，全自动触发配音生成、音画对齐、进度条渲染并打包剪映草稿。适用于一键完整合成。",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        **tool_properties,
                                        "script_path": { "type": "string", "description": "剧本控制文件（script.txt）绝对路径" },
                                        "bgm_path": { "type": "string", "description": "可选本地背景音乐路径" }
                                    },
                                    "required": ["video_path", "script_path", "project_name"]
                                }
                            },
                            {
                                "name": "optimize_video_script",
                                "description": "对已经生成的视频和剧本进行二次微调优化。大模型会根据口头反馈重写剧本并触发快速重剪重编。",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "project_name": { "type": "string", "description": "需要优化的现有项目工程标识名" },
                                        "feedback": { "type": "string", "description": "用户的口头二次优化反馈意见（如：把第一段解说词改得更生动、添加叠化转场等）" },
                                        "video_path": { "type": "string", "description": "原始视频绝对路径，留空将自动从资产目录中检索" }
                                    },
                                    "required": ["project_name", "feedback"]
                                }
                            }
                        ]
                    }
                }
                send_response(res)
                
            elif method == "tools/call":
                params = req.get("params", {})
                tool_name = params.get("name")
                arguments = params.get("arguments", {})
                
                if tool_name in ["analyze_video", "compile_video"]:
                    video_path = arguments.get("video_path")
                    proj_name = arguments.get("project_name")
                    
                    # 基础命令构建
                    if getattr(sys, 'frozen', False):
                        exe_dir = os.path.dirname(sys.executable)
                        main_path = os.path.join(exe_dir, "main.exe")
                        cmd = [main_path, "--video", video_path, "--project-name", proj_name]
                    else:
                        cmd = [sys.executable, "main.py", "--video", video_path, "--project-name", proj_name]
                        
                    # 判断是否仅抽帧
                    if tool_name == "analyze_video":
                        cmd.append("--only-keyframes")
                    else:
                        script_path = arguments.get("script_path")
                        cmd.extend(["--script", script_path])
                        
                    # 扩展控制项映射
                    bgm_path = arguments.get("bgm_path")
                    if bgm_path: cmd.extend(["--bgm", bgm_path])
                    
                    v_mode = arguments.get("video_mode")
                    if v_mode: cmd.extend(["--video-mode", v_mode])
                    
                    v_ratio = arguments.get("aspect_ratio")
                    if v_ratio: cmd.extend(["--aspect-ratio", v_ratio])
                    
                    v_layout = arguments.get("layout_style")
                    if v_layout: cmd.extend(["--layout-style", v_layout])
                    
                    s_trim = arguments.get("smart_trim")
                    if s_trim: cmd.extend(["--smart-trim", s_trim])
                    
                    s_trim_dur = arguments.get("smart_trim_duration")
                    if s_trim_dur is not None: cmd.extend(["--smart-trim-duration", str(s_trim_dur)])
                    
                    s_trim_th = arguments.get("smart_trim_threshold")
                    if s_trim_th is not None: cmd.extend(["--smart-trim-threshold", str(s_trim_th)])
                    
                    pb_en = arguments.get("progress_bar_enabled")
                    if pb_en: cmd.extend(["--progress-bar-enabled", pb_en])
                    
                    pb_type = arguments.get("progress_bar_type")
                    if pb_type: cmd.extend(["--progress-bar-type", pb_type])
                    
                    pb_pos = arguments.get("progress_bar_pos")
                    if pb_pos: cmd.extend(["--progress-bar-pos", pb_pos])
                    
                    vc_en = arguments.get("voice_cloning_enabled")
                    if vc_en: cmd.extend(["--voice-cloning-enabled", vc_en])
                    
                    vc_prov = arguments.get("voice_cloning_provider")
                    if vc_prov: cmd.extend(["--voice-cloning-provider", vc_prov])
                    
                    vc_key = arguments.get("voice_cloning_key")
                    if vc_key: cmd.extend(["--voice-cloning-key", vc_key])
                    
                    vc_id = arguments.get("voice_cloning_id")
                    if vc_id: cmd.extend(["--voice-cloning-id", vc_id])
                    
                    vc_ref = arguments.get("voice_cloning_ref")
                    if vc_ref: cmd.extend(["--voice-cloning-ref", vc_ref])
                    
                    sub_style = arguments.get("subtitle_style")
                    if sub_style: cmd.extend(["--subtitle-style", sub_style])
                    
                    sub_size = arguments.get("subtitle_font_size")
                    if sub_size is not None: cmd.extend(["--subtitle-font-size", str(sub_size)])
                    
                    import subprocess
                    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
                    stdout_content = proc.stdout
                    stderr_content = proc.stderr
                    
                    result_data = None
                    for l in stdout_content.splitlines():
                        if l.startswith("__RESULT__:"):
                            try:
                                result_data = json.loads(l.split(":", 1)[1])
                            except Exception:
                                pass
                                
                    if tool_name == "analyze_video" and result_data:
                        res = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "content": [
                                    {
                                        "type": "text",
                                        "text": f"视频分析成功。\n项目名称: {result_data.get('project_name')}\n工作目录: {result_data.get('project_dir')}\n剧本大纲文件: {result_data.get('script_file')}\n\n请指示 Agent 对该剧本进行解析修改，随后执行 compile_video 工具。"
                                    }
                                ],
                                "isError": False
                            }
                        }
                    elif tool_name == "compile_video" and ("最终成品视频已输出至" in stdout_content or proc.returncode == 0):
                        res = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "content": [
                                    {
                                        "type": "text",
                                        "text": f"音视频编译及剪映草稿生成成功。\n输出详情:\n{stdout_content}"
                                    }
                                ],
                                "isError": False
                            }
                        }
                    else:
                        res = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "content": [
                                    {
                                        "type": "text",
                                        "text": f"操作失败。\nStdout:\n{stdout_content}\nStderr:\n{stderr_content}"
                                    }
                                ],
                                "isError": True
                            }
                        }
                    send_response(res)
                    
                elif tool_name == "optimize_video_script":
                    # 执行已生成视频的二次优化反馈
                    proj_name = arguments.get("project_name")
                    feedback = arguments.get("feedback")
                    video_path = arguments.get("video_path", "")
                    
                    success, msg = optimize_script_internal(proj_name, feedback, video_path)
                    res = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [
                                {
                                    "type": "text",
                                    "text": msg
                                }
                            ],
                            "isError": not success
                        }
                    }
                    send_response(res)
                else:
                    res = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": { "code": -32601, "message": "Method not found" }
                    }
                    send_response(res)
            else:
                if req_id is not None:
                    res = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": { "code": -32601, "message": "Method not found" }
                    }
                    send_response(res)
        except Exception:
            pass

def start_server():
    webbrowser.open("http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)

if __name__ == "__main__":
    if "--mcp-mode" in sys.argv:
        run_mcp_server()
    else:
        start_server()
