"""前端静态文件的护栏。

起因：`.modal { display: flex }` 这条 class 规则的优先级盖过了浏览器默认的
`[hidden] { display: none }`，于是删除确认框从打开应用起就一直挂在屏幕上——空白的框
盖住整个便签，顶栏的退出也点不到，看起来就是应用卡死。JS 里的 `el.x.hidden = true`
照样是 true，所以当时靠 hidden 属性做的断言全都通过了，没发现问题。
这里直接检查 CSS 本身：凡是靠 hidden 属性控制显隐的元素，它的 class 只要设了
display，就必须另有一条 `[hidden]` 规则把它关回去。
"""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "style.css").read_text(encoding="utf-8")


def _classes_toggled_by_hidden() -> set:
    classes = set()
    for tag in re.findall(r"<[a-z]+[^>]*\bhidden\b[^>]*>", HTML):
        m = re.search(r'class="([^"]+)"', tag)
        if m:
            classes.update(m.group(1).split())
    return classes


def _rules():
    return re.findall(r"([^{}]+)\{([^{}]*)\}", CSS)


def test_html_has_elements_toggled_by_hidden():
    # 护栏本身要有东西可护，不然这个测试会永远“通过”
    assert _classes_toggled_by_hidden()


def test_classes_toggled_by_hidden_do_not_override_display_none():
    offenders = []
    for cls in _classes_toggled_by_hidden():
        sets_display = [
            sel.strip() for sel, body in _rules()
            # 用 (?![\w-]) 而不是 \b：\b 在 ".pop" 后面碰到 "-" 也算边界，
            # 会把 .pop-item 这种完全不相干的 class 误判成 .pop
            if re.search(rf"\.{re.escape(cls)}(?![\w-])", sel)
            and "[hidden]" not in sel
            and re.search(r"(^|[;{\s])display\s*:", body)
        ]
        has_hidden_rule = any(
            re.search(rf"\.{re.escape(cls)}\[hidden\]", sel)
            and re.search(r"display\s*:\s*none", body)
            for sel, body in _rules()
        )
        if sets_display and not has_hidden_rule:
            offenders.append((cls, sets_display))
    assert not offenders, (
        "这些 class 设了 display，会盖过 [hidden]{display:none}，"
        f"需要补一条 .<class>[hidden]{{display:none}}：{offenders}"
    )


def _ids_toggled_by_hidden() -> set:
    """按 id 写样式、又靠 hidden 显隐的元素（#now-line、#toast……）同一个道理。
    JS 里会动态设 hidden 的 id 也算上。"""
    ids = set()
    for tag in re.findall(r"<[a-z]+[^>]*\bhidden\b[^>]*>", HTML):
        m = re.search(r'id="([^"]+)"', tag)
        if m:
            ids.add(m.group(1))
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    ids.update(re.findall(r'\$\("#([\w-]+)"\)\.hidden\s*=', js))
    return ids


def test_ids_toggled_by_hidden_do_not_override_display_none():
    ids = _ids_toggled_by_hidden()
    assert ids
    offenders = []
    for id_ in ids:
        sets_display = any(
            re.search(rf"#{re.escape(id_)}(?![\w-])", sel) and "[hidden]" not in sel
            and re.search(r"(^|[;{\s])display\s*:", body)
            for sel, body in _rules()
        )
        has_hidden_rule = any(
            re.search(rf"#{re.escape(id_)}\[hidden\]", sel) and re.search(r"display\s*:\s*none", body)
            for sel, body in _rules()
        )
        if sets_display and not has_hidden_rule:
            offenders.append(id_)
    assert not offenders, f"这些 id 设了 display，要补 #<id>[hidden]{{display:none}}：{offenders}"

