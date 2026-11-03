"""persona 和外联模板，品牌目录的 templates.json（品牌级，不跟 campaign 走）。

persona = 搜索单位（2026-10-10 用户定的）：名称 + 一组 LinkedIn 关键词（titles），列表顺序 = ② 的搜索优先级；
② 搜到的人直接属于这个 persona（ct.role = persona id）。③ 只给每个 persona 写三次触达（Email 1 / 跟进 / LinkedIn）的模板。
aliases = 旧职位 id（office_manager / people_hr …），只给改版前找到的联系人归类用。settings.roles 只在第一次迁移时读。
模板由用户自己写好、导入进来，不让 AI 即时写。
- 占位符自动识别：[First Name] / [Company] / {{first_name}} …；名、姓、全名、公司、职位是内置字段，
  其余（[Your Name]、[Calendar link]）是自定义变量，取值在 ③「变量」里填（全局）。
- 填进邮件的公司名和职位按 LinkedIn 上写的（「Current: Office Manager at AKUR8」→ Akur8），用户可以每家手动改。
全是纯函数 + 读写，不调 AI。
"""
import json
import re
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path

from app import brands


def _path() -> Path:
    return brands.path("templates.json")


# 每个 persona 4 个模板，分两类（2026-10-10 用户要的）：Email（Email 1 / 跟进）、LinkedIn（InMail / 加好友请求 + 接受后的消息）。
# connect 一个模板两条消息：note = 加好友请求的备注，body = 对方接受后发的消息；它没有 subject。
TOUCHES = ("email1", "followup", "inmail", "connect")
GROUPS = {"Email": ("email1", "followup"), "LinkedIn": ("inmail", "connect")}
TOUCH_LABELS = {"email1": "Email 1", "followup": "Follow-up email", "inmail": "InMail",
                "connect": "Connection request + after acceptance"}
HAS_SUBJECT = ("email1", "followup", "inmail")
# 导入时一段文字的类型：connect 的两条消息分开识别，相邻的再合成一个模板（merge_parts）
PARTS = ("email1", "followup", "inmail", "connect_note", "connect_body")
PART_LABELS = {"email1": "Email 1", "followup": "Follow-up email", "inmail": "InMail",
               "connect_note": "Connection request", "connect_body": "After acceptance"}
NOTE_LIMIT_FREE, NOTE_LIMIT_PREMIUM = 200, 300   # LinkedIn 加好友备注：免费账号 200 字，Premium 300
INMAIL_LIMIT = 1900

# 内置字段：规范化后的占位名 → 字段
BUILTIN = {
    "first_name": ("firstname", "first", "prenom", "givenname"),
    "last_name": ("lastname", "last", "surname", "nom", "nomdefamille"),
    "full_name": ("fullname", "name", "contactname", "contact", "nomcomplet"),
    "company": ("company", "companyname", "entreprise", "societe", "account", "organisation", "organization"),
    "title": ("title", "jobtitle", "role", "position", "poste", "fonction"),
}
FIELD_LABELS = {"first_name": "First name", "last_name": "Last name", "full_name": "Full name", "company": "Company",
                "title": "Job title"}
INSERT_NAMES = {"first_name": "First Name", "last_name": "Last Name", "full_name": "Full Name",
                "company": "Company", "title": "Job Title"}
_FIELD_OF = {k: f for f, ks in BUILTIN.items() for k in ks}


class TemplatesError(Exception):
    pass


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _id() -> str:
    return uuid.uuid4().hex[:10]


# ---------- 读写 ----------

def empty() -> dict:
    return {"personas": [], "variables": {}, "updated_at": _now()}


def migrate(d: dict, roles: list) -> bool:
    """改版前的格式：persona.roles = settings.roles 里的职位 id，关键词在 settings 里。
    → persona.titles = 这些职位的关键词合并，aliases = 原来的职位 id；没归到 persona 的职位各自变成一个 persona（放最后），
    名称和关键词都是空的（误加的「新职位」）丢掉。返回是否改了。"""
    if all("titles" in p for p in d.get("personas") or []):
        return False
    by_id = {r.get("id"): r for r in roles or []}
    used = set()
    for p in d["personas"]:
        if "titles" in p:
            continue
        ids = list(p.pop("roles", None) or [])
        titles = []
        for rid in ids:
            for t in (by_id.get(rid) or {}).get("titles") or []:
                if t not in titles:
                    titles.append(t)
        p["titles"], p["aliases"] = titles, ids
        used.update(ids)
    for r in roles or []:
        if r.get("id") in used or not (r.get("titles") or []):
            continue
        new_persona(d, r.get("label") or r["id"], list(r["titles"]), [r["id"]])
    return True


def migrate_touches(d: dict) -> bool:
    """旧版只有一个 LinkedIn 消息（touch = linkedin）→ connect 的「接受后的消息」。返回是否改了。"""
    changed = False
    for p in d.get("personas") or []:
        for t in p.get("templates") or []:
            if t.get("touch") == "linkedin":
                t.update(touch="connect", note=t.get("note") or "", subject="")
                changed = True
        for k in ("active", "dates"):
            m = p.get(k) or {}
            if "linkedin" in m:
                if not m.get("connect"):
                    m["connect"] = m["linkedin"]
                del m["linkedin"]
                changed = True
    return changed


def load(path: Path = None) -> dict:
    default = path is None
    path = path or _path()
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("personas"), list):
            d.setdefault("variables", {})
            if default:
                from app import settings as settings_mod
                if migrate(d, settings_mod.load().get("roles") or []):
                    save(d, path)
            if migrate_touches(d):
                save(d, path)
            for p in d["personas"]:
                p.setdefault("titles", [])
                p.setdefault("aliases", [])
            return d
    except (OSError, json.JSONDecodeError):
        pass
    return empty()


def save(d: dict, path: Path = None) -> dict:
    path = path or _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    d["updated_at"] = _now()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return d


# ---------- 占位符 ----------

# [Company]（后面紧跟「(」的是 markdown 链接，不算）或 {{company}}
_VAR = re.compile(r"\[([^\[\]\n]{1,40})\](?!\()|\{\{\s*([^{}\n]{1,40}?)\s*\}\}")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)))


def classify(var: str) -> str:
    """返回内置字段名（first_name / company …），自定义变量返回 ""。"""
    return _FIELD_OF.get(norm(var), "")


def find_vars(*texts) -> list:
    """按出现顺序、去重（规范化后相同的算一个）。"""
    out, seen = [], set()
    for t in texts:
        for m in _VAR.finditer(t or ""):
            name = (m.group(1) or m.group(2)).strip()
            k = norm(name)
            if k and k not in seen:
                seen.add(k)
                out.append(name)
    return out


def var_info(names, variables: dict) -> list:
    vals = {norm(k): v for k, v in (variables or {}).items()}
    out = []
    for n in names:
        f = classify(n)
        out.append({"name": n, "field": f, "label": FIELD_LABELS.get(f, ""),
                    "filled": bool(f) or bool((vals.get(norm(n)) or "").strip())})
    return out


def remove_var(d: dict, name: str) -> int:
    """删一个自定义变量：模板里的 [X] / {{X}}（按 norm 匹配，大小写和空格不敏感）一起去掉，再从 variables 里删。
    返回改动了几个模板。用户 2026-10-10 选的：删正在用的变量时连模板里的占位一起删（前端先确认）。"""
    k = norm(name)
    if not k or classify(name):
        return 0

    def strip(text):
        out = _VAR.sub(lambda m: "" if norm(m.group(1) or m.group(2)) == k else m.group(0), text or "")
        return re.sub(r"[ \t]{2,}", " ", re.sub(r"[ \t]+([,.;:!?])", r"\1", out)) if out != (text or "") else out
    changed = 0
    for p in d.get("personas") or []:
        for t in p.get("templates") or []:
            new = {f: strip(t.get(f)) for f in ("subject", "note", "body") if f in t}
            if any(new[f] != t.get(f) for f in new):
                t.update(new)
                changed += 1
    d["variables"] = {n: v for n, v in (d.get("variables") or {}).items() if norm(n) != k}
    return changed


def custom_vars(d: dict) -> list:
    """所有模板里用到的自定义变量（按首次出现顺序），加上 variables 里已经有值的。"""
    names = []
    for p in d.get("personas") or []:
        for t in p.get("templates") or []:
            names.extend(n for n in find_vars(t.get("subject"), t.get("note"), t.get("body")) if not classify(n))
    names.extend(d.get("variables") or {})
    out, seen = [], set()
    for n in names:
        if norm(n) not in seen:
            seen.add(norm(n))
            out.append(n)
    return out


def render(text: str, vals: dict, variables: dict) -> tuple:
    """替换占位符。返回 (文字, 没有值的占位名列表)；没有值的保持原样。"""
    custom = {norm(k): (v or "").strip() for k, v in (variables or {}).items()}
    missing = []

    def sub(m):
        name = (m.group(1) or m.group(2)).strip()
        f = classify(name)
        v = (vals.get(f) or "").strip() if f else custom.get(norm(name), "")
        if not v:
            if name not in missing:
                missing.append(name)
            return m.group(0)
        return v
    return _VAR.sub(sub, text or ""), missing


# ---------- 解析导入的文字 ----------

# 「Persona 1: 名称」「Persona: 名称」「Persona 2」；正文里「Persona matters…」不算（没有编号也没有冒号）
_PERSONA = re.compile(r"^\s*(?:#+\s*)?\**persona\s*(\d+)?\s*(?:[:：.\-–—]\s*(.*?))?\**\s*$", re.IGNORECASE)
_SEP = re.compile(r"^\s*(?:={3,}|-{3,}|_{3,}|\*{3,})\s*$")
_SUBJECT = re.compile(r"^\s*\**(?:subject|objet|sujet)\**\s*[:：]\s*(.*?)\s*$", re.IGNORECASE)
_LABEL = re.compile(
    r"^\s*(?:#+\s*)?\**(?:touch\s*\d\s*[:.\-–—]?\s*)?(?:linkedin\s*[:\-–—]?\s*)?"
    r"(email\s*#?\s*1|first\s+email|initial\s+email|cold\s+email|email\s*#?\s*2|follow[\s-]?up(?:\s+email)?|"
    r"in[\s-]?mail|"
    r"connection\s+request(?:\s+note)?|connect(?:ion)?(?:\s+note)?|invitation(?:\s+note)?|"
    r"(?:message\s+)?after\s+(?:acceptance|accepted|accepting|connecting|connection)|"
    r"message\s+after\s+connection|"
    r"linkedin(?:\s+(?:message|dm))?)"
    r"\s*(?:\([^)]*\))?\s*[:：]?\**\s*$", re.IGNORECASE)


def _label_touch(s: str) -> str:
    s = re.sub(r"\s+", " ", s.lower())
    if "mail" in s and s.replace(" ", "").replace("-", "").startswith("inmail"):
        return "inmail"
    if "after" in s:
        return "connect_body"
    if s.startswith(("connect", "invitation")):
        return "connect_note"
    if "linkedin" in s:
        return "connect_body"  # 旧版只有一个「LinkedIn message」= 接受后的消息
    if "follow" in s or re.search(r"2", s):
        return "followup"
    return "email1"


def _strip_blank(lines: list) -> str:
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return "\n".join(l.rstrip() for l in lines)


def parse(text: str) -> list:
    """一段文字 → 候选段落 [{persona_name, persona_no, touch(PARTS 之一), subject, body, vars}]。

    分块：「Persona N: 名称」行、=== / --- 分隔行、标签行（Email 1 / Follow-up / InMail / Connection request /
    After acceptance），或者同一块里出现第二个 Subject。persona 名称一直沿用到下一个 Persona 行。
    类型：有标签按标签；否则 Subject 以 Re: 开头 = 跟进，有 Subject = Email 1；没有 Subject 的：300 字以内 =
    加好友备注，更长 = 接受后的消息。InMail 要写标签（或在导入预览里改）。connect 的两段由 merge_parts 合成一个模板。"""
    out = []
    persona = {"name": "", "no": ""}
    cur = {"label": "", "subject": None, "lines": []}

    def has_content():
        return cur["subject"] is not None or any(l.strip() for l in cur["lines"])

    def flush():
        body = _strip_blank(cur["lines"])
        subject = cur["subject"]
        if body or subject:
            if cur["label"]:
                touch = cur["label"]
            elif subject is not None and re.match(r"^\s*(re|tr|fwd?)\s*:", subject, re.IGNORECASE):
                touch = "followup"
            elif subject is not None:
                touch = "email1"
            else:
                touch = "connect_note" if len(body) <= NOTE_LIMIT_PREMIUM else "connect_body"
            out.append({"persona_name": persona["name"], "persona_no": persona["no"], "touch": touch,
                        "subject": (subject or "") if touch in HAS_SUBJECT else "", "body": body,
                        "vars": find_vars(subject, body)})
        cur.update(label="", subject=None, lines=[])

    for line in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = _PERSONA.match(line)
        if m and (m.group(1) or m.group(2) is not None):
            flush()
            persona = {"name": (m.group(2) or "").strip(" *:") or f"Persona {m.group(1)}", "no": m.group(1) or ""}
            continue
        if _SEP.match(line):
            flush()
            continue
        m = _LABEL.match(line)
        if m:
            if has_content():
                flush()
            cur["label"] = _label_touch(m.group(1))
            continue
        m = _SUBJECT.match(line)
        if m:
            if has_content():
                flush()
            cur["subject"] = m.group(1)
            continue
        cur["lines"].append(line)
    flush()
    return out


def merge_parts(cands: list) -> list:
    """导入前：相邻、同一 persona 的「Connection request」+「After acceptance」合成一个 connect 模板
    {touch: connect, note, body}；只有一段也照样成一个 connect。其他类型原样。"""
    out = []
    for c in cands:
        key = (c.get("persona_id") or "", c.get("persona_name") or "")
        if c["touch"] == "connect_note":
            out.append({**c, "touch": "connect", "note": c.get("body") or "", "body": "", "subject": "", "_key": key})
        elif c["touch"] == "connect_body":
            prev = out[-1] if out else None
            if prev and prev["touch"] == "connect" and prev.get("_key") == key and not prev["body"]:
                prev["body"] = c.get("body") or ""
            else:
                out.append({**c, "touch": "connect", "note": "", "subject": "", "_key": key})
        else:
            out.append({**c, "_key": key})
    for c in out:
        c.pop("_key", None)
    return out


def read_file(path) -> str:
    path = Path(path)
    ext = path.suffix.lower()
    if ext in (".txt", ".md", ""):
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "gbk"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        raise TemplatesError("Unrecognised file encoding; save it as UTF-8 and try again")
    if ext == ".docx":
        import docx
        try:
            d = docx.Document(str(path))
        except Exception as e:  # noqa: BLE001 — python-docx 的各种解析错误
            raise TemplatesError(f"Cannot read this Word file: {e}")
        return "\n".join(p.text for p in d.paragraphs)  # 空段落也留着，正文里的空行要保留
    raise TemplatesError(f"Unsupported  {ext}  file (supported: .txt / .md / .docx)")


# ---------- persona / 模板 ----------

def find_persona(d: dict, name: str) -> dict:
    k = norm(name)
    return next((p for p in d.get("personas") or [] if k and norm(p.get("name")) == k), None)


def new_persona(d: dict, name: str, titles=(), aliases=()) -> dict:
    p = {"id": _id(), "name": name or f"Persona {len(d['personas']) + 1}", "titles": list(titles),
         "aliases": list(aliases), "templates": [], "active": {t: "" for t in TOUCHES}, "dates": {}}
    d["personas"].append(p)
    return p


def is_duplicate(p: dict, cand: dict) -> bool:
    def same(k, t):
        return (t.get(k) or "").strip() == (cand.get(k) or "").strip()
    touch = {"connect_note": "connect", "connect_body": "connect"}.get(cand["touch"], cand["touch"])
    if cand["touch"] in ("connect_note", "connect_body"):  # 导入预览里还没合并的一段：对上已有 connect 的那一段就算重复
        k = "note" if cand["touch"] == "connect_note" else "body"
        return any(t["touch"] == "connect" and (t.get(k) or "").strip() == (cand.get("body") or "").strip()
                   for t in p.get("templates") or [])
    return any(t["touch"] == touch and same("subject", t) and same("note", t) and same("body", t)
               for t in p.get("templates") or [])


def add_template(d: dict, cand: dict, source: str, persona_id: str = "") -> dict:
    """把一个候选加进 persona（没有就按名称新建，新建的没有关键词，要到 ② 里补）；新加的设为这一次触达正在用的。
    重复的不加，返回 None。"""
    p = next((x for x in d["personas"] if x["id"] == persona_id), None) if persona_id else None
    if p is None:
        name = cand.get("persona_name") or ""
        p = find_persona(d, name) or new_persona(d, name)
    if is_duplicate(p, cand):
        return None
    t = {"id": _id(), "touch": cand["touch"], "subject": cand.get("subject") or "", "body": cand.get("body") or "",
         "source": source, "updated_at": _now()}
    if cand["touch"] == "connect":
        t["note"], t["subject"] = cand.get("note") or "", ""
    p["templates"].append(t)
    p.setdefault("active", {})[cand["touch"]] = t["id"]
    return t


def active(p: dict, touch: str) -> dict:
    tid = (p.get("active") or {}).get(touch)
    ts = [t for t in p.get("templates") or [] if t["touch"] == touch]
    return next((t for t in ts if t["id"] == tid), ts[0] if ts else None)


def persona_for(d: dict, role_id: str) -> dict:
    """联系人的 role → persona：先按 persona id（改版后搜到的），再按 aliases（改版前的职位 id）。"""
    ps = d.get("personas") or []
    return (next((p for p in ps if p["id"] == role_id), None)
            or next((p for p in ps if role_id and role_id in (p.get("aliases") or [])), None))


def search_roles(d: dict) -> list:
    """② 搜人用：按优先级，[{id, label, titles}]；没有关键词的 persona 不搜。"""
    return [{"id": p["id"], "label": p["name"], "titles": [t for t in p.get("titles") or [] if t.strip()]}
            for p in d.get("personas") or [] if any(t.strip() for t in p.get("titles") or [])]


def role_ids(d: dict) -> list:
    """按优先级：每个 persona 的 id 后面跟它的 aliases（给 is_complete / pick_primary，旧联系人照样算数）。"""
    out = []
    for p in d.get("personas") or []:
        out.extend([p["id"]] + [a for a in p.get("aliases") or [] if a not in out])
    return out


def check(p: dict, d: dict) -> list:
    """一个 persona 的提醒（中文）。"""
    w = []
    vals = {norm(k): (v or "").strip() for k, v in (d.get("variables") or {}).items()}
    empty_vars = []
    for touch in TOUCHES:
        t = active(p, touch)
        if not t:
            w.append(f"No {TOUCH_LABELS[touch]} template")
            continue
        if touch in HAS_SUBJECT and not t.get("subject", "").strip():
            w.append(f"{TOUCH_LABELS[touch]} has no subject")
        if touch == "connect":
            n = len(t.get("note") or "")
            if not n:
                w.append("Connection request has no note (you can also connect without one)")
            elif n > NOTE_LIMIT_FREE:
                w.append(f"Connection request note is {n} characters: LinkedIn limit is {NOTE_LIMIT_FREE} on a free account, {NOTE_LIMIT_PREMIUM} on Premium")
            if not (t.get("body") or "").strip():
                w.append("Connection template has no after-acceptance message yet")
        if touch == "inmail" and len(t.get("body") or "") > INMAIL_LIMIT:
            w.append(f"InMail body is {len(t['body'])} characters, over {INMAIL_LIMIT}")
        for n in find_vars(t.get("subject"), t.get("note"), t.get("body")):
            if not classify(n) and not vals.get(norm(n)) and n not in empty_vars:
                empty_vars.append(n)
    if empty_vars:
        w.append("Variables without a value: " + ", ".join(empty_vars))
    return w


# ---------- 每家公司填好的邮件 ----------

_AT = re.compile(r"\bat\s+(.+)$", re.IGNORECASE)


def _tidy_company(s: str) -> str:
    s = re.split(r"\s+[·|•]\s+", s.strip())[0].strip(" .,;:-")
    return s.title() if s.isupper() else s


def linkedin_company(acc: dict, ct: dict) -> str:
    """公司名按 LinkedIn 上写的：「Current: … at <公司>」；没有就退回 current_company / display_name。"""
    li = ct.get("linkedin") or {}
    if li.get("status") == "current":
        for line in (li.get("evidence") or "").splitlines():
            m = _AT.search(line)
            if m and m.group(1).strip():
                return _tidy_company(m.group(1))
        if li.get("current_company"):
            return _tidy_company(li["current_company"])
    return acc.get("display_name") or ""


def _cap(w: str) -> str:
    return w.capitalize() if w.isupper() and len(w) > 2 else w


def account_vars(acc: dict, ct: dict) -> dict:
    words = (ct.get("name") or "").split()
    first = _cap(words[0]) if words else ""
    last = " ".join(_cap(w) for w in words[1:])
    li = ct.get("linkedin") or {}
    title = (li.get("current_title") if li.get("status") == "current" else "") or ct.get("title") or ""
    v = {"first_name": first, "last_name": last, "company": linkedin_company(acc, ct), "title": title}
    for k, x in (acc.get("outreach_vars") or {}).items():
        if k in v and (x or "").strip():
            v[k] = x.strip()
    v["full_name"] = " ".join(x for x in (v["first_name"], v["last_name"]) if x)
    return v


def assigned_persona(d: dict, acc: dict, ct: dict) -> tuple:
    """(persona 或 None, 是否手动选的)。手动选的（account.outreach_vars.persona_id）优先，否则按联系人的职位自动归类。"""
    pid = (acc.get("outreach_vars") or {}).get("persona_id")
    p = next((x for x in d.get("personas") or [] if x["id"] == pid), None) if pid else None
    if p:
        return p, True
    return persona_for(d, ct.get("role")), False


def personalize(accounts: list, d: dict, primary) -> list:
    """accounts：已完成的公司（export.final_accounts 的顺序）；primary：research.primary。
    每家只有一个联系人 → 只归到一个 persona。每家一行：归到哪个 persona、三封填好的邮件、没填上的变量。"""
    rows = []
    for a in accounts:
        ct = primary(a)
        vals = account_vars(a, ct)
        p, manual = assigned_persona(d, a, ct)
        auto_acc = {k: v for k, v in a.items() if k != "outreach_vars"}
        row = {"siren": a["siren"], "contact": vals["full_name"], "abbreviated": bool(ct.get("abbreviated")),
               "role": ct.get("role", ""),
               "vals": vals, "auto": account_vars(auto_acc, ct),
               "persona_id": p["id"] if p else "", "persona": p["name"] if p else "", "persona_manual": manual,
               "dates": dict((p or {}).get("dates") or {}), "touches": {}, "missing": [], "no_template": []}
        if p:
            for touch in TOUCHES:
                t = active(p, touch)
                if not t:
                    row["no_template"].append(touch)
                    row["touches"][touch] = None
                    continue
                subject, m1 = render(t.get("subject"), vals, d.get("variables"))
                body, m2 = render(t.get("body"), vals, d.get("variables"))
                note, m3 = render(t.get("note"), vals, d.get("variables"))
                row["touches"][touch] = {"subject": subject if touch in HAS_SUBJECT else "", "body": body}
                if touch == "connect":
                    row["touches"][touch]["note"] = note
                row["missing"].extend(n for n in m1 + m2 + m3 if n not in row["missing"])
        row["status"] = ("unassigned" if not p else
                         "ok" if not row["missing"] and not row["no_template"] else "incomplete")
        rows.append(row)
    return rows
