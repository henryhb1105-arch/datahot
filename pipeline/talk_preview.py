"""Reader-facing content identity. Does not delete or rewrite source text."""


_PREVIEW_CUE = ("主题分享", "演讲提纲", "大会即将开幕")
_PAST_TALK = ("演讲实录", "整理自")


def is_talk_preview(event):
    """A future talk or signup page, not a transcript of a talk already given.

    InfoQ speaker pages say the speaker has confirmed attendance and then print
    the conference introduction plus an outline. A later transcript says it was
    edited from a talk that already happened; those stay ordinary articles.
    """
    body = str(event.get("full_zh") or event.get("article_text") or "")
    if not body or any(token in body for token in _PAST_TALK):
        return False
    if "已确认出席" in body and any(token in body for token in _PREVIEW_CUE):
        return True
    return bool(
        "报名信息" in body and "入场资格" in body
        and ("名额有限" in body or "审核制" in body)
    )


def is_untranslated(event):
    """Original body kept because a Chinese translation is not available.

    Chinese originals and unknown language are not labeled as untranslated.
    """
    if event.get("content_mode") != "original":
        return False
    if event.get("translation_status") == "not_needed":
        return False
    language = str(event.get("source_language") or "").strip().lower()
    return language not in {"", "zh", "zh-cn", "zh-hans", "unknown"}
