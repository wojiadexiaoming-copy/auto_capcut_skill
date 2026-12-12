# -*- coding: utf-8 -*-
"""
存储抽象层 —— 把「素材从哪来、成片到哪去」抽象成统一接口
========================================================
业务流程（用户视角）：
    用户/门店  --上传-->  云存储 incoming  --(本服务)下载-->  本地
    本地混剪  --(本服务)上传-->  云存储 outgoing  --用户-->  下载成片

本文件提供两种后端：
  · LocalStorageBackend : 用本地两个目录模拟云存储（本地测试用，零配置）
  · DCloudStorageBackend: DCloud/uniCloud 云存储的【接口占位】，方法里标了 TODO，
                          按 云存储接口说明.md 填上即可上线，不用改其它任何代码。

统一接口（Backend 必须实现）：
  list_incoming()            -> [{key,name,size,mtime}, ...]   待混剪的素材列表
  download(key, local_path)  -> local_path                    云 -> 本地
  upload(local_path, key)    -> url                           本地 -> 云，返回可访问 URL
  get_url(key)               -> url                           取某个对象的访问 URL
"""
import os
import shutil
import time
from abc import ABC, abstractmethod

BASE = os.path.dirname(os.path.abspath(__file__))


def _abs(p):
    return p if os.path.isabs(p) else os.path.join(BASE, p)


class StorageBackend(ABC):
    """存储后端抽象基类。换云厂商只需新写一个子类，业务代码不用动。"""

    @abstractmethod
    def list_incoming(self):
        """列出 incoming 前缀下、等待混剪的素材文件。"""

    @abstractmethod
    def download(self, key, local_path):
        """把云端对象 key 下载到本地 local_path，返回本地路径。"""

    @abstractmethod
    def upload(self, local_path, key):
        """把本地文件上传到云端 key，返回可访问 URL。"""

    @abstractmethod
    def get_url(self, key):
        """返回云端对象 key 的访问 URL（可能是临时签名 URL）。"""


class LocalStorageBackend(StorageBackend):
    """
    本地模拟后端：把两个本地目录当成「云存储」。
    incoming_dir = 用户投放素材的目录（相当于云端 incoming 前缀）
    outgoing_dir = 成片回收目录（相当于云端 outgoing 前缀）
    任务完成后成片拷到 outgoing_dir，前端通过 /files/outgoing/... 访问。
    """
    VIDEO_EXT = (".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm")

    def __init__(self, cfg):
        self.incoming = _abs(cfg.get("incoming_dir", "storage/incoming"))
        self.outgoing = _abs(cfg.get("outgoing_dir", "storage/outgoing"))
        os.makedirs(self.incoming, exist_ok=True)
        os.makedirs(self.outgoing, exist_ok=True)

    def list_incoming(self):
        items = []
        for name in sorted(os.listdir(self.incoming)):
            p = os.path.join(self.incoming, name)
            if not os.path.isfile(p):
                continue
            if not name.lower().endswith(self.VIDEO_EXT):
                continue
            st = os.stat(p)
            items.append({
                "key": name,
                "name": name,
                "size": st.st_size,
                "mtime": int(st.st_mtime),
            })
        return items

    def download(self, key, local_path):
        # 防目录穿越：key 只能是一段文件名
        safe = os.path.basename(key)
        src = os.path.join(self.incoming, safe)
        if not os.path.exists(src):
            raise FileNotFoundError(f"素材不存在: {safe}")
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        shutil.copyfile(src, local_path)
        return local_path

    def upload(self, local_path, key):
        safe = os.path.basename(key)
        dst = os.path.join(self.outgoing, safe)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(local_path, dst)
        # 返回相对 URL 路径，server 会拼成完整可访问地址
        return "/files/outgoing/" + safe

    def get_url(self, key):
        return "/files/outgoing/" + os.path.basename(key)


class DCloudStorageBackend(StorageBackend):
    """
    DCloud / uniCloud 云存储【接口占位实现】。

    ⚠️ 当前为占位：所有方法抛出 NotImplementedError，提示你按 云存储接口说明.md 填充。
    之所以留成占位而不是瞎写，是因为 DCloud 云存储的写入通常走「云函数」而非公开
    直连 SDK，具体鉴权（client_secret / uniCloud admin SDK / URL 化云函数）取决于你的
    云厂商（阿里云 / 腾讯云）和开通方式，写错反而不利于上线。

    你需要填的地方已用 TODO 标出，共 4 个方法 + 1 个鉴权辅助。填完后：
      1) 打开 config.json，把 storage.backend 改成 "dcloud"
      2) 填好 storage.dcloud 的 space_id / client_secret / provider / 前缀
      3) 重启服务即可，其余业务代码零改动
    """

    def __init__(self, cfg):
        self.space_id = cfg.get("space_id", "")
        self.client_secret = cfg.get("client_secret", "")
        self.provider = cfg.get("provider", "alicloud")
        self.incoming_prefix = cfg.get("incoming_prefix", "mix/incoming/")
        self.outgoing_prefix = cfg.get("outgoing_prefix", "mix/results/")
        self._token_cache = {"token": None, "expire": 0}

    # -------- TODO: 鉴权（按你的云厂商实现）--------
    def _auth_token(self):
        """TODO: 获取云存储/云函数访问凭据。
        DCloud 常见做法二选一：
          A) uniCloud admin SDK：用 space_id + client_secret 换取 access_token
          B) 云函数 URL 化：调用一个你写的『URL 化云函数』，用它中转云存储读写，
             本服务带一个自定义 header（如 X-Cloud-Token）鉴权即可。
        返回 token 字符串，供下面各方法使用。
        """
        raise NotImplementedError(
            "[DCloud] 请实现 _auth_token()：用 space_id/client_secret 换取访问凭据，"
            "详见 云存储接口说明.md 第 2 节")

    # -------- TODO: 列出待处理素材 --------
    def list_incoming(self):
        """TODO: 列出 incoming_prefix 下的素材。
        伪代码（uniCloud admin SDK 风格，按实际 SDK 调整）：
            token = self._auth_token()
            files = cloud.getFileList(prefix=self.incoming_prefix, token=token)
            return [{"key": f["key"], "name": basename(f["key"]),
                     "size": f["size"], "mtime": f["updateTime"]} for f in files]
        """
        raise NotImplementedError(
            "[DCloud] 请实现 list_incoming()：列出 incoming_prefix 下待混剪的素材")

    # -------- TODO: 云 -> 本地 --------
    def download(self, key, local_path):
        """TODO: 从云存储下载 key 到本地 local_path。
        伪代码：
            token = self._auth_token()
            url = cloud.getTempFileURL(key, token)     # 拿临时下载链接
            # 用 requests/urllib 流式下载 url 到 local_path
        """
        raise NotImplementedError(
            f"[DCloud] 请实现 download()：下载 {key!r} 到 {local_path!r}")

    # -------- TODO: 本地 -> 云 --------
    def upload(self, local_path, key):
        """TODO: 上传本地成片到云端 outgoing_prefix + key，返回可访问 URL。
        伪代码：
            token = self._auth_token()
            remote = self.outgoing_prefix + basename(key)
            cloud.uploadFile(file=local_path, cloudPath=remote, token=token)
            return cloud.getTempFileURL(remote, token)
        """
        raise NotImplementedError(
            f"[DCloud] 请实现 upload()：上传 {local_path!r} 到云端")

    # -------- TODO: 取访问 URL --------
    def get_url(self, key):
        """TODO: 返回云端对象的可访问 URL（建议临时签名 URL，可带过期时间）。"""
        raise NotImplementedError("[DCloud] 请实现 get_url()：返回云端对象访问地址")


def build_backend(cfg):
    """按配置工厂出存储后端实例。"""
    name = cfg.get("backend", "local").lower()
    if name == "local":
        return LocalStorageBackend(cfg.get("local", {}))
    if name in ("dcloud", "unicloud"):
        return DCloudStorageBackend(cfg.get("dcloud", {}))
    raise ValueError(f"未知存储后端: {name}（可选 local / dcloud）")
