"""中英文混排自动加空格（pangu 规则的最小实现）。

只处理中文与拉丁字母/数字相邻处；不处理 URL、代码片段由调用方避免传入。
专有名词内部（如 DataHot、ChatBI）不含中文，不受影响。
"""
import re

_CJK = r"\u4e00-\u9fff\u3400-\u4dbf"
_ALNUM = r"A-Za-z0-9"
_RE1 = re.compile(rf"([{_CJK}])([{_ALNUM}])")
_RE2 = re.compile(rf"([{_ALNUM}])([{_CJK}])")


def pangu(text):
    if not text:
        return text or ""
    # 跳过 URL 片段，避免破坏链接
    parts = re.split(r"(https?://\S+)", str(text))
    out = []
    for part in parts:
        if part.startswith(("http://", "https://")):
            out.append(part)
            continue
        part = _RE1.sub(r"\1 \2", part)
        part = _RE2.sub(r"\1 \2", part)
        out.append(part)
    return "".join(out)
