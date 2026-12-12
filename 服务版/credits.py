# -*- coding: utf-8 -*-
"""
按元计费系统 —— 终端用户充值余额，按「5 元/条」消费（Key 由服务方承担）
=====================================================================
计费规则：
  · 标价 price_per_clip = 5 元/条，提交任务按 count × 标价扣余额（失败全额退还）
  · 充值阶梯 recharge_tiers：充得越多送得越多
        到账余额 = 充值金额 pay × (1 + rate)
        等效单价 = 标价 ÷ (1 + rate)，最高档 rate=4 → 送 400% → 等效 1 元/条
  · 用户凭「用户码 user_code」识别（前端保存，无需账号密码）
  · 管理员用 admin_token：充值/冻结/查询用户
  · 数据落盘 logs/credits.json，重启不丢

对外接口（server.py 调用）：
  register(code, name)                       -> 用户 dict
  get(code)                                  -> 用户 dict 或 None
  match_tier(pay)                            -> (rate, label)  按充值额匹配赠送档
  check(code, cost)                          -> (是否够, 余额, 提示)
  deduct(code, cost, note)                   -> (是否成功, 余额, 提示)
  refund(code, cost, note)                   -> (是否成功, 余额)
  recharge(code, pay, admin_token)           -> (是否成功, 到账, 提示)  按阶梯算赠送
  recharge_exact(code, amount, admin_token)  -> 直接充值指定到账额（不按阶梯，测试用）
  set_active(code, active, admin_token)      -> 是否成功
  list_users(admin_token)                    -> 用户列表 或 None
"""
import os
import json
import time
import uuid
import threading

BASE = os.path.dirname(os.path.abspath(__file__))


def _load_cfg():
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def _money(x):
    """金额统一保留 2 位小数，避免浮点累加误差。"""
    return round(float(x), 2)


class CreditStore:
    def __init__(self):
        cfg = _load_cfg()
        self.cfg = cfg.get("credits", {})
        self.enabled = bool(self.cfg.get("enabled", False))
        self.price_per_clip = _money(self.cfg.get("price_per_clip", 5.0))
        self.register_gift = _money(self.cfg.get("register_gift", 0.0))
        self.currency = self.cfg.get("currency", "元")
        self.tiers = sorted(self.cfg.get("recharge_tiers", [{"min": 0, "rate": 0, "label": ""}]),
                            key=lambda t: t.get("min", 0), reverse=True)
        self.admin_token = self.cfg.get("admin_token", "")
        self.data_file = self.cfg.get("data_file", "logs/credits.json")
        if not os.path.isabs(self.data_file):
            self.data_file = os.path.join(BASE, self.data_file)
        os.makedirs(os.path.dirname(self.data_file), exist_ok=True)
        self.lock = threading.RLock()
        self.data = self._load()

    # ---------- 持久化 ----------
    def _load(self):
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"users": {}}

    def _save(self):
        with open(self.data_file, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)

    def _new_code(self):
        return "U" + uuid.uuid4().hex[:10]

    # ---------- 充值阶梯 ----------
    def match_tier(self, pay):
        """按充值金额匹配满足 min 的最高档，返回 (rate, label)。"""
        pay = _money(pay)
        for t in self.tiers:
            if pay >= _money(t.get("min", 0)):
                return float(t.get("rate", 0)), t.get("label", "")
        return 0.0, ""

    def tier_table(self):
        """给前端展示的阶梯表。"""
        return [{
            "min": _money(t.get("min", 0)),
            "rate": float(t.get("rate", 0)),
            "label": t.get("label", ""),
            "effective_price": _money(self.price_per_clip / (1 + float(t.get("rate", 0)))),
        } for t in sorted(self.tiers, key=lambda x: x.get("min", 0))]

    # ---------- 用户 ----------
    def register(self, code=None, name=""):
        with self.lock:
            code = (code or "").strip() or self._new_code()
            if code in self.data["users"]:
                return dict(self.data["users"][code])
            user = {
                "code": code,
                "name": name or ("用户" + code[-4:]),
                "balance": self.register_gift,
                "active": True,
                "created_at": int(time.time()),
                "total_paid": 0.0,      # 累计充值（用户实付，元）
                "total_bonus": 0.0,     # 累计赠送（元）
                "total_spent": 0.0,     # 累计消费（元）
                "history": [],
            }
            self.data["users"][code] = user
            self._save()
            return dict(user)

    def get(self, code):
        with self.lock:
            u = self.data["users"].get((code or "").strip())
            return dict(u) if u else None

    def _log(self, user, delta, note):
        user["history"].insert(0, {
            "ts": int(time.time()), "delta": _money(delta),
            "balance": _money(user["balance"]), "note": note or "",
        })
        user["history"] = user["history"][:50]

    # ---------- 余额校验/扣减/退还 ----------
    def check(self, code, cost):
        cost = _money(cost)
        with self.lock:
            u = self.data["users"].get((code or "").strip())
            if not u:
                return False, 0.0, "用户码不存在"
            if not u.get("active", True):
                return False, _money(u["balance"]), "用户已被冻结，请联系管理员"
            if _money(u["balance"]) < cost:
                return False, _money(u["balance"]), (f"余额不足：本次需 {cost:g} 元，"
                                                     f"当前 {_money(u['balance']):g} 元，请先充值")
            return True, _money(u["balance"]), None

    def deduct(self, code, cost, note=""):
        cost = _money(cost)
        with self.lock:
            u = self.data["users"].get((code or "").strip())
            if not u:
                return False, 0.0, "用户码不存在"
            if not u.get("active", True):
                return False, _money(u["balance"]), "用户已被冻结"
            if _money(u["balance"]) < cost:
                return False, _money(u["balance"]), (f"余额不足（需 {cost:g} 元，"
                                                     f"有 {_money(u['balance']):g} 元）")
            u["balance"] = _money(_money(u["balance"]) - cost)
            u["total_spent"] = _money(u.get("total_spent", 0) + cost)
            self._log(u, -cost, note)
            self._save()
            return True, _money(u["balance"]), None

    def refund(self, code, cost, note=""):
        cost = _money(cost)
        with self.lock:
            u = self.data["users"].get((code or "").strip())
            if not u:
                return False, 0.0
            u["balance"] = _money(_money(u["balance"]) + cost)
            u["total_spent"] = _money(max(0, u.get("total_spent", 0) - cost))
            self._log(u, cost, "任务失败退还：" + (note or ""))
            self._save()
            return True, _money(u["balance"])

    # ---------- 管理员充值 ----------
    def _is_admin(self, admin_token):
        return self.admin_token and admin_token == self.admin_token

    def recharge(self, code, pay, admin_token):
        """按充值阶梯充值：pay=用户实付金额，到账 = pay×(1+rate)。"""
        if not self._is_admin(admin_token):
            return False, 0.0, "管理员令牌无效"
        try:
            pay = _money(pay)
        except Exception:
            return False, 0.0, "充值金额必须是数字"
        if pay <= 0:
            return False, 0.0, "充值金额必须大于 0"
        rate, label = self.match_tier(pay)
        bonus = _money(pay * rate)
        credited = _money(pay + bonus)
        with self.lock:
            code = (code or "").strip()
            u = self.data["users"].get(code)
            if not u:
                u = self.register(code, "充值用户")
            u["balance"] = _money(u["balance"] + credited)
            u["total_paid"] = _money(u.get("total_paid", 0) + pay)
            u["total_bonus"] = _money(u.get("total_bonus", 0) + bonus)
            self._log(u, credited, f"充值{pay:g}元 送{bonus:g}元 [{label}]")
            self._save()
            msg = f"充值 {pay:g} 元，赠送 {bonus:g} 元，到账 {credited:g} 元"
            return True, _money(u["balance"]), msg

    def recharge_exact(self, code, amount, admin_token):
        """直接充值指定到账额（不按阶梯），供后台/测试精确控制。"""
        if not self._is_admin(admin_token):
            return False, 0.0, "管理员令牌无效"
        amount = _money(amount)
        if amount <= 0:
            return False, 0.0, "金额必须大于 0"
        with self.lock:
            code = (code or "").strip()
            u = self.data["users"].get(code)
            if not u:
                u = self.register(code, "充值用户")
            u["balance"] = _money(u["balance"] + amount)
            u["total_paid"] = _money(u.get("total_paid", 0) + amount)
            self._log(u, amount, "管理员直接充值")
            self._save()
            return True, _money(u["balance"]), None

    def set_active(self, code, active, admin_token):
        if not self._is_admin(admin_token):
            return False
        with self.lock:
            u = self.data["users"].get((code or "").strip())
            if not u:
                return False
            u["active"] = bool(active)
            self._log(u, 0, "冻结" if not active else "解冻")
            self._save()
            return True

    def list_users(self, admin_token):
        if not self._is_admin(admin_token):
            return None
        with self.lock:
            return [dict(u) for u in self.data["users"].values()]

    def add_credits(self, code, amount):
        """后台直接加钱，不校验 admin（供内部/测试调用）。"""
        with self.lock:
            u = self.data["users"].get((code or "").strip())
            if not u:
                return 0.0
            amount = _money(amount)
            u["balance"] = _money(u["balance"] + amount)
            u["total_bonus"] = _money(u.get("total_bonus", 0) + amount)
            self._log(u, amount, "系统赠送")
            self._save()
            return _money(u["balance"])


_store = None


def get_store():
    global _store
    if _store is None:
        _store = CreditStore()
    return _store


if __name__ == "__main__":
    s = get_store()
    print("标价=", s.price_per_clip, "元/条, 注册送=", s.register_gift, "元")
    print("充值阶梯:")
    for t in s.tier_table():
        print(f"  {t['label']:<24} 等效 {t['effective_price']:g} 元/条")
    u = s.register()
    print("register:", u["code"], "余额", u["balance"])
    for pay in (50, 100, 500, 2000):
        ok, bal, msg = s.recharge(u["code"], pay, s.admin_token)
        print(f"  充{pay}:", msg, "| 余额", bal)
    print("扣 3 条:", s.deduct(u["code"], 3 * s.price_per_clip, "test"))
    print("余额不足测试:", s.check(u["code"], 100000))
