"""品牌：每个品牌一套独立数据，data/brands/<id>/ 里放
brand.json、settings.json、templates.json、existing_clients.json、leads.json、campaigns/、raw/、exports/。

当前品牌记在 data/active_brand.json，各模块读写数据都走这里的路径函数。
brand.json 决定 prompt 和 ④ 标准里所有和行业有关的文字；代码里不写任何具体品牌或行业。
"""
import hashlib
import json
import re
import shutil
import unicodedata
from pathlib import Path

from app.config import DATA_DIR

ROOT = DATA_DIR / "brands"
ACTIVE_PATH = DATA_DIR / "active_brand.json"

GENERIC_DIM_RULES = """1. Commercial potential - likely deal size from the lead's size and type. Companies with a stronger need or more
   users = Strong; a plausible but modest need = Moderate; too small or a poor match for the offer = Weak.
2. Switching opportunity - does the current solution give us a concrete reason to talk?
   Strong = no solution or a clearly weaker one (clear upgrade room). Weak = a strong competitor or a likely long
   contract (a barrier). Unknown current solution is a GAP, not a negative: assessment Unknown.
3. Buying timing - an event that could make them review suppliers now.
   Strong = a dated event in the last 12 months that directly changes their need. Moderate = growth without a date, or
   an indirect event. Weak = evidence against (downsizing, closure, a supplier just chosen). No known event = Unknown,
   not Weak.
   Dates: judge every date against today's date (given above), using the "date check" attached to the fact - do not
   work dates out yourself. An event that has already happened is not an upcoming window: they may already have chosen
   a supplier at that time, so say so as a risk or gap. "In the last 12 months" means the date check says "within the
   last 12 months"; a date that is only partly within (e.g. a bare year) is Moderate at most. "Recently" without a date
   is undated, so Moderate at most.
4. ICP fit - why the offer suits this business. Strong = same type as a client we can cite, or a stated need we
   address; Moderate = a plausible link you can explain; Weak = evidence of a poor link. Do not assume fit from the
   industry label alone; explain the link."""

GENERIC_TIER_RULES = """A - High priority: strong commercial rationale supported by credible evidence, with a plausible entry point or a
    timely buying signal, and no major identified barrier.
B - Medium priority: reasonable fit, but the opportunity, timing or key evidence is incomplete or less compelling.
C - Low priority: weak commercial rationale, poor fit, or a material barrier that makes outreach now less attractive."""

BRAND_DEFAULTS = {
    "name": "", "website": "", "is_sample": False,
    "offer": "",                                 # 一句话：这家公司卖什么、卖给谁（接在品牌名后面）
    "facts": [],                                 # AI 可以引用的事实 [{id, text, url}]
    "segments": [{"name": "Company", "unit": "employees"}],
    "vendor_label": "vendor",                    # 「当前供应商」的叫法
    "setup_label": "solution",                   # 「当前方案」的叫法
    "setup_examples": "vendor or tool in use",
    "events": "office move, opening, expansion, fundraising, new leadership, fast hiring",
    "source_hints": "the organisation's own site, official registers and press",
    "identity_ignore": "accents and legal suffixes",
    "decision_topic": "this purchase",
    "decision_roles": "- Company: the department head who owns this purchase, COO or CFO; the founder if under 50 staff.",
    "dim_rules": GENERIC_DIM_RULES,
    "tier_rules": GENERIC_TIER_RULES,
    "report_notes": [],                          # 报告里「Limits and lessons」一节（没有就不输出）
    "search_location": {},                       # web search 的 user_location，如 {"country": "FR"}
}


class BrandError(Exception):
    pass


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "brand"


def is_siren(value) -> bool:
    """导入的公司没有 SIREN，用生成的 id（imp-…）占同一个位置；要写「官方登记」的地方先问这个。"""
    return bool(re.fullmatch(r"\d{9}", str(value or "")))


def _fill(b: dict) -> dict:
    return {**json.loads(json.dumps(BRAND_DEFAULTS)), **(b or {})}


def _write(path: Path, d: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _ids() -> list:
    return sorted(p.parent.name for p in ROOT.glob("*/brand.json")) if ROOT.is_dir() else []


def create(name: str) -> dict:
    name = (name or "").strip()
    if not name:
        raise BrandError("A brand needs a name")
    base = slug(name)
    bid, n = base, 2
    while bid in _ids():
        bid, n = f"{base}-{n}", n + 1
    b = _fill({"id": bid, "name": name})
    _write(ROOT / bid / "brand.json", b)
    return b


def active_id() -> str:
    try:
        bid = json.loads(ACTIVE_PATH.read_text(encoding="utf-8")).get("id")
    except (OSError, json.JSONDecodeError):
        bid = None
    ids = _ids()
    if bid in ids:
        return bid
    bid = ids[0] if ids else create("My brand")["id"]
    set_active(bid)
    return bid


def set_active(bid: str) -> None:
    ACTIVE_PATH.parent.mkdir(parents=True, exist_ok=True)
    ACTIVE_PATH.write_text(json.dumps({"id": bid}), encoding="utf-8")


def load(bid: str = None) -> dict:
    bid = bid or active_id()
    try:
        b = json.loads((ROOT / bid / "brand.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise BrandError(f"Cannot read brand {bid}: {e}")
    return _fill({**b, "id": bid})


def save(b: dict) -> dict:
    b = _fill(b)
    _write(ROOT / b["id"] / "brand.json", b)
    return b


def list_all() -> list:
    return [{"id": i, "name": load(i)["name"], "is_sample": load(i)["is_sample"]} for i in _ids()]


def delete(bid: str) -> None:
    """只给测试 / 脚本清理用，界面上没有删除入口。"""
    if bid not in _ids():
        raise BrandError(f"No brand {bid}")
    shutil.rmtree(ROOT / bid)


def path(name: str) -> Path:
    return ROOT / active_id() / name


def campaigns_dir() -> Path:
    return path("campaigns")


def raw_dir() -> Path:
    return path("raw")


def exports_dir() -> Path:
    p = path("exports")
    p.mkdir(parents=True, exist_ok=True)
    return p


def units(b: dict = None) -> dict:
    return {s["name"]: s["unit"] for s in (b or load())["segments"]}


def criteria_hash(b: dict) -> str:
    """④ 的结果是按哪一版标准评的：用来判断「标准改过、结果还是旧的」。"""
    text = f"{b['dim_rules']}\0{b['tier_rules']}".replace("\r\n", "\n")
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def who(b: dict) -> str:
    return f"{b['name']}, {b['offer']}" if b.get("offer") else b["name"]
