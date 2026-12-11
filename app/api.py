"""页面里 `window.pywebview.api.xxx(...)` 调到这里。

数据都按品牌隔离（app/brands.py）。① 拉公司池（官方企业登记）或导入名单 + 已有客户名单排除 → ② 在 LinkedIn 上找首要联系人（找不到的可勾选用网页搜索补充）
→ ③ persona + 导入的外联模板（不再用 AI 写序列）+ 导出。
长任务（拉池子 / 找联系人 / 网页补充）在后台线程跑，同一时间只跑一个；
页面每秒 get_job()。
公司池可能上千家，不放进 get_state()（页面轮询时会反复传），单独 get_pool() 取一次。
注意：pywebview 的 js_api 方法别用 *args 包装（random_picker 踩过，参数会丢）。
"""
import copy
import json
import os
import threading
import time
import traceback
import webbrowser
from urllib.parse import quote

from app import brand_draft, brands, campaign, clients_list, clipboard, export, fill, llm, registry, research
from app import demo, export_part2, lead_ai, leads
from app import templates as tpl
from app import settings as settings_mod
from app.config import load_settings


class _Job:
    def __init__(self, label: str, total: int):
        self.label = label
        self.total = total
        self.done = 0
        self.log = []
        self.error = ""
        self.result = None
        self.running = True
        self.cancel = threading.Event()
        self.started = time.time()
        self.finished = None

    def say(self, msg: str):
        self.log.append(f"{time.strftime('%H:%M:%S')}  {msg}")
        print(f"[{self.label}] {msg}")

    def view(self) -> dict:
        return {"label": self.label, "total": self.total, "done": self.done, "log": self.log[-120:],
                "error": self.error, "result": self.result, "running": self.running,
                "cancelling": self.cancel.is_set(),
                "elapsed": round((self.finished or time.time()) - self.started)}


class Api:
    def __init__(self):
        self._lock = threading.RLock()
        self._job = None
        self._demo_previous = None
        if not brands._ids():
            demo.install()
        self._load_brand()

    def _load_brand(self):
        self._s = settings_mod.load()
        cid = campaign.latest_id()
        self._c = campaign.load(cid) if cid else campaign.new_campaign()

    # ---------- 状态 ----------

    def get_state(self):
        with self._lock:
            conf = load_settings()
            c = self._c
            u = c.get("usage") or {}
            view = {k: v for k, v in c.items() if k != "pool"}
            view["pool_count"] = len(c.get("pool") or [])
            view["complete"] = fill.completed_count(c["accounts"])
            done = [a for a in c["accounts"].values() if a.get("status") == "complete" and not a.get("removed")]
            view["complete_linkedin"] = sum(1 for a in done if a.get("source") == "linkedin")  # 在 LinkedIn 上直接找到的
            view["excluded"] = clients_list.excluded_sirens(c.get("pool") or [], clients_list.load(), c["accounts"])
            view["cost_usd"] = llm.usage_cost(u.get("by_model") or {}, u.get("searches", 0), conf["prices"])["usd"]
            view = copy.deepcopy(view)
            for a in view["accounts"].values():
                if a.get("status") == "complete":
                    # 公司名按 LinkedIn 上写的（③ 里手动改过的优先），② 的表和 ③ 用同一个
                    a["company_li"] = tpl.account_vars(a, research.primary(a))["company"]
            return {"brand": brands.load(), "brands": brands.list_all(), "settings": self._s, "campaigns": campaign.list_all(),
                    "pool_options": {"sizes": list(registry.SIZE_LABELS.items()), "sections": registry.SECTIONS,
                                     "area": registry.area_label(self._s.get("departments"))},
                    "campaign": view, "job": self._job.view() if self._job else None,
                    "models": {"search": conf["search_model"], "writing": conf["writing_model"]},
                    "has_key": bool(conf["api_key"]), "demo": demo.active()}

    def enter_demo(self):
        with self._lock:
            if self._busy():
                return {"ok": False, "error": "Stop the running task before switching modes"}
            if not demo.active():
                self._demo_previous = brands.active_id()
            demo.install()
            self._job = None
            self._load_brand()
        return {"ok": True}

    def reset_demo(self):
        with self._lock:
            if not demo.active() or self._busy():
                return {"ok": False, "error": "Open the demo and stop any running task before resetting"}
            demo.populate()
            self._job = None
            self._load_brand()
        return {"ok": True}

    def leave_demo(self):
        with self._lock:
            if self._busy():
                return {"ok": False, "error": "Stop the running task before switching modes"}
            choices = [bid for bid in brands._ids() if not brands.load(bid).get("is_demo")]
            bid = self._demo_previous if self._demo_previous in choices else (choices[0] if choices else brands.create("My brand")["id"])
            return self.switch_brand(bid)

    def _demo_job(self, label, kind, **options):
        def work(job, _client):
            with self._lock:
                demo.apply(self, kind, job, **options)
        return self._start(label, 1, work, offline=True)

    def get_demo_source(self, url):
        if not demo.active():
            return {"ok": False, "error": "Not in demo mode"}
        return {"ok": True, "text": demo.source_text(url)}

    def get_pool(self):
        with self._lock:
            return copy.deepcopy(self._c.get("pool") or [])

    def get_job(self):
        return self._job.view() if self._job else None

    def stop_job(self):
        if self._job and self._job.running:
            self._job.cancel.set()
            self._job.say("Stop requested: will stop after the current request")
        return True

    # ---------- 品牌（app/brands.py）----------

    def _busy(self):
        return bool(self._job and self._job.running)

    def switch_brand(self, bid):
        with self._lock:
            if self._busy():
                return {"ok": False, "error": f"\"{self._job.label}\" is still running; wait for it or stop it first"}
            if bid not in [b["id"] for b in brands.list_all()]:
                return {"ok": False, "error": "No such brand"}
            brands.set_active(bid)
            self._job = None
            self._load_brand()
        return {"ok": True}

    def create_brand(self, name):
        try:
            b = brands.create(name)
        except brands.BrandError as e:
            return {"ok": False, "error": str(e)}
        return self.switch_brand(b["id"])

    def save_brand(self, fields, personas=None):
        """Brand 页保存。personas：起草时给的 [{name, titles}]，只加名称还没有的，已有的 persona 和模板不动。"""
        with self._lock:
            if self._busy():
                return {"ok": False, "error": f"\"{self._job.label}\" is still running; wait for it or stop it first"}
            keep = {k: v for k, v in (fields or {}).items() if k in brands.BRAND_DEFAULTS and k != "is_sample"}
            cur = brands.load()
            # 这里的标准只可能来自 AI 起草：用户在 ④ 改过的不覆盖
            for k in ("dim_rules", "tier_rules", "decision_roles"):
                if cur[k] != brands.BRAND_DEFAULTS[k]:
                    keep.pop(k, None)
            if not (keep.get("name") or "").strip():
                return {"ok": False, "error": "A brand needs a name"}
            self._stamp_assess_rules(cur)
            brands.save({**cur, **keep})
            if personas:
                d = tpl.load()
                have = {tpl.norm(p["name"]) for p in d["personas"]}
                for p in personas:
                    if p.get("name") and tpl.norm(p["name"]) not in have:
                        tpl.new_persona(d, p["name"], p.get("titles") or [], [])
                tpl.save(d)
        return {"ok": True}

    def _stamp_assess_rules(self, b):
        """改标准之前调用：给还没记过标准版本的已有结果记上当前版本（这版功能之前评的那些）。"""
        d = leads.load()
        todo = [w for w in ("mock", "real") if w not in d["assess_rules"] and any(x.get("assess") for x in self._lead_set(d, w))]
        for w in todo:
            d["assess_rules"][w] = brands.criteria_hash(b)
        if todo:
            leads.save(d)

    def save_criteria(self, fields):
        """④ 的标准：四个维度、A/B/C 定义、决策人。已有结果不动，点 Re-assess 才按新标准重评。"""
        with self._lock:
            if self._busy():
                return {"ok": False, "error": f"\"{self._job.label}\" is still running; wait for it or stop it first"}
            keep = {k: (fields.get(k) or "").strip() for k in ("dim_rules", "tier_rules", "decision_roles")}
            if not keep["dim_rules"] or not keep["tier_rules"]:
                return {"ok": False, "error": "The four dimensions and A / B / C definitions cannot be empty"}
            cur = brands.load()
            self._stamp_assess_rules(cur)
            brands.save({**cur, **keep})
        return {"ok": True}

    def start_brand_draft(self, website):
        if demo.active():
            return self._demo_job("Draft brand from website", "draft")
        website = (website or "").strip()
        if not brand_draft.domain_of(website):
            return {"ok": False, "error": "Enter the brand's website first"}

        def work(job, client):
            job.say(f"Reading {website} with web search (about $0.15-0.30). Nothing is saved until you press Save.")
            job.result = {"draft": brand_draft.draft(client, website)}
            job.done = 1
            job.say(f"Draft ready: {len(job.result['draft']['brand']['facts'])} sourced facts"
                    + (f"; {job.result['draft']['dropped']} left out because their source page was not opened" if job.result['draft']['dropped'] else ""))
        return self._start("Draft brand from website", 1, work)

    # ---------- campaign / 设置 ----------

    def new_campaign(self):
        with self._lock:
            if self._busy():
                return self.get_state()
            self._c = campaign.new_campaign()
            campaign.save(self._c)
        return self.get_state()

    def open_campaign(self, cid):
        with self._lock:
            if self._busy():
                return self.get_state()
            self._c = campaign.load(cid)
        return self.get_state()

    def save_settings(self, s):
        with self._lock:
            self._s = settings_mod.save(s)
            return self._s

    # ---------- ① 公司池 ----------

    def start_pull(self, size_codes, include_groups, departments, sections, excluded_divisions):
        size_codes = [x for x in (size_codes or []) if x in registry.SIZE_LABELS]
        if not size_codes:
            return {"ok": False, "error": "Tick at least one employee range"}
        departments = [d.strip().upper() for d in departments or [] if d.strip()]
        sections = [x for x in sections or [] if x in registry.SECTIONS]
        excluded = [d.strip() for d in excluded_divisions or [] if d.strip()]
        area = registry.area_label(departments)
        with self._lock:
            self._s = settings_mod.save({**self._s, "size_codes": size_codes, "include_groups": bool(include_groups),
                                         "departments": departments, "sections": sections, "excluded_divisions": excluded})
            if self._c.get("accounts"):
                # 已经查过联系人的 campaign 不覆盖池子，另开一个
                self._c = campaign.new_campaign()

        def work(job, _client):
            job.say(f"Pulling from the official company register: {area} + " + ", ".join(registry.SIZE_LABELS[x] for x in size_codes)
                    + " employees + " + (", ".join(registry.SECTIONS[x] for x in sections) if sections else "all sectors")
                    + (" (including group subsidiaries)" if include_groups else " (independent SMEs only)"))

            def progress(page, pages, kept):
                job.total, job.done = pages, page
                if page == 1 or page % 20 == 0 or page == pages:
                    job.say(f"Page {page}/{pages}, {kept} kept so far")
            res = registry.pull(size_codes, include_groups, departments, sections, excluded, progress=progress, cancel=job.cancel)
            with self._lock:
                c = self._c
                c["pool"] = res["pool"]
                c["pull"] = {"total_api": res["total_api"], "kept": len(res["pool"]), "skipped": res["skipped"],
                             "params": res["params"], "pulled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                             "complete_pull": not job.cancel.is_set()}
                campaign.save(c)
            job.result = {"kept": len(res["pool"]), "total_api": res["total_api"]}
            job.say(f"Done: {res['total_api']} companies in the register match; {len(res['pool'])} kept after removing "
                    f"those without an address in {area}" + (" and the excluded sectors" if excluded else ""))
        if demo.active():
            return self._demo_job("Pull company pool", "pull")
        return self._start("Pull company pool", 1, work)

    def pick_pool_file(self):
        import webview

        picked = webview.windows[0].create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=False,
            file_types=("Company list (*.xlsx;*.csv)", "All files (*.*)"))
        return str(picked[0]) if picked else ""

    def import_pool(self, path):
        """导入公司名单，加进当前公司池（同一家不重复）。已经查过联系人的 campaign 也可以加。"""
        try:
            rows = leads.read_table(path)
            items = registry.parse_import(rows)
        except (leads.LeadsError, registry.RegistryError, OSError) as e:
            return {"ok": False, "error": str(e)}
        with self._lock:
            c = self._c
            have = {x["siren"] for x in c.get("pool") or []}
            new = [x for x in items if x["siren"] not in have]
            c["pool"] = (c.get("pool") or []) + new
            c["pull"] = {**(c.get("pull") or {"total_api": 0, "skipped": 0, "params": {}}), "kept": len(c["pool"]),
                         "imported": (c.get("pull") or {}).get("imported", 0) + len(new),
                         "pulled_at": time.strftime("%Y-%m-%d %H:%M:%S"), "complete_pull": True}
            campaign.save(c)
        return {"ok": True, "read": len(items), "added": len(new), "total": len(c["pool"])}

    # ---------- ① 已有客户名单（排除用，app/clients_list.py）----------

    def get_clients_list(self):
        with self._lock:
            d = clients_list.load()
            return {"items": d["items"], "updated_at": d.get("updated_at", ""),
                    "excluded": clients_list.excluded_sirens(self._c.get("pool") or [], d)}

    def pick_clients_file(self):
        import webview

        picked = webview.windows[0].create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=False,
            file_types=("Client list (*.xlsx;*.csv;*.txt)", "All files (*.*)"))
        return str(picked[0]) if picked else ""

    def import_clients(self, path, text, mode):
        """path 或 text 二选一；mode = append / replace。"""
        try:
            items = clients_list.parse_file(path) if path else clients_list.parse_text(text or "")
        except (clients_list.ClientsError, OSError) as e:
            return {"ok": False, "error": str(e)}
        if not items:
            return {"ok": False, "error": "No company names found (the first Excel / CSV row can be a header: company name, SIREN)"}
        from pathlib import Path as _P
        source = f"Imported: {_P(path).name}" if path else "Imported: pasted"
        with self._lock:
            d = clients_list.merge(clients_list.load(), items, "replace" if mode == "replace" else "append", source)
            clients_list.save(d)
        res = self.get_clients_list()
        return {"ok": True, "read": len(items), "total": len(res["items"]), "excluded": len(res["excluded"])}

    def remove_client(self, index):
        with self._lock:
            d = clients_list.load()
            if 0 <= int(index) < len(d["items"]):
                d["items"].pop(int(index))
                clients_list.save(d)
        return self.get_clients_list()

    def _allowed_order(self, order):
        """去掉不在池子里的、在已有客户名单里的。"""
        pool = {x["siren"]: x for x in self._c.get("pool") or []}
        excluded = set(clients_list.excluded_sirens(list(pool.values()), clients_list.load(), self._c["accounts"]))
        return pool, [s for s in (order or []) if s in pool and s not in excluded]

    # ---------- ② 联系人（LinkedIn）----------

    @staticmethod
    def _li_pending(a) -> bool:
        """还没在 LinkedIn 上找过的：没查过、出错的、以前只用网页搜索查过又没找到的（v2 早期数据）。"""
        if a is None:
            return True
        if a.get("removed"):
            return False
        if a.get("status") == "error":
            return True
        return a.get("status") == "no_contact" and not a.get("linkedin_search") and not a.get("web")

    def start_find_linkedin(self, order, mode, target, batch, max_pages):
        """mode = target（找到 N 家就停）/ all（处理全部，每批最多 batch 家）。order = ① 筛选后（或勾选）的顺序。"""
        from app import linkedin_check

        mode = "all" if mode == "all" else "target"
        target = int(target or self._s["target"])
        batch = int(batch or self._s.get("batch_size", 30))
        max_pages = int(max_pages or self._s.get("linkedin_max_pages", 100))
        with self._lock:
            self._s = settings_mod.save({**self._s, "find_mode": mode, "target": target, "batch_size": batch,
                                         "linkedin_max_pages": max_pages})
            c = self._c
            if not c.get("pool"):
                return {"ok": False, "error": "The company pool is empty; pull it in step ① first"}
            pool, order = self._allowed_order(order)
            roles = tpl.search_roles(tpl.load())  # persona = 搜索单位
        if not order:
            return {"ok": False, "error": "No companies left after filtering (loosen the filters in step ①)"}
        limit = batch if mode == "all" else max(self._s.get("max_tries", 40), target * 4)

        def work(job, client):
            left = len(fill.candidates(order, c["accounts"], self._li_pending))
            done_before = fill.completed_count(c["accounts"])
            job.total = limit
            job.say((f"Mode: stop after {target} companies with a contact ({done_before} so far)") if mode == "target"
                    else f"Mode: all, up to {batch} in this batch")
            job.say(f"Searching in the order of ①: {left} not yet searched on LinkedIn; 5–10 s between pages, at most {max_pages} pages this run")
            br = linkedin_check.Browser(max_pages, cancel=job.cancel, say=job.say)

            def usage(r):
                with self._lock:
                    campaign.add_usage(c, r.model, r.input_tokens, r.output_tokens, 0, r.seconds)

            clients = clients_list.load()

            def find(siren):
                acc = linkedin_check.find_on_linkedin(client, br, pool[siren], roles, usage)
                return clients_list.mark_if_client(acc, clients)

            def on_result(siren, acc, err):
                name = pool[siren]["name"]
                with self._lock:
                    if err is not None:
                        c["accounts"][siren] = {"siren": siren, "status": "error", "error": f"{type(err).__name__}: {err}",
                                                "display_name": linkedin_check.search_name(pool[siren]),
                                                "contacts": [], "primary_contact": -1}
                    else:
                        c["accounts"][siren] = acc
                    campaign.save(c)
                    total = fill.completed_count(c["accounts"])
                job.done += 1
                if err is not None:
                    job.say(f"{name}: error {type(err).__name__}: {err}")
                elif acc["status"] == "client":
                    job.say(f"⊘ {name}: existing client (brand name matches \"{acc['client_match']}\" on the list); skipped and excluded")
                elif acc["status"] == "complete":
                    ct = research.primary(acc)
                    job.say(f"✓ {acc['display_name']}: {ct['name']} ({ct['title']})"
                            + (", LinkedIn shows only the last-name initial" if ct.get("abbreviated") else "")
                            + f" — {total} with a contact")
                elif not acc["linkedin_search"]["queries"]:
                    job.say(f"– {name}: registered name is not searchable on LinkedIn (too short or too long), skipped; select it for web fill-in")
                else:
                    job.say(f"✗ {acc['display_name']}: no current person in a target role on LinkedIn ({len(acc['linkedin_search']['queries'])} searches)")

            try:
                rep = fill.run_fill(order, c["accounts"], target if mode == "target" else None, limit, find,
                                    concurrency=1, on_result=on_result, cancel=job.cancel, pending=self._li_pending,
                                    stop_on=(linkedin_check.Blocked, linkedin_check.BudgetExhausted))
            finally:
                pages = br.pages
                br.close()
            if rep["reason"] == "stopped" and rep["stopped"] == "BudgetExhausted":
                rep["stopped"] = fill.STOP_USER if job.cancel.is_set() else f"page limit of {max_pages} reached"
            if rep["reason"] == "stopped" and rep["stopped"].startswith(linkedin_check.BLOCKED_PREFIX):
                job.error = rep["stopped"]
            rep.update({"summary": fill.summary({**rep, "pages": pages}, "LinkedIn"),
                        "at": time.strftime("%Y-%m-%d %H:%M:%S"), "pages": pages, "mode": mode, "channel": "linkedin"})
            with self._lock:
                c["reports"].append(rep)
                campaign.save(c)
            job.result = rep
            job.say(rep["summary"])
        label = f"Find contacts on LinkedIn (stop at {target})" if mode == "target" else f"Find contacts on LinkedIn (batch of {batch})"
        if demo.active():
            return self._demo_job(label, "find", order=order, limit=limit, target=target if mode == "target" else None)
        return self._start(label, limit, work)

    def start_web_enrich(self, sirens):
        """LinkedIn 上没找到的公司，用户勾选后用网页搜索补充（gpt-6-sol，约 $0.27/家），找到名字再回 LinkedIn 确认在职。"""
        from app import linkedin_check

        with self._lock:
            c = self._c
            pool, sirens = self._allowed_order(sirens)
            sirens = [s for s in sirens if (c["accounts"].get(s) or {}).get("status") != "complete"]
            roles = tpl.search_roles(tpl.load())  # persona = 搜索单位
            max_pages = int(self._s.get("linkedin_max_pages", 100))
        if not sirens:
            return {"ok": False, "error": "Select the companies to fill in first (only those without a contact)"}
        prices = load_settings()["prices"]

        def work(job, client):
            job.total = len(sirens)
            job.say(f"Web fill-in for {len(sirens)} companies (about $0.27 each); names found are then confirmed on LinkedIn")
            rep = {"tried": 0, "found": 0, "linkedin_confirmed": 0, "no_contact": 0, "errors": 0, "stopped": ""}
            br = None

            def usage(r):
                with self._lock:
                    campaign.add_usage(c, r.model, r.input_tokens, r.output_tokens, 0, r.seconds)
            try:
                for s in sirens:
                    if job.cancel.is_set():
                        rep["stopped"] = fill.STOP_USER
                        break
                    old = c["accounts"].get(s) or {}
                    try:
                        acc = research.find_contact(client, pool[s], roles, prices)
                    except llm.LLMError as e:
                        rep["errors"] += 1
                        job.say(f"{pool[s]['name']}: web search error {e}")
                        continue
                    k = acc["cost"]
                    with self._lock:
                        campaign.add_usage(c, load_settings()["search_model"], k["input_tokens"], k["output_tokens"],
                                           k["searches"], k["seconds"])
                    acc["linkedin_search"] = old.get("linkedin_search")
                    acc["web"] = {"at": time.strftime("%Y-%m-%d %H:%M"), "status": acc["status"]}
                    acc["source"] = "web"
                    rep["tried"] += 1
                    job.done += 1
                    if acc["status"] == "complete":
                        rep["found"] += 1
                        try:
                            if br is None:
                                br = linkedin_check.Browser(max_pages, cancel=job.cancel, say=job.say)
                            acc = linkedin_check.check_account(client, br, pool[s], acc, roles, usage, allow_replace=False)
                            if acc.get("linkedin_result") == "current":
                                acc["source"] = "web+linkedin"
                                rep["linkedin_confirmed"] += 1
                        except linkedin_check.Blocked as e:
                            rep["stopped"] = str(e)
                            job.error = str(e)
                        except linkedin_check.BudgetExhausted:
                            pass
                        except Exception as e:  # noqa: BLE001 — LinkedIn 确认失败不影响网页结果
                            job.say(f"LinkedIn check error: {type(e).__name__}: {e}")
                        ct = research.primary(acc)
                        clients_list.mark_if_client(acc, clients_list.load())
                        if acc["status"] == "client":
                            rep["found"] -= 1
                            rep.setdefault("clients", 0)
                            rep["clients"] += 1
                            job.say(f"⊘ {pool[s]['name']}: brand name \"{acc['display_name']}\" matches existing client \"{acc['client_match']}\"; skipped")
                        else:
                            job.say(f"✓ {acc['display_name']}: {ct['name']} ({ct['title']})"
                                    + (", confirmed current on LinkedIn" if acc["source"] == "web+linkedin" else ", not confirmed on LinkedIn (web source only)"))
                    else:
                        rep["no_contact"] += 1
                        job.say(f"✗ {acc['display_name']}: no sourced named contact on the web either")
                    with self._lock:
                        c["accounts"][s] = acc
                        campaign.save(c)
                    if rep["stopped"]:
                        break
            finally:
                if br is not None:
                    br.close()
            with self._lock:
                total = fill.completed_count(c["accounts"])
                target = self._s["target"]
                rep.update({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "completed_total": total, "target": target,
                            "missing": max(0, target - total), "channel": "web"})
                rep["summary"] = fill.web_summary({**rep, "completed_total": total, "target": target})
                c["reports"].append(rep)
                campaign.save(c)
            job.result = rep
            job.say(rep["summary"])
        if demo.active():
            return self._demo_job("Web fill-in", "web", order=sirens)
        return self._start("Web fill-in", len(sirens), work)

    def remove_account(self, siren, removed):
        with self._lock:
            a = self._c["accounts"].get(siren)
            if a:
                a["removed"] = bool(removed)
                campaign.save(self._c)
        return self.get_state()

    def update_contact(self, siren, patch):
        """人工改：confirmed（在 LinkedIn 上确认过）、primary（换主联系人）、name / title（改了记为人工）。"""
        with self._lock:
            a = self._c["accounts"].get(siren)
            if not a:
                return self.get_state()
            if "primary" in patch:
                a["primary_contact"] = int(patch["primary"])
            i = int(patch.get("index", a.get("primary_contact", -1)))
            cs = a.setdefault("contacts", [])
            if i == -1 and ("name" in patch or "title" in patch):
                first = tpl.search_roles(tpl.load()) or [{"id": ""}]
                cs.append({"name": "", "title": "", "role": first[0]["id"], "source_url": "",
                           "check": "missing", "via_linkedin": False, "confirmed": False})
                i = len(cs) - 1
                a["primary_contact"] = i
                a["source"] = "manual"
            if 0 <= i < len(cs):
                ct = cs[i]
                for k in ("name", "title"):
                    if k in patch:
                        ct[k] = (patch[k] or "").strip()
                        ct["check"] = "manual" if ct.get("name") else "missing"
                if "role" in patch:
                    ct["role"] = patch["role"]
                if "confirmed" in patch:
                    ct["confirmed"] = bool(patch["confirmed"])
            role_ids = tpl.role_ids(tpl.load())
            if a.get("status") in ("complete", "no_contact"):
                a["status"] = "complete" if research.is_complete(a, role_ids) else "no_contact"
            campaign.save(self._c)
        return self.get_state()

    # ---------- ③ persona 与外联模板（app/templates.py；品牌目录的 templates.json）----------

    def get_templates(self):
        with self._lock:
            d = tpl.load()
            return {"data": d, "custom_vars": tpl.custom_vars(d),
                    "checks": {p["id"]: tpl.check(p, d) for p in d["personas"]},
                    "vars": {t["id"]: tpl.var_info(tpl.find_vars(t.get("subject"), t.get("note"), t.get("body")), d["variables"])
                             for p in d["personas"] for t in p["templates"]},
                    "builtin": [{"field": f, "name": n, "label": tpl.FIELD_LABELS[f]} for f, n in tpl.INSERT_NAMES.items()],
                    "limits": {"note_free": tpl.NOTE_LIMIT_FREE, "note_premium": tpl.NOTE_LIMIT_PREMIUM,
                               "inmail": tpl.INMAIL_LIMIT}}

    def add_variable(self, name):
        """③「变量」里新增一个自定义变量（和内置字段、已有变量重名的不加）。"""
        name = (name or "").strip().strip("[]{} ")
        if not tpl.norm(name):
            return {"ok": False, "error": "A variable name needs letters or digits"}
        if tpl.classify(name):
            return {"ok": False, "error": f"[{name}] is filled automatically per contact; no need to add it"}
        with self._lock:
            d = tpl.load()
            if any(tpl.norm(n) == tpl.norm(name) for n in tpl.custom_vars(d)):
                return {"ok": False, "error": f"[{name}] already exists"}
            d.setdefault("variables", {})[name] = ""
            tpl.save(d)
        return {"ok": True, "templates": self.get_templates()}

    def delete_variable(self, name):
        """③「变量」里删一个自定义变量；模板里用到的占位一起去掉（前端已确认）。"""
        with self._lock:
            d = tpl.load()
            n = tpl.remove_var(d, name or "")
            tpl.save(d)
        return {"ok": True, "templates_changed": n, "templates": self.get_templates()}

    def save_templates(self, data):
        if not isinstance(data, dict) or not isinstance(data.get("personas"), list):
            return {"ok": False, "error": "Invalid template data"}
        with self._lock:
            for p in data["personas"]:
                p["titles"] = [t.strip() for t in p.get("titles") or [] if t.strip()]
            tpl.save({"personas": data["personas"], "variables": data.get("variables") or {}})
        return self.get_templates()

    def pick_template_file(self):
        import webview

        picked = webview.windows[0].create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=False,
            file_types=("Templates (*.txt;*.md;*.docx)", "All files (*.*)"))
        return str(picked[0]) if picked else ""

    def parse_templates(self, path, text):
        """识别，不写入：返回候选，前端确认 persona / 触达类型后 import_templates。"""
        try:
            raw = tpl.read_file(path) if path else (text or "")
        except (tpl.TemplatesError, OSError) as e:
            return {"ok": False, "error": str(e)}
        cands = tpl.parse(raw)
        if not cands:
            return {"ok": False, "error": "No templates detected (each template usually has a \"Subject:\" line; separate blocks with a \"Persona 1: …\" line or =====)"}
        with self._lock:
            d = tpl.load()
            for c in cands:
                p = tpl.find_persona(d, c["persona_name"])
                c["persona_id"] = p["id"] if p else ""
                c["duplicate"] = bool(p and tpl.is_duplicate(p, c))
                c["var_info"] = tpl.var_info(c["vars"], d["variables"])
        from pathlib import Path as _P
        return {"ok": True, "cands": cands, "source": f"Imported: {_P(path).name}" if path else "Imported: pasted"}

    def import_templates(self, cands, source):
        """cands：前端确认过的候选（persona_id 为空 = 按 persona_name 新建）。"""
        added = skipped = 0
        with self._lock:
            d = tpl.load()
            new_ids = {}
            for c in tpl.merge_parts([c for c in cands or [] if c.get("touch") in tpl.PARTS]):
                if not ((c.get("body") or "").strip() or (c.get("note") or "").strip()):
                    skipped += 1
                    continue
                pid = c.get("persona_id") or new_ids.get(tpl.norm(c.get("persona_name")), "")
                t = tpl.add_template(d, c, source or "Imported", persona_id=pid)
                if t is None:
                    skipped += 1
                    continue
                added += 1
                owner = next(p for p in d["personas"] if t in p["templates"])
                new_ids.setdefault(tpl.norm(c.get("persona_name")), owner["id"])
            tpl.save(d)
        return {"ok": True, "added": added, "skipped": skipped, "templates": self.get_templates()}

    def get_personalized(self):
        """③「每家公司的邮件」：② 完成的公司，按联系人的职位套 persona 的模板。"""
        with self._lock:
            accs = export.final_accounts(self._c)
            rows = tpl.personalize(accs, tpl.load(), research.primary)
            names = {a["siren"]: a.get("display_name") or "" for a in accs}
            for r in rows:
                r["display_name"] = names.get(r["siren"], "")
            return rows

    def set_outreach_vars(self, siren, vals):
        """每家公司手动改填进邮件的公司名 / 名 / 姓 / 职位（空 = 用 LinkedIn 上的），
        以及手动选的 persona（persona_id 空 = 按联系人职位自动归类）。只改传进来的键。"""
        with self._lock:
            a = self._c["accounts"].get(siren)
            if not a:
                return self.get_personalized()
            v = dict(a.get("outreach_vars") or {})
            for k in ("company", "first_name", "last_name", "title", "persona_id"):
                if k in (vals or {}):
                    v[k] = (vals[k] or "").strip()
            a["outreach_vars"] = {k: x for k, x in v.items() if x}
            campaign.save(self._c)
        return self.get_personalized()

    # ---------- ④ 线索分档 ----------

    def _real_accounts(self):
        c = self._c
        accs = [a for a in c["accounts"].values() if a.get("status") == "complete" and not a.get("removed")]
        order = {x["siren"]: i for i, x in enumerate(c.get("pool") or [])}
        return sorted(accs, key=lambda a: order.get(a["siren"], 10 ** 6)), {x["siren"]: x for x in c.get("pool") or []}

    def _lead_set(self, d, which):
        if which == "real":
            accs, pool = self._real_accounts()
            return leads.real_leads(accs, pool, d["real"],
                                    lambda a: tpl.account_vars(a, research.primary(a))["company"],
                                    registry.area_label(self._s.get("departments")))
        return d["mock"]

    def _set_lead(self, d, which, lid, **fields):
        if which == "real":
            d["real"].setdefault(lid, {}).update(fields)
            return
        for x in d["mock"]:
            if x["id"] == lid:
                x.update(fields)

    def get_leads(self):
        with self._lock:
            b = brands.load()
            d = leads.load()
            out = {w: leads.ranked(self._lead_set(d, w), d["start_with"].get(w)) for w in ("mock", "real")}
            usd = sum(c.get("usd", 0) for w in ("mock", "real") for x in out[w] for c in x.get("calls") or [])
            usd += sum(c.get("usd", 0) for calls in d["assess_calls"].values() for c in calls)
            return {"dims": leads.DIM_LABELS, "status_labels": leads.STATUS_LABELS, "mock": out["mock"],
                    "real": out["real"], "assess_calls": d["assess_calls"], "start_with": d["start_with"],
                    "rules": {"dims": b["dim_rules"], "tiers": b["tier_rules"], "roles": b["decision_roles"], "facts": b["facts"]},
                    "stale": {w: d["assess_rules"].get(w, brands.criteria_hash(b)) != brands.criteria_hash(b) for w in ("mock", "real")},
                    "brand": {**{k: b[k] for k in ("id", "name", "setup_label", "report_notes")}, "is_demo": b.get("is_demo", False)},
                    "has_seed": leads.has_seed(), "area": registry.area_label(self._s.get("departments")),
                    "usd": round(usd, 2)}

    def pick_leads_file(self):
        import webview

        picked = webview.windows[0].create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=False,
            file_types=("Lead list (*.xlsx;*.csv;*.txt)", "All files (*.*)"))
        return str(picked[0]) if picked else ""

    def import_leads(self, path, text):
        """换一份线索名单（粘贴的表格或 .xlsx / .csv）；path 和 text 都空 = 恢复品牌自带的名单。旧的补充 / 评估结果清掉。"""
        try:
            rows = leads.read_file(path) if path else (leads.parse_text(text) if (text or "").strip() else leads.seed())
        except (leads.LeadsError, OSError) as e:
            return {"ok": False, "error": str(e)}
        if not rows:
            return {"ok": False, "error": "This brand has no saved lead list to restore"}
        with self._lock:
            d = leads.load()
            d["mock"] = rows
            d["assess_calls"].pop("mock", None)
            d["start_with"].pop("mock", None)
            d["assess_rules"].pop("mock", None)
            leads.save(d)
        return {"ok": True, "count": len(rows)}

    def get_call(self, raw):
        """一次 AI 调用的原样请求和输出（品牌目录 raw/*.json），④ 的「Prompt 与输出」用。"""
        c = lead_ai.read_call(raw)
        return {"ok": True, **c} if c else {"ok": False, "error": "Raw record for this call not found"}

    def _lead_job(self, which, label, pick, run_one, per_usd):
        if not brands.load()["offer"]:
            return {"ok": False, "error": "Fill in what this brand sells in the Brand tab first"}
        with self._lock:
            d = leads.load()
            todo = pick(d)
        if not todo:
            return {"ok": False, "error": "Nothing to process (contact enrichment only runs for tier A leads with a verified identity and no contact yet)"}
        prices = load_settings()["prices"]

        def work(job, client):
            job.total = len(todo)
            job.say(f"{label}: {len(todo)} lead(s), about ${per_usd} each")
            for x in todo:
                if job.cancel.is_set():
                    job.say("Stopped")
                    break
                try:
                    msg = run_one(client, x, prices, which)
                except llm.LLMError as e:
                    msg = f"✗ {x['name']}: error {e}"
                job.say(msg)
                job.done += 1
            job.result = {"summary": f"{label} finished: {job.done}/{job.total}"}
        return self._start(label, len(todo), work)

    def _save_call(self, which, x, call, **fields):
        with self._lock:
            d = leads.load()
            cur = next((y for y in self._lead_set(d, which) if y["id"] == x["id"]), {})
            self._set_lead(d, which, x["id"], calls=(cur.get("calls") or []) + [call], **fields)
            leads.save(d)

    def start_lead_enrich(self, which, ids=None):
        """AI 补充公司信息（gpt-6-sol + web search）。默认只跑还没补充过的；ids 给了就重跑这几条。"""
        if demo.active():
            return self._demo_job("Enrich accounts (AI)", "enrich", which=which, ids=ids)
        def pick(d):
            rows = self._lead_set(d, which)
            return [x for x in rows if (x["id"] in ids if ids else not x.get("enrich"))]

        def one(client, x, prices, which):
            e, call = lead_ai.enrich_account(client, x, prices)
            self._save_call(which, x, call, enrich=e)
            n = sum(1 for k in ("website", "linkedin", "size", "positioning", "current_setup")
                    if (e.get(k) or {}).get("check") == "verified") + sum(1 for ev in e.get("events") or [] if ev["check"] == "verified")
            if e["match"] == "exact":
                return f"✓ {x['name']}: identity verified, {n} facts checked (${call['usd']:.2f})"
            rej = "; rejected " + ", ".join(r["name"] for r in e["rejected"][:3]) if e["rejected"] else ""
            return f"✗ {x['name']}: {'possible match only' if e['match'] == 'possible' else 'no verifiable match'}{rej} (${call['usd']:.2f})"
        return self._lead_job(which, "Enrich accounts (AI)", pick, one, 0.27)

    def start_lead_contacts(self, which, ids=None):
        """A 档、还没有联系人的线索：AI 补充联系人（真实公司在 ② 已经有了，不再查）。ids 给了就只跑这几条（演示用）。"""
        if demo.active():
            return self._demo_job("Enrich contacts (AI)", "contacts", which=which, ids=ids)
        def pick(d):
            rows = self._lead_set(d, which)
            if ids:
                return [x for x in rows if x["id"] in ids and (x.get("enrich") or {}).get("match") == "exact"]
            # 身份没核实（match ≠ exact）的不找：实测会找到名字相近的别家公司的人（Coworkia → Coworkea 的老板）
            return [x for x in rows if leads.tier(x) == "A" and leads.status(x) == "contacts" and not x.get("contacts")]

        def one(client, x, prices, which):
            c, call = lead_ai.find_contacts(client, x, prices)
            self._save_call(which, x, call, contacts=c)
            ok = [p for p in c["people"] if p["check"] == "verified"]
            return (f"✓ {x['name']}: {ok[0]['name']} ({ok[0]['title']})" if ok
                    else f"✗ {x['name']}: no sourced contact found") + f" (${call['usd']:.2f})"
        return self._lead_job(which, "Enrich contacts (AI)", pick, one, 0.27)

    def start_lead_assess(self, which):
        """AI 评估与分档（gpt-6-luna，两次调用，整组一起）：先按 4 个维度写亮点 / 缺点 / 缺口，再统一分 A / B / C。"""
        if demo.active():
            return self._demo_job("Assess & prioritise (AI)", "assess", which=which)
        if not brands.load()["offer"]:
            return {"ok": False, "error": "Fill in what this brand sells in the Brand tab first"}
        with self._lock:
            d = leads.load()
            rows = self._lead_set(d, which)
        if not rows:
            return {"ok": False, "error": "No leads"}
        prices = load_settings()["prices"]

        def work(job, client):
            job.total = 2
            job.say(f"Assess & prioritise: {len(rows)} leads together (assess 4 dimensions, then tier the whole list)")
            res, start, calls = lead_ai.assess_and_prioritize(client, rows, prices, which,
                                                              say=lambda m: (job.say(m), setattr(job, "done", job.done + 1)))
            with self._lock:
                d = leads.load()
                for x in rows:
                    self._set_lead(d, which, x["id"], assess=res.get(x["id"]))
                d["assess_calls"][which] = calls
                d["start_with"][which] = start
                d["assess_rules"][which] = brands.criteria_hash(brands.load())
                leads.save(d)
            n = {t: sum(1 for a in res.values() if a["tier"] == t) for t in "ABC"}
            job.result = {"summary": f"Assess & prioritise finished: A {n['A']} · B {n['B']} · C {n['C']}"
                                     + (f" ({len(rows) - len(res)} not returned by the model)" if len(res) < len(rows) else "")}
        return self._start("Assess & prioritise (AI)", 2, work)

    def export_part2(self):
        with self._lock:
            p = export_part2.export(self.get_leads())
        return {"ok": True, "path": str(p)}

    # ---------- 后台任务 ----------

    def _start(self, label, total, work, offline=False):
        # Fail closed: a demo action must explicitly select the offline runner.
        if demo.active() and not offline:
            return {"ok": False, "error": "Live requests are disabled in demo mode"}
        with self._lock:
            if self._job and self._job.running:
                return {"ok": False, "error": f"\"{self._job.label}\" is still running; wait for it or stop it first"}
            job = self._job = _Job(label, total)
        conf = load_settings()

        def run():
            client = None
            try:
                if not offline:
                    client = llm.Client(conf)
                work(job, client)
            except (llm.LLMError, registry.RegistryError, RuntimeError) as e:
                job.error = str(e)
                job.say(f"Error: {e}")
            except Exception as e:  # noqa: BLE001 — 后台线程的异常必须接住，不然界面一直转圈
                job.error = f"{type(e).__name__}: {e}"
                job.say(f"Program error: {job.error}")
                traceback.print_exc()
            finally:
                snap = client.meter.snapshot(conf["prices"]) if client else {"calls": 0}
                if snap["calls"]:
                    job.say(f"AI usage: {snap['calls']} calls, {snap['searches']} searches, about ${snap['usd']:.3f}")
                job.running = False
                job.finished = time.time()
        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    # ---------- 导出 / 外部 ----------

    def export_xlsx(self):
        with self._lock:
            p = export.export_xlsx(self._c, self._s)
        return {"ok": True, "path": str(p)}

    def export_md(self):
        with self._lock:
            p = export.export_md(self._c, self._s, load_settings()["prices"])
        return {"ok": True, "path": str(p)}

    def open_path(self, path):
        try:
            os.startfile(path or str(brands.exports_dir()))
            return True
        except OSError as e:
            print(f"Cannot open {path}: {e}")
            return False

    def open_url(self, url):
        if demo.active():
            return False
        if url and url.startswith(("http://", "https://")):
            webbrowser.open(url)
            return True
        return False

    def linkedin_search(self, name, company):
        if demo.active():
            return False
        q = quote(f"{name or ''} {company or ''}".strip())
        webbrowser.open(f"https://www.linkedin.com/search/results/people/?keywords={q}")
        return True

    def get_ui_preferences(self):
        from app import ui_preferences
        return ui_preferences.load()

    def save_ui_preferences(self, language):
        from app import ui_preferences
        with self._lock:
            return ui_preferences.save(language)

    # 使用说明的自定义版放这里（data/ 不进仓库）；有就优先用，没有用项目根目录的默认版
    GUIDE_DIR = None

    @classmethod
    def _playbook_paths(cls, language):
        from app.config import DATA_DIR, ROOT_DIR
        filename = "PLAYBOOK.zh.md" if language == "zh" else "PLAYBOOK.md"
        return ROOT_DIR / filename, (cls.GUIDE_DIR or DATA_DIR / "guide") / filename

    @staticmethod
    def _render_playbook(text):
        import markdown
        return markdown.markdown(text, extensions=["tables", "sane_lists"])

    def get_playbook_source(self, language="en"):
        """编辑框用的 markdown 原文；custom = 是否已有自定义版。"""
        default, custom = self._playbook_paths(language)
        is_custom = custom.is_file()
        try:
            text = (custom if is_custom else default).read_text(encoding="utf-8")
        except OSError:
            text = ""
        return {"text": text, "custom": is_custom}

    def get_playbook(self, language="en"):
        """顶栏「？使用说明」：PLAYBOOK.md → HTML（页面上不放大段说明，都写在这里）。"""
        default, custom = self._playbook_paths(language)
        try:
            text = (custom if custom.is_file() else default).read_text(encoding="utf-8")
        except OSError as e:
            return f"<p>Cannot read PLAYBOOK.md: {e}</p>"
        return self._render_playbook(text)

    def save_playbook(self, language, text):
        """保存自定义版（只写 data/guide，不动项目里的默认版）。"""
        _, custom = self._playbook_paths(language)
        custom.parent.mkdir(parents=True, exist_ok=True)
        custom.write_text(text or "", encoding="utf-8")
        return self._render_playbook(text or "")

    def reset_playbook(self, language="en"):
        """恢复默认 = 删掉自定义版。"""
        _, custom = self._playbook_paths(language)
        custom.unlink(missing_ok=True)
        return self.get_playbook(language)

    def copy(self, text):
        try:
            return clipboard.set_text(text or "")
        except Exception as e:
            print(f"Copy failed: {e}")
            return False
