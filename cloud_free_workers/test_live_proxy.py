import urllib.request
import urllib.error
import json
import os
import yaml

def load_local_key():
    # 尝试从父目录加载 config.yaml 里面的真实 API Key
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    config_path = os.path.join(parent_dir, "config.yaml")
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f)
                return config.get("gemini", {}).get("api_key", "").strip()
        except Exception:
            pass
    return None

def test_proxy():
    print("[Proxy Test] 正在测试您的 CF 自定义域名代理中转...")
    proxy_host = "https://autovideos.inodetree.com"
    
    api_key = load_local_key()
    if not api_key:
        print("[!] 未在本地 config.yaml 中找到有效的 gemini.api_key。")
        # 提示用户手动输入测试
        api_key = input("请输入您的 Gemini API Key 进行测试: ").strip()
        
    if not api_key:
        print("[-] 未提供 API Key，测试取消。")
        return

    # 拼接请求 Google Gemini 模型列表的 API
    test_url = f"{proxy_host}/v1beta/models?key={api_key}"
    print(f"[Proxy Test] 正在发起请求: {proxy_host}/v1beta/models")
    try:
        req = urllib.request.Request(test_url, method="GET")
        req.add_header('User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36')
        with urllib.request.urlopen(req, timeout=10) as response:
            status = response.status
            body = response.read().decode("utf-8")
            
            if status == 200:
                data = json.loads(body)
                models = [m.get("name") for m in data.get("models", [])]
                print("\n[✓] 恭喜！代理测试成功！您的 Worker 中转工作完美！")
                print(f"[✓] 成功通过中转节点获取到 Gemini 支持的模型列表（共 {len(models)} 个）：")
                for m in models[:5]:
                    print(f"  - {m}")
                if len(models) > 5:
                    print("  - ...")
            else:
                print(f"[-] 收到异常响应码: {status}")
                
    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8")
        print(f"\n[-] 请求失败，响应码: {e.code}")
        print(f"[-] 错误回显: {error_body}")
        print("[-] 提示: 请检查您的 API Key 是否有效，或检查 Cloudflare 侧的解析阻断。")
    except Exception as e:
        print(f"\n[-] 发生网络错误: {e}")

if __name__ == "__main__":
    test_proxy()
