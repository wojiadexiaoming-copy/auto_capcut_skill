import os
import sqlite3
import pyJianYingDraft as draft
from pyJianYingDraft.metadata.effect_meta import TransitionMeta, EffectMeta

class CustomTransition:
    """
    包装自定义的转场元数据，使其在结构上与 TransitionType 的成员完全兼容。
    """
    def __init__(self, name, resource_id, effect_id, default_duration=1.0, is_overlap=True):
        self.value = TransitionMeta(
            name=name,
            is_vip=False,
            resource_id=str(resource_id),
            effect_id=str(effect_id),
            md5="",
            default_duration=float(default_duration),
            is_overlap=bool(is_overlap)
        )

class CustomEffect:
    """
    包装自定义的特效元数据，使其在结构上与 VideoSceneEffectType 的成员完全兼容。
    """
    def __init__(self, name, resource_id, effect_id):
        self.value = EffectMeta(
            name=name,
            is_vip=False,
            resource_id=str(resource_id),
            effect_id=str(effect_id),
            md5="",
            params=[]
        )

def _query_db_with_guess(db_path, name):
    """
    动态检测 SQLite 数据库表结构，自适应模糊查找包含对应名称的特效/转场 ID。
    """
    if not os.path.exists(db_path):
        return None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # 1. 查找所有表
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = [t[0] for t in cursor.fetchall()]
        
        for table in tables:
            try:
                # 2. 检查列名
                cursor.execute(f"PRAGMA table_info({table});")
                cols = [c[1] for c in cursor.fetchall()]
                
                # 必须包含名字相关字段以及 ID 相关字段
                name_col = next((c for c in cols if c in ["name", "title", "name_cn", "effect_title", "show_name"]), None)
                effect_col = next((c for c in cols if c in ["effect_id", "effectId"]), None)
                resource_col = next((c for c in cols if c in ["resource_id", "resourceId"]), None)
                
                if name_col and (effect_col or resource_col):
                    # 优先选择可用的字段进行查询
                    eff_field = effect_col if effect_col else resource_col
                    res_field = resource_col if resource_col else effect_col
                    
                    query = f"SELECT {eff_field}, {res_field}, {name_col} FROM {table} WHERE {name_col} LIKE ?"
                    cursor.execute(query, (f"%{name}%",))
                    rows = cursor.fetchall()
                    if rows:
                        eff_val, res_val, matched_name = rows[0]
                        conn.close()
                        return {
                            "effect_id": str(eff_val),
                            "resource_id": str(res_val),
                            "name": matched_name
                        }
            except Exception:
                continue
        conn.close()
    except Exception:
        pass
    return None

def query_sqlite_effect(name, db_path=None):
    """
    查找本地或自定义路径下的 SQLite 数据库匹配资源。
    """
    if db_path:
        return _query_db_with_guess(db_path, name)
        
    # 自动扫描本地默认的剪映/CapCut 数据库目录
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        possible_dirs = [
            os.path.join(local_appdata, "JianyingPro", "User Data"),
            os.path.join(local_appdata, "CapCut", "User Data"),
        ]
        for p_dir in possible_dirs:
            if os.path.exists(p_dir):
                for root, dirs, files in os.walk(p_dir):
                    for file in files:
                        if file.endswith(".db"):
                            db_file = os.path.join(root, file)
                            res = _query_db_with_guess(db_file, name)
                            if res:
                                print(f"[Resource Helper] 成功在本地 SQLite {os.path.basename(db_file)} 中匹配到资源: {name} -> ID: {res['effect_id']}")
                                return res
    return None

def resolve_transition(name, db_path=None):
    """
    解析转场名称，优先匹配库内置枚举，后模糊匹配 SQLite。
    """
    if not name:
        return None
        
    # 1. 尝试静态内置匹配
    try:
        trans = draft.TransitionType.from_name(name)
        if trans:
            return trans
    except Exception:
        pass
        
    # 2. 尝试本地 SQLite 查询
    db_res = query_sqlite_effect(name, db_path)
    if db_res:
        return CustomTransition(
            name=db_res["name"],
            resource_id=db_res["resource_id"],
            effect_id=db_res["effect_id"]
        )
        
    print(f"[Resource Helper] [警告] 未能识别转场: {name}")
    return None

def resolve_scene_effect(name, db_path=None):
    """
    解析画面特效名称，优先匹配库内置枚举，后模糊匹配 SQLite。
    """
    if not name:
        return None
        
    # 1. 尝试静态内置匹配
    try:
        eff = draft.VideoSceneEffectType.from_name(name)
        if eff:
            return eff
    except Exception:
        pass
        
    # 2. 尝试本地 SQLite 查询
    db_res = query_sqlite_effect(name, db_path)
    if db_res:
        return CustomEffect(
            name=db_res["name"],
            resource_id=db_res["resource_id"],
            effect_id=db_res["effect_id"]
        )
        
    print(f"[Resource Helper] [警告] 未能识别特效: {name}")
    return None
