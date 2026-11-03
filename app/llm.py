"""AIHubMix 上的 OpenAI Responses API（POST /v1/responses）。

历史接口适配说明（tests/fixtures/ 中仅保留合成的回归响应）：
- gpt-6-sol 支持新版 `{"type": "web_search"}` 工具（AIHubMix 文档只写了旧版 web_search_preview），
  user_location / filters.allowed_domains / blocked_domains / include sources 都生效。
- web_search 可以和 `text.format` 的 json_schema(strict) 一起用，直接拿结构化 JSON。
- 坑：模型会把 `([domain](url))` 这种引用塞进 JSON 的字符串字段里 → `clean_citations` 剥掉并记下来。
- 搜索次数看 `tool_usage.web_search.num_requests`（一个 web_search_call 里可能有好几条查询）。

纯函数（parse_response / clean_citations / normalize_url …）不碰网络，测试直接喂 fixture。
"""
import json
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

import requests

from app import brands
from app.config import load_settings


class LLMError(Exception):
    pass


# ---------- strict json_schema 小工具：strict 模式要求每个 object 都 additionalProperties=false 且全部 required ----------

def s_str(nullable=False, desc=None):
    out = {"type": ["string", "null"] if nullable else "string"}
    if desc:
        out["description"] = desc
    return out


def s_int(nullable=False, desc=None):
    out = {"type": ["integer", "null"] if nullable else "integer"}
    if desc:
        out["description"] = desc
    return out


def s_bool(desc=None):
    out = {"type": "boolean"}
    if desc:
        out["description"] = desc
    return out


def s_enum(values, nullable=False, desc=None):
    vals = list(values) + ([None] if nullable else [])
    out = {"type": ["string", "null"] if nullable else "string", "enum": vals}
    if desc:
        out["description"] = desc
    return out


def s_arr(items, desc=None):
    out = {"type": "array", "items": items}
    if desc:
        out["description"] = desc
    return out


def s_obj(props: dict, desc=None):
    out = {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}
    if desc:
        out["description"] = desc
    return out


# ---------- URL ----------

def normalize_url(url) -> str:
    """比较用：去协议、去 www.、去 utm_* 参数、去 #、去末尾 /，小写主机名。"""
    if not url or not isinstance(url, str):
        return ""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    try:
        p = urlsplit(url)
    except ValueError:
        return ""
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                       if not k.lower().startswith("utm_")])
    path = p.path.rstrip("/")
    return host + path + (("?" + query) if query else "")


def domain_of(url) -> str:
    """去重用的域名：主机名去 www.。"""
    n = normalize_url(url)
    return n.split("/", 1)[0].split("?", 1)[0]


def clean_display_url(url) -> str:
    """给人看的 URL：去掉 OpenAI 自动加的 utm_source=openai。"""
    if not url or not isinstance(url, str):
        return url
    p = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                       if not k.lower().startswith("utm_")])
    return p._replace(query=query).geturl()


# ---------- 内联引用 ----------

_LINK = r"\[[^\]\n]*\]\((https?://[^)\s]+)\)"
# 「 ([a](u1), [b](u2))」：一对括号里只有 markdown 链接
_CITE_GROUP = re.compile(r"\s*\(\s*" + _LINK + r"(?:\s*[,;]?\s*" + _LINK + r")*\s*\)")
_BARE_LINK = re.compile(r"\[([^\]\n]*)\]\((https?://[^)\s]+)\)")


def clean_citations(text):
    """剥掉字符串里的 markdown 引用，返回 (干净文本, [url…])。"""
    if not isinstance(text, str) or "](" not in text:
        return text, []
    urls = []

    def grab_group(m):
        urls.extend(re.findall(_LINK, m.group(0)))
        return ""

    out = _CITE_GROUP.sub(grab_group, text)

    def grab_bare(m):
        urls.append(m.group(2))
        return m.group(1)

    out = _BARE_LINK.sub(grab_bare, out)
    return out.strip(), [clean_display_url(u) for u in urls]


def deep_clean(obj):
    """递归剥引用。dict 的直属字符串字段里剥出来的 URL 记到该 dict 的 `_cited` 上，
    调用方在 source_url 为空时可以拿它兜底。"""
    if isinstance(obj, list):
        return [deep_clean(x) for x in obj]
    if isinstance(obj, dict):
        out, cited = {}, []
        for k, v in obj.items():
            if isinstance(v, str):
                v, urls = clean_citations(v)
                cited.extend(urls)
            else:
                v = deep_clean(v)
            out[k] = v
        if cited:
            out["_cited"] = cited
        return out
    if isinstance(obj, str):
        return clean_citations(obj)[0]
    return obj


# ---------- 响应解析 ----------

@dataclass
class Result:
    data: object = None
    text: str = ""
    sources: list = field(default_factory=list)  # 这次调用看过的全部 URL（原样）
    citations: list = field(default_factory=list)  # [{url, title}]
    queries: list = field(default_factory=list)
    searches: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    model: str = ""
    raw_path: str = ""

    def seen(self) -> set:
        """看过的 URL（规范化后），核对来源用。"""
        return {normalize_url(u) for u in self.sources} | {normalize_url(c["url"]) for c in self.citations}


def parse_response(d: dict) -> Result:
    if d.get("error"):
        raise LLMError(_error_text(d["error"]))
    r = Result(model=d.get("model") or "")
    texts = []
    for item in d.get("output") or []:
        t = item.get("type")
        if t == "web_search_call":
            action = item.get("action") or {}
            for q in action.get("queries") or ([action["query"]] if action.get("query") else []):
                if q not in r.queries:
                    r.queries.append(q)
            for s in action.get("sources") or []:
                if s.get("url"):
                    r.sources.append(s["url"])
            if action.get("type") == "open_page" and action.get("url"):
                r.sources.append(action["url"])
        elif t == "message":
            for part in item.get("content") or []:
                if part.get("type") == "output_text":
                    texts.append(part.get("text") or "")
                    for a in part.get("annotations") or []:
                        if a.get("type") == "url_citation" and a.get("url"):
                            r.citations.append({"url": a["url"], "title": a.get("title") or ""})
                elif part.get("type") == "refusal":
                    raise LLMError("The model refused to answer: " + (part.get("refusal") or ""))
    r.text = "".join(texts)
    usage = d.get("usage") or {}
    r.input_tokens = int(usage.get("input_tokens") or 0)
    r.output_tokens = int(usage.get("output_tokens") or 0)
    tool_usage = (d.get("tool_usage") or {}).get("web_search") or {}
    r.searches = int(tool_usage.get("num_requests") or 0) or sum(
        1 for it in d.get("output") or [] if it.get("type") == "web_search_call"
        and (it.get("action") or {}).get("type") == "search")
    if d.get("status") == "incomplete":
        reason = (d.get("incomplete_details") or {}).get("reason") or "unknown"
        raise LLMError(f"Answer incomplete ({reason})")
    return r


def parse_json_text(text: str):
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise LLMError(f"The model did not return valid JSON: {e}; it starts with {text[:200]!r}")


def _error_text(err) -> str:
    if isinstance(err, dict):
        return str(err.get("message") or err)
    return str(err)


# ---------- 用量 / 成本 ----------

class Meter:
    """累计 token 和搜索次数（多线程并发调用，所以加锁）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self.by_model = {}
        self.searches = 0
        self.calls = 0
        self.seconds = 0.0

    def add(self, r: Result):
        with self._lock:
            m = self.by_model.setdefault(r.model or "?", {"input": 0, "output": 0})
            m["input"] += r.input_tokens
            m["output"] += r.output_tokens
            self.searches += r.searches
            self.calls += 1
            self.seconds += r.seconds

    def snapshot(self, prices: dict) -> dict:
        with self._lock:
            return usage_cost(self.by_model, self.searches, prices) | {
                "calls": self.calls, "searches": self.searches, "seconds": round(self.seconds, 1),
                "tokens": sum(v["input"] + v["output"] for v in self.by_model.values())}


def usage_cost(by_model: dict, searches: int, prices: dict) -> dict:
    usd = 0.0
    for model, toks in by_model.items():
        p = _price_for(model, prices)
        usd += toks["input"] / 1e6 * p.get("input_per_m", 0) + toks["output"] / 1e6 * p.get("output_per_m", 0)
    usd += searches / 1000 * float(prices.get("web_search_per_1k", 0) or 0)
    return {"usd": round(usd, 4)}


def _price_for(model: str, prices: dict) -> dict:
    # 返回里的 model 可能带日期后缀，按前缀匹配
    for name, p in prices.items():
        if isinstance(p, dict) and model.startswith(name):
            return p
    return {}


def result_cost(r: Result, prices: dict) -> float:
    return usage_cost({r.model: {"input": r.input_tokens, "output": r.output_tokens}}, r.searches, prices)["usd"]


# ---------- 客户端 ----------

class Client:
    def __init__(self, settings: dict = None, raw_dir: Path = None, meter: Meter = None):
        self.s = settings or load_settings()
        self.raw_dir = Path(raw_dir) if raw_dir else brands.raw_dir()
        self.meter = meter or Meter()
        self.session = requests.Session()

    def search_json(self, *, prompt: str, schema: dict, name: str, instructions: str = "",
                    allowed_domains=None, blocked_domains=None, tag: str = "search") -> Result:
        tool = {"type": "web_search",
                "search_context_size": self.s["search_context_size"]}
        loc = brands.load().get("search_location")
        if loc:
            tool["user_location"] = {"type": "approximate", **loc}
        filters = {}
        if allowed_domains:
            filters["allowed_domains"] = list(allowed_domains)[:100]
        if blocked_domains:
            filters["blocked_domains"] = list(blocked_domains)[:100]
        if filters:
            tool["filters"] = filters
        body = {
            "model": self.s["search_model"],
            "reasoning": {"effort": self.s["search_effort"]},
            "tools": [tool],
            "tool_choice": "auto",
            "include": ["web_search_call.action.sources"],
            "input": prompt,
            "text": {"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}},
        }
        if instructions:
            body["instructions"] = instructions
        return self._run(body, tag)

    def write_json(self, *, prompt: str, schema: dict, name: str, instructions: str = "",
                   tag: str = "write") -> Result:
        body = {
            "model": self.s["writing_model"],
            "reasoning": {"effort": self.s["writing_effort"]},
            "input": prompt,
            "text": {"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}},
        }
        if instructions:
            body["instructions"] = instructions
        return self._run(body, tag)

    def _run(self, body: dict, tag: str) -> Result:
        if not self.s.get("api_key"):
            raise LLMError("No AIHubMix API key configured (aihubmix_api_key in config/secrets.yaml)")
        t0 = time.time()
        d = self._post(body)
        raw_path = self._save_raw(tag, body, d)
        r = parse_response(d)
        r.seconds = round(time.time() - t0, 1)
        r.raw_path = str(raw_path)
        r.data = deep_clean(parse_json_text(r.text))
        self.meter.add(r)
        return r

    def _post(self, body: dict) -> dict:
        url = self.s["base_url"] + "/responses"
        headers = {"Authorization": f"Bearer {self.s['api_key']}", "Content-Type": "application/json"}
        last = ""
        for attempt in range(3):
            try:
                resp = self.session.post(url, headers=headers, json=body, timeout=self.s["timeout"])
            except requests.RequestException as e:
                last = f"Network error: {e}"
            else:
                if resp.status_code == 200:
                    try:
                        return resp.json()
                    except ValueError:
                        raise LLMError(f"Response is not JSON: {resp.text[:300]}")
                try:
                    msg = _error_text(resp.json().get("error") or resp.text)
                except ValueError:
                    msg = resp.text[:300]
                last = f"HTTP {resp.status_code}: {msg}"
                if resp.status_code not in (408, 429, 500, 502, 503, 504):
                    raise LLMError(last)
            time.sleep(3 * (attempt + 1))
        raise LLMError(last)

    def _save_raw(self, tag: str, body: dict, d: dict) -> Path:
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w.-]+", "_", tag)[:60]
        path = self.raw_dir / f"{datetime.now():%Y%m%d_%H%M%S_%f}_{safe}.json"
        try:
            path.write_text(json.dumps({"request": body, "response": d}, ensure_ascii=False, indent=1),
                            encoding="utf-8")
        except OSError:
            pass
        return path
