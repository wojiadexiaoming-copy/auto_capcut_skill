import os
import sys
import json
import uuid
import threading
import subprocess

# 将上一级目录加入 sys.path 以支持加载主目录下的模块
parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(parent_dir)

from web_gui import load_config, get_drafts_root

# 全局任务字典及线程锁，确保高并发下的状态读写安全性
tasks_lock = threading.Lock()
active_tasks = {}

def run_task_in_background(task_id, cmd, project_dir, log_file_path):
    """
    后台工作线程：启动主引擎子进程并实时更新进度
    """
    with tasks_lock:
        active_tasks[task_id]["status"] = "running"
        active_tasks[task_id]["progress"] = 5
        active_tasks[task_id]["log"] = "初始化剪辑环境并加载视频..."

    try:
        # 启动 main.py 子进程，并将 stderr 重定向到 stdout 以便于行流解析
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            bufsize=1
        )

        output_lines = []
        while True:
            line = proc.stdout.readline()
            if not line and proc.poll() is not None:
                break
            if line:
                cleaned = line.strip()
                output_lines.append(cleaned)
                
                # 行流关键事件监听，动态估算进度值
                progress_val = None
                log_msg = cleaned
                
                if "[Main] 提取运动关键帧完毕" in cleaned:
                    progress_val = 25
                elif "调用 Gemini 模型获取视频解说" in cleaned:
                    progress_val = 35
                elif "[Main] 生成配音音频完毕" in cleaned:
                    progress_val = 60
                elif "[Main] FFmpeg 拼接音视频完毕" in cleaned:
                    progress_val = 85
                elif "最终成品视频已输出至" in cleaned:
                    progress_val = 100
                elif "__RESULT__:" in cleaned:
                    try:
                        result_json = json.loads(cleaned.split(":", 1)[1])
                        with tasks_lock:
                            active_tasks[task_id]["result"] = result_json
                    except Exception:
                        pass
                
                with tasks_lock:
                    if progress_val is not None:
                        active_tasks[task_id]["progress"] = progress_val
                    active_tasks[task_id]["log"] = log_msg

        proc.wait()
        full_stdout = "\n".join(output_lines)

        # 写入本地文件以备核查
        try:
            with open(log_file_path, "w", encoding="utf-8") as f:
                f.write(full_stdout)
        except Exception:
            pass

        with tasks_lock:
            if proc.returncode == 0 or "最终成品视频已输出至" in full_stdout:
                active_tasks[task_id]["status"] = "completed"
                active_tasks[task_id]["progress"] = 100
                active_tasks[task_id]["log"] = "视频剪辑与草稿生成已全部完成！"
            else:
                active_tasks[task_id]["status"] = "failed"
                active_tasks[task_id]["progress"] = 100
                active_tasks[task_id]["error"] = f"进程异常退出，返回码: {proc.returncode}"
                active_tasks[task_id]["log"] = f"执行出错。控制台日志:\n{full_stdout}"

    except Exception as e:
        with tasks_lock:
            active_tasks[task_id]["status"] = "failed"
            active_tasks[task_id]["progress"] = 100
            active_tasks[task_id]["error"] = str(e)
            active_tasks[task_id]["log"] = f"后台运行出错: {e}"

def optimize_script_internal_async(task_id, project_name, feedback_text, video_path):
    """
    后台多轮对话反馈与微调重剪异步处理器
    """
    from utils.gemini_helper import save_cover_prompts_txt, save_social_prompts_txt, save_chat_history
    
    with tasks_lock:
        active_tasks[task_id]["status"] = "running"
        active_tasks[task_id]["progress"] = 10
        active_tasks[task_id]["log"] = "正在调起 AI 导演大模型优化剧本..."

    drafts_root = get_drafts_root()
    project_dir = os.path.join(drafts_root, project_name)
    if not os.path.exists(project_dir):
        with tasks_lock:
            active_tasks[task_id]["status"] = "failed"
            active_tasks[task_id]["error"] = f"项目目录不存在: {project_dir}"
        return

    config_data = load_config()

    try:
        # 1. 实例化 AI 会话连接
        api_key = os.environ.get("GEMINI_API_KEY", "").strip() or config_data.get("gemini", {}).get("api_key", "").strip()
        if not api_key:
            raise ValueError("未检测到已配置的 API Key，无法与 AI 导演对话。")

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

        # 2. 发送反馈 Prompt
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

        # 写入修改后的 script.txt 剧本控制文件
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

        # 4. 判断并拼接成品视频
        resolved_video_path = video_path
        if not resolved_video_path:
            assets_dir = os.path.join(project_dir, "assets")
            if os.path.exists(assets_dir):
                for item in os.listdir(assets_dir):
                    if item.lower().endswith(".mp4"):
                        resolved_video_path = os.path.join(assets_dir, item)
                        break

        if not resolved_video_path or not os.path.exists(resolved_video_path):
            with tasks_lock:
                active_tasks[task_id]["status"] = "completed"
                active_tasks[task_id]["progress"] = 100
                active_tasks[task_id]["log"] = f"剧本优化重写已写入。由于未找到视频资产，跳过自动拼接渲染。\n剧本: {script_path}"
            return

        # 执行主路径的 main.py/main.exe 进行重剪
        main_script = os.path.join(parent_dir, "main.py")
        if getattr(sys, 'frozen', False):
            exe_dir = os.path.dirname(sys.executable)
            main_path = os.path.join(exe_dir, "main.exe")
            cmd = [main_path, "--video", resolved_video_path, "--script", script_path, "--project-name", project_name]
        else:
            cmd = [sys.executable, main_script, "--video", resolved_video_path, "--script", script_path, "--project-name", project_name]

        with tasks_lock:
            active_tasks[task_id]["progress"] = 30
            active_tasks[task_id]["log"] = "剧本微调生成完毕，正在启动本地重剪引擎..."

        log_file_path = os.path.join(project_dir, f"optimize_compile_{task_id}.log")
        run_task_in_background(task_id, cmd, project_dir, log_file_path)

    except Exception as e:
        with tasks_lock:
            active_tasks[task_id]["status"] = "failed"
            active_tasks[task_id]["error"] = str(e)
            active_tasks[task_id]["log"] = f"改写会话及合成失败: {e}"

def run_mcp_server():
    """
    非阻塞多线程 JSON-RPC 2.0 服务器循环
    """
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
                        "capabilities": { "tools": {} },
                        "serverInfo": { "name": "ai-video-editor-async", "version": "2.2.0" }
                    }
                }
                send_response(res)

            elif method == "tools/list":
                # 全功能参数 Schema 定义
                tool_properties = {
                    "video_path": { "type": "string", "description": "视频绝对路径" },
                    "project_name": { "type": "string", "description": "项目工程名" },
                    "video_mode": { "type": "string", "enum": ["long", "short"], "description": "剪辑模式，short为竖屏快剪" },
                    "aspect_ratio": { "type": "string", "enum": ["16:9", "9:16"], "description": "画面比例" },
                    "layout_style": { "type": "string", "enum": ["fit_blur", "fill", "fit_black"], "description": "填充样式" },
                    "smart_trim": { "type": "string", "enum": ["true", "false"], "description": "是否智能裁剪废片" },
                    "smart_trim_duration": { "type": "number", "description": "智能裁剪静止时长阈值" },
                    "smart_trim_threshold": { "type": "number", "description": "智能裁剪画面像素阀值" },
                    "progress_bar_enabled": { "type": "string", "enum": ["true", "false"], "description": "是否添加绿幕进度条" },
                    "progress_bar_type": { "type": "string", "enum": ["chapter", "classic"] },
                    "progress_bar_pos": { "type": "string", "enum": ["top", "bottom"] },
                    "voice_cloning_enabled": { "type": "string", "enum": ["true", "false"] },
                    "voice_cloning_provider": { "type": "string" },
                    "voice_cloning_key": { "type": "string" },
                    "voice_cloning_id": { "type": "string" },
                    "voice_cloning_ref": { "type": "string" },
                    "subtitle_style": { "type": "string", "enum": ["stroke", "capsule", "classic"] },
                    "subtitle_font_size": { "type": "integer" }
                }

                res = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {
                                "name": "analyze_video",
                                "description": "分析视频，提取运动关键帧生成首版大纲。返回 Task ID，支持后台异步生成。",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": tool_properties,
                                    "required": ["video_path", "project_name"]
                                }
                            },
                            {
                                "name": "compile_video",
                                "description": "一键音画对齐、配音克隆合成视频并导出草稿。返回 Task ID，后台异步渲染运行。",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        **tool_properties,
                                        "script_path": { "type": "string", "description": "script.txt 路径" },
                                        "bgm_path": { "type": "string" }
                                    },
                                    "required": ["video_path", "script_path", "project_name"]
                                }
                            },
                            {
                                "name": "optimize_video_script",
                                "description": "已生成视频的二次对话修改。返回 Task ID，后台异步完成重剪。",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "project_name": { "type": "string" },
                                        "feedback": { "type": "string" },
                                        "video_path": { "type": "string" }
                                    },
                                    "required": ["project_name", "feedback"]
                                }
                            },
                            {
                                "name": "check_task_status",
                                "description": "获取后台异步任务的最新状态、进度值与最近的进程控制台日志。",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "task_id": { "type": "string", "description": "之前工具调用返回的 task_id" }
                                    },
                                    "required": ["task_id"]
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
                    task_id = f"task_{uuid.uuid4().hex[:12]}"
                    video_path = arguments.get("video_path")
                    proj_name = arguments.get("project_name")

                    # 构建运行 main.py 的命令行参数
                    main_script = os.path.join(parent_dir, "main.py")
                    if getattr(sys, 'frozen', False):
                        exe_dir = os.path.dirname(sys.executable)
                        main_path = os.path.join(exe_dir, "main.exe")
                        cmd = [main_path, "--video", video_path, "--project-name", proj_name]
                    else:
                        cmd = [sys.executable, main_script, "--video", video_path, "--project-name", proj_name]

                    if tool_name == "analyze_video":
                        cmd.append("--only-keyframes")
                    else:
                        script_path = arguments.get("script_path")
                        cmd.extend(["--script", script_path])

                    # 参数全映射追加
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

                    # 创建任务记录并在后台派发线程
                    drafts_root = get_drafts_root()
                    project_dir = os.path.join(drafts_root, proj_name)
                    os.makedirs(project_dir, exist_ok=True)
                    log_file_path = os.path.join(project_dir, f"{tool_name}_{task_id}.log")

                    with tasks_lock:
                        active_tasks[task_id] = {
                            "status": "queued",
                            "progress": 0,
                            "log": "等待后台分配执行资源...",
                            "result": None,
                            "error": None
                        }

                    t = threading.Thread(target=run_task_in_background, args=(task_id, cmd, project_dir, log_file_path))
                    t.daemon = True
                    t.start()

                    res = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{
                                "type": "text",
                                "text": json.dumps({
                                    "status": "queued",
                                    "task_id": task_id,
                                    "message": f"任务已在后台成功排队！由于剪辑耗时较长，请通过定时调用 check_task_status 轮询 task_id='{task_id}' 获取进度直到状态变为 completed。"
                                }, ensure_ascii=False)
                            }],
                            "isError": False
                        }
                    }
                    send_response(res)

                elif tool_name == "optimize_video_script":
                    task_id = f"task_{uuid.uuid4().hex[:12]}"
                    proj_name = arguments.get("project_name")
                    feedback = arguments.get("feedback")
                    video_path = arguments.get("video_path", "")

                    with tasks_lock:
                        active_tasks[task_id] = {
                            "status": "queued",
                            "progress": 0,
                            "log": "等待导演大模型分配线程...",
                            "result": None,
                            "error": None
                        }

                    t = threading.Thread(target=optimize_script_internal_async, args=(task_id, proj_name, feedback, video_path))
                    t.daemon = True
                    t.start()

                    res = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{
                                "type": "text",
                                "text": json.dumps({
                                    "status": "queued",
                                    "task_id": task_id,
                                    "message": f"二次微调优化任务已成功在后台排队！请通过定时调用 check_task_status 轮询 task_id='{task_id}'。"
                                }, ensure_ascii=False)
                            }],
                            "isError": False
                        }
                    }
                    send_response(res)

                elif tool_name == "check_task_status":
                    task_id = arguments.get("task_id")
                    with tasks_lock:
                        task_info = active_tasks.get(task_id)
                        
                    if not task_info:
                        res = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "content": [{
                                    "type": "text",
                                    "text": json.dumps({ "status": "not_found", "error": f"未找到指定的 task_id: {task_id}" }, ensure_ascii=False)
                                }],
                                "isError": True
                            }
                        }
                    else:
                        res = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "content": [{
                                    "type": "text",
                                    "text": json.dumps(task_info, ensure_ascii=False)
                                }],
                                "isError": task_info.get("status") == "failed"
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

if __name__ == "__main__":
    run_mcp_server()
