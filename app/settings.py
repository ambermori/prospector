"""少量设置（品牌目录的 settings.json，缺键用默认补）。v1 的「策略」页（角度 / 信号 / 权重）已删掉。"""
import copy
import json

from app import brands


def _path():
    return brands.path("settings.json")

DEFAULTS = {
    "size_codes": ["21", "22", "31"],   # 50–99 / 100–199 / 200–249；勾「含 250–499」时加 32
    "include_groups": False,           # 默认只要 PME；True 时连大集团（ETI/GE）的子公司一起拉
    "target": 10,                      # 「找到 N 家就停」的默认 N
    "max_tries": 40,                   # 「找到 N 家就停」模式下一次最多查几家
    "batch_size": 30,                  # 「全部」模式每批最多查几家（下次接着往下查；免费 LinkedIn 有每月搜索上限）
    "linkedin_max_pages": 100,         # 一次运行最多打开几个 LinkedIn 页面（安全上限）
    "find_mode": "target",             # target = 找到 N 家就停；all = 处理全部（分批）
    "done_columns": ["size", "address", "industry", "source"],  # ②「有联系人」表显示哪些列、什么顺序（公司 / 联系人固定）
    "roles": [],                       # 只有很早的旧数据迁移 persona 时才读
    # ① 官方登记的查询条件：省份代码（空 = 全法国）、NAF 大类（空 = 全部）、本地再去掉的行业大类
    "departments": ["75"],
    "sections": [],
    "excluded_divisions": [],
}


def defaults() -> dict:
    return copy.deepcopy(DEFAULTS)


def _fill(s: dict) -> dict:
    out = defaults()
    for k, v in (s or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = {**out[k], **v}
        else:
            out[k] = v
    return out


def load() -> dict:
    try:
        return _fill(json.loads(_path().read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return defaults()


def save(s: dict) -> dict:
    s = _fill(s)
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    return s


def role(s: dict, rid: str) -> dict:
    return next((r for r in s.get("roles", []) if r.get("id") == rid), {})
