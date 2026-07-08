import os
import sys
import yaml
import json
import threading
import subprocess
import webbrowser
from flask import Flask, render_template, jsonify, request

app = Flask(__name__, template_folder="templates")

# 全局运行状态与日志缓存
process_running = False
log_buffer = []
log_lock = threading.Lock()

def load_config():
    config_path = "config.yaml"
    if not os.path.exists(config_path):
        return {}
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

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
    
    # 启动进程，并将 stderr 合并到 stdout
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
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
    file_type = request.json.get("type", "video") # video, audio, image
    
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
    save_config(config_data)
    
    # 构造执行命令
    cmd = [sys.executable, "main.py", "--video", video_path]
    if bgm_path:
        cmd.extend(["--bgm", bgm_path])
    if avatar_path:
        cmd.extend(["--avatar", avatar_path])
    if project_name:
        cmd.extend(["--project-name", project_name])
        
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

def start_server():
    webbrowser.open("http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)

if __name__ == "__main__":
    start_server()
