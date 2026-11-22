import os
import zipfile

def pack_skill():
    zip_filename = "auto_video_editor_skill.zip"
    print(f"[Pack Skill] Starting to build clean source package '{zip_filename}'...")
    
    # Files and folders to strictly include in the ZIP package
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
        "cloudflare_worker_proxy.md"
    ]
    
    included_dirs = [
        "utils",
        "templates"
    ]
    
    # Exclude list to make sure no cache or keys sneak in
    excluded_extensions = [".pyc", ".pyo", ".log", ".tmp"]
    excluded_dirs = ["__pycache__"]
    
    try:
        with zipfile.ZipFile(zip_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
            # 1. Pack individual files
            for file in included_files:
                if os.path.exists(file):
                    zipf.write(file)
                    print(f"  + Added file: {file}")
                else:
                    print(f"  [Warning] Missing file: {file}")
                    
            # 2. Pack designated directories recursively
            for folder in included_dirs:
                if os.path.exists(folder):
                    for root, dirs, files in os.walk(folder):
                        # Filter out excluded directories
                        dirs[:] = [d for d in dirs if d not in excluded_dirs]
                        
                        for file in files:
                            if any(file.endswith(ext) for ext in excluded_extensions):
                                continue
                            file_path = os.path.join(root, file)
                            archive_name = os.path.relpath(file_path, os.getcwd())
                            zipf.write(file_path, archive_name)
                            print(f"  + Added file: {archive_name}")
                            
        print(f"\n[✓] Skill package built successfully: {os.path.abspath(zip_filename)}")
        print(f"    File size: {os.path.getsize(zip_filename) / 1024:.2f} KB")
        return True
    except Exception as e:
        print(f"[Error] Failed to pack skill: {e}")
        return False

if __name__ == "__main__":
    pack_skill()
