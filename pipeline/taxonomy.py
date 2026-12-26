#!/usr/bin/env python3
"""Canonical DataHot category taxonomy shared by every pipeline surface."""

from __future__ import annotations

import re


CATEGORY_LABELS = {
    "agent": "Data Agent",
    "platform": "AI 数据平台",
    "bi": "BI 与可视化",
    "product": "数据产品",
    "insight": "AI分析",
}


def category_label(category: str, fallback: str = "") -> str:
    """Return the single public label for a stable category value."""
    key = str(category or "")
    return CATEGORY_LABELS.get(key, fallback or key)


def normalize_category_label(record: dict) -> bool:
    """Rewrite a record's cached display label from its stable category value."""
    label = CATEGORY_LABELS.get(str(record.get("category") or ""))
    if not label or record.get("category_label") == label:
        return False
    record["category_label"] = label
    return True


def normalize_category_labels(records) -> int:
    """Normalize a sequence in place and return the number of changed records."""
    return sum(1 for record in records if normalize_category_label(record))


# Strong business context in the headline is additive: selecting a technical
# topic must not hide the same story under the problem its users are solving.
_BUSINESS_PATTERNS = {
    "组织人才": r"组织人才|组织效能|员工敬业度|劳动力市场|人才招聘|招聘漏斗|员工离职|人才盘点|人力资源|人力资本|HR工作|员工记录",
    "财务经营": r"财务经营|财务报表|财务模型|财务团队|预算编制|(?<!走出)经营分析|财务分析|业财穿透|数据资源入表|收入预测|利润率|现金流|应收账款",
    "销售增长": r"销售增长|销售线索|渠道招商|商机筛选|销售预测|销售转化|获客成本|商机转化|渠道增长|销冠Agent|增长实验",
    "客户运营": r"客户运营|客户服务|客户留存|客户分群|客户流失|用户留存|用户流失|用户增长|电商运营|搜索运营|复购|客服质检|会员运营|会员经营|客户分层",
    "供应链": r"(?<!软件)(?<!内容)(?<!数字)(?<!开源)(?<!模型)供应链(?!攻击|漏洞|投毒|安全)|库存预测|库存优化|门店补货|采购计划|物流配送|仓储物流|智能制造|陆港|质量报表|工厂.{0,6}看板|工业质检",
    "风险管理": r"风险管理|风险控制|信用评估|反欺诈|反洗钱|信贷风险|金融风控|保险理赔|信用风险|合规审查",
}
BUSINESS_TOPICS = tuple(_BUSINESS_PATTERNS)


def business_topics(event):
    """Only match explicit scenarios, not generic words in a long article."""
    title = event.get("zh_title") or event.get("title") or ""
    tagged = event.get("topics") or []
    return [name for name, pattern in _BUSINESS_PATTERNS.items()
            if name in tagged or re.search(pattern, title)]


def enrich_business_topics(events):
    changes = 0
    for event in events:
        current = event.get("topics") or []
        extra = [name for name in business_topics(event) if name not in current]
        if extra:
            event["topics"] = [*current, *extra]
            changes += 1
    return changes


def publisher(name):
    """Separate feeds of the same outlet share one promotion allowance."""
    return "InfoQ 中文" if name == "InfoQ（AI/数据工程）" else name
