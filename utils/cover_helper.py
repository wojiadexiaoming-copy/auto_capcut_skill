import os
import json
import io
import time
from PIL import Image
from google import genai
from google.genai import types

def generate_covers_async(project_dir, config, force=False):
    """
    异步/多线程生图主入口，由 main.py 启动。
    """
    print("\n[Cover Generator] 封面生图线程已启动...")
    
    if force:
        print("[Cover Generator] 检测到启用强制覆盖模式，正在清理项目目录下的旧封面图片...")
        try:
            for item in os.listdir(project_dir):
                if item.startswith("cover_") and item.endswith(".png"):
                    item_path = os.path.join(project_dir, item)
                    try:
                        os.remove(item_path)
                        print(f"  - 已删除旧封面: {item}")
                    except Exception as e_del:
                        print(f"  - 删除旧封面失败: {item}, 错误: {e_del}")
        except Exception as e_ls:
            print(f"[Cover Generator] 清理旧封面目录列表出错: {e_ls}")
    
    # 1. 检查配置与提示词文件是否存在
    cover_cfg = config.get("cover", {})
    if not cover_cfg.get("enabled", True):
        print("[Cover Generator] 封面生成已被禁用。")
        return
        
    prompts_path = os.path.join(project_dir, "cover_prompts.json")
    if not os.path.exists(prompts_path):
        print(f"[Cover Generator] [警告] 找不到提示词文件 '{prompts_path}'，封面生成退出。")
        return
        
    try:
        with open(prompts_path, "r", encoding="utf-8") as f:
            cover_prompts = json.load(f)
    except Exception as e:
        print(f"[Cover Generator] [错误] 无法读取提示词文件: {e}")
        return

    # 2. 获取 API 密钥与 Provider
    provider = cover_cfg.get("provider", "gemini").lower()
    
    # 获取生图专用 key，兜底使用全局 key
    api_key = cover_cfg.get("api_key", "").strip()
    if not api_key:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        api_key = config.get("gemini", {}).get("api_key", "").strip()
        
    if not api_key:
        print("[Cover Generator] [警告] 未配置 API Key，封面图生成直接降级（仅保留提示词文本）。")
        return

    aspect_ratios = cover_cfg.get("aspect_ratios", ["16:9", "3:4"])

    # ---------------- Agnes API HTTP 方式 ----------------
    if provider == "agnes" or api_key.startswith("sk-"):
        print("[Cover Generator] 检测到使用 Agnes 免费生图接口...")
        endpoint = cover_cfg.get("endpoint", "https://apihub.agnes-ai.com/v1/images/generations")
        model_name = cover_cfg.get("model", "agnes-image-2.1-flash")
        
        # 尺寸映射
        size_mappings = {
            "16:9": "1024x576",
            "3:4": "768x1024",
            "1:1": "1024x1024"
        }
        
        import requests
        
        # 遍历 3 套提示词版本
        for version_key, prompt_text in cover_prompts.items():
            if not prompt_text:
                continue
                
            print(f"\n[Cover Generator] 开始处理 [{version_key}] 的封面图片...")
            
            for aspect_ratio in aspect_ratios:
                aspect_ratio_str = str(aspect_ratio)
                safe_ratio_name = aspect_ratio_str.replace(":", "x")
                output_filename = f"cover_{version_key}_{safe_ratio_name}.png"
                output_path = os.path.join(project_dir, output_filename)
                
                if os.path.exists(output_path):
                    print(f"  - [{aspect_ratio_str}] 封面已存在，跳过: {output_filename}")
                    continue
                
                # 转换比例为符合 API 要求的像素尺寸
                api_size = size_mappings.get(aspect_ratio_str, "1024x768")
                
                headers = {
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                }
                payload = {
                    "model": model_name,
                    "prompt": prompt_text,
                    "size": api_size,
                    "extra_body": {
                        "response_format": "url"
                    }
                }
                
                success = False
                # 网络抖动与 10054 重试循环 (5次)
                for attempt in range(1, 6):
                    print(f"  - 尝试生成 {aspect_ratio_str} ({api_size}) 封面 (第 {attempt}/5 次)...")
                    try:
                        response = requests.post(endpoint, headers=headers, json=payload, timeout=90)
                        if response.status_code == 200:
                            res_json = response.json()
                            if 'data' in res_json and len(res_json['data']) > 0:
                                img_url = res_json['data'][0].get('url')
                                if img_url:
                                    # 下载图片并保存
                                    img_res = requests.get(img_url, timeout=60)
                                    if img_res.status_code == 200:
                                        image = Image.open(io.BytesIO(img_res.content))
                                        image.save(output_path)
                                        print(f"     [成功] 封面图片已成功保存: {output_filename}")
                                        success = True
                                        break
                                    else:
                                        print(f"    [警告] 下载图片失败，状态码: {img_res.status_code}")
                            else:
                                print(f"    [警告] API 返回数据格式不符合预期: {res_json}")
                        else:
                            print(f"    [警告] API 请求失败，状态码: {response.status_code}, 错误信息: {response.text}")
                    except Exception as e_call:
                        print(f"    [警告] 接口调用网络异常 (Connection Reset / Timeout): {e_call}")
                    
                    # 抖动间隔
                    time.sleep(2)
                
                if not success:
                    print(f"   [警告] 该尺寸 [{aspect_ratio_str}] 经过 5 次重试全部生成失败！已降级仅保留提示词。")
        
        print("\n[Cover Generator] 封面生图线程（Agnes 引擎）执行结束。")
        return

    # ---------------- Google GenAI SDK 方式 ----------------
    else:
        try:
            client = genai.Client(api_key=api_key)
        except Exception as e_client:
            print(f"[Cover Generator] [错误] 初始化 GenAI 客户端失败: {e_client}")
            return

        # 3. 链式降级模型列表 (按照品质从高到低排序)
        models_chain = [
            "imagen-4.0-ultra-generate-001",
            "imagen-4.0-generate-001",
            "imagen-4.0-fast-generate-001"
        ]

        # 4. 遍历 3 套提示词版本
        for version_key, prompt_text in cover_prompts.items():
            if not prompt_text:
                continue
                
            print(f"\n[Cover Generator] 开始处理 [{version_key}] 的封面图片...")
            
            # 遍历要求的尺寸比例
            for aspect_ratio in aspect_ratios:
                # 兼容非字符串（如 YAML 解析出的 base-60 整数）
                aspect_ratio_str = str(aspect_ratio)
                # 格式化文件名，如 cover_version_1_16x9.png
                safe_ratio_name = aspect_ratio_str.replace(":", "x")
                output_filename = f"cover_{version_key}_{safe_ratio_name}.png"
                output_path = os.path.join(project_dir, output_filename)
                
                # 如果本地已有该封面，跳过生成（防止重复收费与限制）
                if os.path.exists(output_path):
                    print(f"  - [{aspect_ratio_str}] 封面已存在，跳过: {output_filename}")
                    continue

                success = False
                # 链式重试模型
                for model_name in models_chain:
                    print(f"  - 尝试使用模型 [{model_name}] 生成 {aspect_ratio_str} 封面...")
                    try:
                        # 使用 google-genai SDK 统一的 generate_images 接口
                        response = client.models.generate_images(
                            model=model_name,
                            prompt=prompt_text,
                            config=types.GenerateImagesConfig(
                                number_of_images=1,
                                aspect_ratio=aspect_ratio_str,
                                output_mime_type="image/png"
                            )
                        )
                        
                        if response.generated_images:
                            generated_image = response.generated_images[0]
                            img_bytes = generated_image.image.image_bytes
                            image = Image.open(io.BytesIO(img_bytes))
                            image.save(output_path)
                            print(f"     [成功] 封面图片已保存: {output_filename}")
                            success = True
                            break # 生成成功，跳出当前尺寸的降级模型循环
                        else:
                            print("    [警告] 返回包中没有包含生成的图像数据。")
                    except Exception as e_call:
                        err_msg = str(e_call)
                        if "only available on paid plans" in err_msg or "billing" in err_msg.lower():
                            print(f"    [降级] 触发免费 API 限制 (仅限付费计划): {model_name}")
                        else:
                            print(f"    [重试] 模型 {model_name} 请求出错: {e_call}")
                        # 请求之间稍作间隔，防止请求过频
                        time.sleep(1)
                
                if not success:
                    print(f"   [警告] 该尺寸 [{aspect_ratio_str}] 在所有 3 个生图模型上均请求失败！降级为仅保留文本提示词。")

        print("\n[Cover Generator] 封面生图线程执行结束。")
