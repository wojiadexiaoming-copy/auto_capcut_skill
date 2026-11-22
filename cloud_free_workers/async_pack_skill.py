import os
import zipfile

def pack_skill_async():
    zip_filename = "auto_video_editor_async_skill.zip"
    print(f"[Async Pack Skill] Starting to build clean async package '{zip_filename}'...")
    
    # 递归查找的上一级根路径
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(parent_dir)

    # 需要包含的单文件列表
    included_files = [
        "main.py",
        "web_gui.py",
        "requirements.txt",
        "SKILL.md",
        "README.md",
        "LICENSE",
        "config.template.yaml",
        "pack_skill.py",
        "build_exe.bat",
        "setup.iss",
        "AGENT_SHARING_GUIDE.md",
        "agent_integration_article.html",
        "cloudflare_worker_proxy.md",
        "git_sync_async.bat"
    ]
    
    # 需要递归打包的文件夹列表
    included_dirs = [
        "utils",
        "templates",
        "cloud_free_workers"  # 包含本异步中转包
    ]
    
    excluded_extensions = [".pyc", ".pyo", ".log", ".tmp"]
    excluded_dirs = ["__pycache__"]
    
    try:
        with zipfile.ZipFile(zip_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
            # 1. 写入单文件
            for file in included_files:
                if os.path.exists(file):
                    zipf.write(file)
                    print(f"  + Added file: {file}")
                else:
                    print(f"  [Warning] Missing file: {file}")
                    
            # 2. 递归写入子目录
            for folder in included_dirs:
                if os.path.exists(folder):
                    for root, dirs, files in os.walk(folder):
                        dirs[:] = [d for d in dirs if d not in excluded_dirs]
                        for file in files:
                            if any(file.endswith(ext) for ext in excluded_extensions):
                                continue
                            file_path = os.path.join(root, file)
                            archive_name = os.path.relpath(file_path, os.getcwd())
                            zipf.write(file_path, archive_name)
                            print(f"  + Added file: {archive_name}")
                            
        print(f"\n[✓] Async Skill package built successfully: {os.path.abspath(zip_filename)}")
        print(f"    File size: {os.path.getsize(zip_filename) / 1024:.2f} KB")
        return True
    except Exception as e:
        print(f"[Error] Failed to pack async skill: {e}")
        return False

if __name__ == "__main__":
    pack_skill_async()
