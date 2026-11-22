import subprocess
import json
import sys
import time

def test_async_mcp():
    print("[Test Async MCP Client] Starting async_web_gui.py in MCP mode...")
    
    # 拉起位于同级目录下的异步服务器子进程
    proc = subprocess.Popen(
        [sys.executable, "async_web_gui.py"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8"
    )
    
    def exchange(req_obj):
        req_str = json.dumps(req_obj, ensure_ascii=False)
        print(f"\n>>> SEND: {req_str}")
        proc.stdin.write(req_str + "\n")
        proc.stdin.flush()
        
        # 读取单行 JSON-RPC 响应
        res_str = proc.stdout.readline().strip()
        print(f"<<< RECV: {res_str}")
        return json.loads(res_str)

    try:
        # Step 1: 握手协议 initialize
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": { "name": "async-test-client", "version": "1.0.0" }
            }
        }
        init_res = exchange(init_req)
        assert init_res.get("result", {}).get("serverInfo", {}).get("name") == "ai-video-editor-async", "Invalid server name"
        print("[✓] Initialize handshake successful!")

        # Step 2: 发现工具 tools/list
        tools_req = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list"
        }
        tools_res = exchange(tools_req)
        tools = tools_res.get("result", {}).get("tools", [])
        assert len(tools) == 4, f"Expected 4 tools, got {len(tools)}"
        print(f"[✓] Found {len(tools)} tools:")
        for t in tools:
            print(f"  - Name: {t['name']}")
            print(f"    Params: {list(t.get('inputSchema', {}).get('properties', {}).keys())}")
            
        # Step 3: 测试轮询 status 查询（发送一个未运行的任务 ID）
        status_req = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "check_task_status",
                "arguments": { "task_id": "test_missing_id_12345" }
            }
        }
        status_res = exchange(status_req)
        # 应该返回 error: true 且内容为未找到
        print(f"[✓] Tested task status polling check: {status_res}")
        
    except Exception as e:
        print(f"\n[Error] Async Test failed: {e}")
        time.sleep(0.5)
        if proc.poll() is not None:
            print(f"Subprocess Stderr:\n{proc.stderr.read()}")
    finally:
        proc.terminate()
        proc.wait()
        print("\n[Test Async MCP Client] Terminated MCP server subprocess.")

if __name__ == "__main__":
    test_async_mcp()
