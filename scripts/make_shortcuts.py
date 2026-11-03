"""建桌面 + 开始菜单快捷方式（可以反复跑，幂等：同名的会被覆盖成最新的）。

    python scripts/make_shortcuts.py

不建开机自启。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import shortcuts  # noqa: E402

TASKS = (
    ("Desktop", shortcuts.create_desktop_shortcut),
    ("Start menu", shortcuts.create_start_menu_shortcut),
)


def main() -> int:
    failed = 0
    for label, action in TASKS:
        try:
            used = action()
        except Exception as e:
            print(f"{label} shortcut failed: {e}")
            failed += 1
            continue
        print(f"{label} shortcut: {used}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
