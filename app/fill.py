"""按顺序逐家找联系人的调度：找到目标家数就停，或者查到这一批的上限 / 池子查完 / 用户停止 / 被拦（LinkedIn 要验证）。

不调网络：真正找联系人的函数由调用方传进来（find(siren) -> account dict，status = complete / no_contact；
出错就抛异常）。测试用假的 find 验证停止条件和缺额统计。
- target=None 是「处理全部」模式：不按家数停，只按这一批的上限（max_tries）停，下次接着往下查。
- concurrency=1 时在当前线程里顺序跑（LinkedIn 用的 Playwright 同步 API 只能在打开它的线程里用）。
- stop_on 里的异常（LinkedIn 要验证、页面数到上限）会让整次运行停下，不算某一家出错。
没达到目标一定要在报告里写清楚缺几家。
"""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait


def is_client(name: str, client_keys: list) -> bool:
    """client_keys 是 research.norm_name 过的客户名。「GREENLY」「Greenly SAS」都算 Greenly。"""
    from app.research import norm_name
    n = norm_name(name)
    return any(k and (n == k or n.startswith(k + " ")) for k in client_keys)


def completed_count(accounts: dict) -> int:
    return sum(1 for a in accounts.values() if a.get("status") == "complete" and not a.get("removed"))


def _default_pending(a) -> bool:
    return a is None or (a.get("status") == "error" and not a.get("removed"))


def candidates(order: list, accounts: dict, pending=_default_pending) -> list:
    """还没查过的（默认：没查过，或者查过但出错的；移出的不再查）。"""
    return [s for s in order if pending(accounts.get(s))]


def run_fill(order, accounts, target, max_tries, find, concurrency=3, on_result=None, cancel=None,
             pending=_default_pending, stop_on=()) -> dict:
    before = completed_count(accounts)
    need = None if target is None else max(0, target - before)
    queue = candidates(order, accounts, pending)
    stats = {"tried": 0, "found": 0, "no_contact": 0, "errors": 0}
    stopped = ""
    if need == 0:
        return _report(target, before, stats, "already", len(queue))

    def room(in_flight=0):
        return (queue and stats["tried"] + in_flight < max_tries and not (cancel and cancel.is_set())
                and (need is None or stats["found"] + in_flight < need))

    def handle(s, acc=None, err=None):
        nonlocal stopped
        if err is not None and isinstance(err, stop_on):
            stopped = str(err) or type(err).__name__
            queue.insert(0, s)  # 这家没查完，下次再查
            return
        stats["tried"] += 1
        if err is not None:
            stats["errors"] += 1
        elif acc.get("status") == "complete":
            stats["found"] += 1
        else:
            stats["no_contact"] += 1
        if on_result:
            on_result(s, acc, err)

    if concurrency <= 1:
        while room() and not stopped:
            s = queue.pop(0)
            try:
                acc = find(s)
            except Exception as e:  # noqa: BLE001 — 单家出错不影响其它家
                handle(s, err=e)
                continue
            handle(s, acc)
    else:
        in_flight = {}
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            while True:
                while not stopped and room(len(in_flight)) and len(in_flight) < concurrency:
                    s = queue.pop(0)
                    in_flight[pool.submit(find, s)] = s
                if not in_flight:
                    break
                done, _ = wait(list(in_flight), return_when=FIRST_COMPLETED)
                for f in done:
                    s = in_flight.pop(f)
                    try:
                        acc = f.result()
                    except Exception as e:  # noqa: BLE001
                        handle(s, err=e)
                        continue
                    handle(s, acc)

    if need is not None and stats["found"] >= need:
        reason = "target"
    elif stopped:
        reason = "stopped"
    elif cancel and cancel.is_set():
        reason = "cancelled"
    elif queue and stats["tried"] >= max_tries:
        reason = "max_tries"
    else:
        reason = "pool_exhausted"
    rep = _report(target, before, stats, reason, len(queue))
    rep["stopped"] = stopped
    return rep


def _report(target, before, stats, reason, pool_left) -> dict:
    total = before + stats["found"]
    return {"target": target, "completed_before": before, **stats, "completed_total": total,
            "missing": 0 if target is None else max(0, target - total), "reason": reason, "pool_left": pool_left,
            "stopped": ""}


STOP_USER = "you clicked Stop"
REASONS = {"target": "target reached", "already": "target was already reached", "cancelled": STOP_USER,
           "max_tries": "this batch is done", "pool_exhausted": "every filtered company has been searched",
           "stopped": "forced to stop"}


def _n(k: int, word: str) -> str:
    return f"{k} {word}" if k == 1 else (f"{k} {word[:-1]}ies" if word.endswith("y") else f"{k} {word}s")


def head(total: int, target) -> str:
    if target is None:
        return f"{_n(total, 'company')} with a contact in total"
    return (f"With a contact: {total} / {target}" if total >= target
            else f"Only {total} / {target} companies have a contact, {target - total} short")


def summary(rep: dict, channel: str = "LinkedIn") -> str:
    """LinkedIn 找联系人那一轮的英文总结（rep 带 pages 时写上打开了几个页面）。迁移旧数据也用它重新生成。"""
    head_ = head(rep["completed_total"], rep["target"])
    body = (f"Searched {rep['tried']}: {rep['found']} with a named contact found on {channel}, {rep['no_contact']} not found, "
            f"{rep['errors']} errors. Stopped because: {REASONS.get(rep['reason'], rep['reason'])}"
            + (f" ({rep['stopped']})" if rep.get("stopped") else "") + "."
            + (f" {rep['pool_left']} not searched yet." if rep["target"] is None and rep["pool_left"] else "")
            + (f" Opened {rep['pages']} LinkedIn pages." if rep.get("pages") is not None else ""))
    if rep["missing"] == 0:
        return f"{head_}. {body}"
    tips = []
    if rep["reason"] in ("max_tries", "stopped", "cancelled"):
        tips.append("click again to continue (companies already searched are not repeated)")
    if rep["reason"] == "pool_exhausted" or rep["pool_left"] < 20:
        tips.append("loosen the filters in ① (more industries, no district limit), or pull again with 250–499 employees / group subsidiaries")
    if rep["no_contact"] and channel == "LinkedIn":
        tips.append("companies not found on LinkedIn can be selected for web fill-in")
    if rep["errors"]:
        tips.append("companies with errors are retried automatically next time")
    return f"{head_}. {body}" + (" Suggestions: " + "; ".join(tips) + "." if tips else "")


def web_summary(rep: dict) -> str:
    """「Fill in with web search」那一轮的英文总结。"""
    return (f"Web fill-in for {rep['tried']}: {rep['found']} with a named contact found "
            f"({rep.get('linkedin_confirmed', 0)} confirmed current on LinkedIn), {rep['no_contact']} not found, "
            f"{rep['errors']} errors."
            + (f" {rep['clients']} turned out to be existing clients (brand name differs from the registered name) and were excluded."
               if rep.get("clients") else "")
            + (f" Stopped early: {rep['stopped']}." if rep.get("stopped") else "")
            + f" {head(rep['completed_total'], rep['target'])}.")
