import subprocess
import json
import sys
import time

def test_mcp_handshake():
    print("[Test MCP Client] Starting web_gui.py in --mcp-mode...")
    
    # Launch subprocess with stdin/stdout piped
    proc = subprocess.Popen(
        [sys.executable, "web_gui.py", "--mcp-mode"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8"
    )
    
    # Helper to send a request and read a single-line response
    def exchange(req_obj):
        req_str = json.dumps(req_obj, ensure_ascii=False)
        print(f"\n>>> SEND: {req_str}")
        proc.stdin.write(req_str + "\n")
        proc.stdin.flush()
        
        # Read response line
        res_str = proc.stdout.readline().strip()
        print(f"<<< RECV: {res_str}")
        return json.loads(res_str)

    try:
        # Step 1: Send 'initialize'
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": { "name": "test-client", "version": "1.0.0" }
            }
        }
        init_res = exchange(init_req)
        assert init_res.get("result", {}).get("serverInfo", {}).get("name") == "ai-video-editor", "Invalid serverInfo name"
        print("[✓] Initialize handshake successful!")

        # Step 2: Send 'tools/list'
        tools_req = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list"
        }
        tools_res = exchange(tools_req)
        tools = tools_res.get("result", {}).get("tools", [])
        assert len(tools) == 3, f"Expected 3 tools, got {len(tools)}"
        print(f"[✓] Tools discovered successfully! Found {len(tools)} tools:")
        for t in tools:
            print(f"  - Name: {t['name']}")
            print(f"    Description: {t['description']}")
            print(f"    Parameters: {list(t.get('inputSchema', {}).get('properties', {}).keys())}")
        
    except Exception as e:
        print(f"\n[Error] Test failed: {e}")
        # Print stderr if process crashed
        time.sleep(0.5)
        if proc.poll() is not None:
            stderr_out = proc.stderr.read()
            print(f"Subprocess Stderr:\n{stderr_out}")
    finally:
        # Terminate process
        proc.terminate()
        proc.wait()
        print("\n[Test MCP Client] Terminated MCP server subprocess.")

if __name__ == "__main__":
    test_mcp_handshake()
