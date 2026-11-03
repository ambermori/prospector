"""界面全英文（2026-10-11 用户要求：按「使用者不懂中文」来做）。

使用者看得到的地方不能有中日韩字符：index.html / app.js（注释除外）、PLAYBOOK.md、app/*.py 里的字符串字面量
（docstring 和注释是给开发者看的，可以留中文）。
"""
import io
import re
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CJK = re.compile(r"[　-〿㐀-䶿一-鿿＀-￯]")


def _strip_js_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return "\n".join(re.sub(r"(^|[^:\\])//.*$", r"\1", line) for line in src.splitlines())


def _bad_lines(text: str) -> list:
    return [line.strip()[:100] for line in text.splitlines() if CJK.search(line)]


def test_static_ui_is_english():
    html = re.sub(r"<!--.*?-->", "", (ROOT / "app/static/index.html").read_text(encoding="utf-8"), flags=re.S)
    assert _bad_lines(html) == []
    assert _bad_lines(_strip_js_comments((ROOT / "app/static/app.js").read_text(encoding="utf-8"))) == []


def test_playbook_is_english():
    assert _bad_lines((ROOT / "PLAYBOOK.md").read_text(encoding="utf-8")) == []


def _python_strings(path: Path) -> list:
    """字符串字面量（含 f-string 的文字部分），跳过 docstring。"""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
    out = []
    for i, t in enumerate(toks):
        if t.type == tokenize.STRING:
            prev = next((p for p in reversed(toks[:i]) if p.type not in (tokenize.NL, tokenize.COMMENT)), None)
            if prev is None or prev.type in (tokenize.INDENT, tokenize.NEWLINE, tokenize.DEDENT, tokenize.ENCODING):
                continue  # 单独成句的字符串 = docstring
        elif t.type != getattr(tokenize, "FSTRING_MIDDLE", -1):
            continue
        if "i18n-ok" in lines[t.start[0] - 1] or (t.string[:1] in "rR" and not CJK.search(t.string.replace("：", ""))):
            continue  # 功能性的（认中文表头 / 正则里的全角冒号），使用者看不到
        if CJK.search(t.string):
            out.append(f"{path.name}:{t.start[0]}: {t.string.strip()[:80]}")
    return out


def test_python_user_strings_are_english():
    bad = []
    for p in sorted((ROOT / "app").glob("*.py")):
        bad += _python_strings(p)
    assert bad == []
