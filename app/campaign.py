"""一次运行 = 一个 campaign，存品牌目录的 campaigns/<id>.json（v2 格式，带 "version": 2）。

    {id, version, created_at,
     pull: {total_api, kept, skipped, params, pulled_at} | null,   # 公司池是怎么拉的
     pool: [公司记录（app/registry.py::parse_company）],
     accounts: {siren: 调研结果（app/research.py::apply_result）+ removed},
     （外联模板是品牌级的 templates.json；accounts[siren].outreach_vars = 每家手动改的公司名 / 名 / 职位）
     reports: [凑满报告（app/fill.py::run_fill）],
     usage: {by_model: {model: {input, output}}, searches, calls, seconds}}

"""
import json
from datetime import datetime

from app import brands


def new_campaign() -> dict:
    now = datetime.now()
    return {"id": f"{now:%Y%m%d_%H%M%S}", "version": 2, "created_at": now.isoformat(timespec="seconds"),
            "pull": None, "pool": [], "accounts": {}, "reports": [],
            "usage": {"by_model": {}, "searches": 0, "calls": 0, "seconds": 0.0}}


def path_of(cid: str):
    return brands.campaigns_dir() / f"{cid}.json"


def load(cid: str) -> dict:
    return json.loads(path_of(cid).read_text(encoding="utf-8"))


def save(c: dict) -> None:
    brands.campaigns_dir().mkdir(parents=True, exist_ok=True)
    p = path_of(c["id"])
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def list_all() -> list:
    out = []
    for p in sorted(brands.campaigns_dir().glob("*.json"), reverse=True):
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if c.get("version") != 2:
            continue
        done = sum(1 for a in (c.get("accounts") or {}).values() if a.get("status") == "complete" and not a.get("removed"))
        out.append({"id": c["id"], "pool": len(c.get("pool") or []), "complete": done})
    return out


def latest_id():
    items = list_all()
    return items[0]["id"] if items else None


def add_usage(c: dict, model: str, input_tokens: int, output_tokens: int, searches: int, seconds: float) -> None:
    u = c.setdefault("usage", {"by_model": {}, "searches": 0, "calls": 0, "seconds": 0.0})
    m = u["by_model"].setdefault(model or "?", {"input": 0, "output": 0})
    m["input"] += input_tokens
    m["output"] += output_tokens
    u["searches"] += searches
    u["calls"] += 1
    u["seconds"] = round(u.get("seconds", 0) + seconds, 1)
