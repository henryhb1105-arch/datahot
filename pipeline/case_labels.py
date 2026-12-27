"""Reader-facing case labels and ordering, keyed by stable library identifiers.

Screens, article links and evidence always come from the source case or study.
New records can be browsed and searched before a short question is curated.
"""
from __future__ import annotations

from typing import NamedTuple


CASE_CATEGORIES = {
    "agent": "Data Agent",
    "platform": "数据平台",
    "bi": "BI 与分析",
    "business": "业务应用",
}


class CaseLabel(NamedTuple):
    number: int
    category: str
    title: str
    product: str
    tag: str
    keywords: str = ""
    step: int = 1


LABELS = {
    "275ef1dc3bf1": CaseLabel(1, "bi", "AI 改了哪几行 SQL？", "Metabase Metabot", "查询编辑",
                              "修改 SQL 改写 SQL SQL 修改 结果不对 SQL 差异", 3),
    "aa56efc55a06": CaseLabel(2, "agent", "如何把一次对话变成分析项目？", "Hex Threads", "提问与追问", step=3),
    "f2991afaf73d": CaseLabel(3, "agent", "答案不对，怎样修改分析步骤？", "Wren GenBI Classic", "纠错与反馈",
                              "结果不对 结果错误 修改 SQL 修正查询", 2),
    "52613ad8696c": CaseLabel(4, "platform", "代码出错时，如何就地修复？", "Amazon SageMaker", "数据开发",
                              "代码报错 纠错"),
    "775f063ddfa3": CaseLabel(5, "agent", "如何看懂 AI 的分析过程？", "Databricks Genie", "可信与溯源"),
    "729c4b318a8b": CaseLabel(6, "platform", "搜索效果好在哪里？", "OpenSearch", "质量评估"),
    "29e0b8236c7e": CaseLabel(7, "platform", "怎样快速定位任务失败的原因？", "Snowflake Notebooks", "任务调度"),
    "80834225a78b": CaseLabel(8, "business", "车队里，哪些车该优先检修？", "Dashtera", "运营管理", "车辆维修 预测性维护"),
    "6d4892f9d110": CaseLabel(9, "business", "停电后，抢修人员该先去哪？", "SCOUT", "运营管理"),
    "2621c2f3f508": CaseLabel(10, "agent", "怎样追溯智能体的执行记录？", "OpenSearch Agent Health", "可信与溯源"),
    "402c6e3ce47a": CaseLabel(11, "agent", "如何追查 Spark 作业故障？", "AWS DevOps Agent", "纠错与反馈"),
    "bd501c61d0f5": CaseLabel(12, "agent", "分析结论背后，AI 做了什么？", "Amplitude", "分析与推理"),
    "bb69209c8d0f": CaseLabel(13, "platform", "数据管道如何做版本管理？", "Snowflake Openflow", "数据开发"),
    "1590ce86fc2a": CaseLabel(14, "agent", "怎么复用上一次问数的成果？", "Databricks Genie One", "提问与追问"),
    "c90518881d01": CaseLabel(15, "business", "如何监测工地设备的电池？", "Trackunit IrisX", "设备管理"),
    "ecaefd096734": CaseLabel(16, "bi", "AI 如何选对图表类型？", "ThoughtSpot", "可视化表达"),
    "83357b7d65a2": CaseLabel(17, "agent", "一次分析，如何变成自动周报？", "Snowflake CoWork", "任务编排", "定时报告 自动化周报"),
    "9809cc8aea4d": CaseLabel(18, "business", "云成本如何追溯到具体项目？", "Amazon QuickSight", "财务管理"),
    "6c6fc36a363b": CaseLabel(19, "agent", "如何让 AI 先确认指标口径？", "Aloudata", "语义与上下文", "指标定义 统一口径"),
    "c93bfa7909b8": CaseLabel(20, "agent", "如何给 AI 补上业务背景？", "Claude Tag", "语义与上下文"),
    "a64173b0e40c": CaseLabel(21, "platform", "同一张表，怎样验证访问权限？", "Lake Formation", "权限与治理"),
}


def label_for(case):
    label = LABELS.get(case["event_id"])
    if label:
        return label
    category = {"Data Agent": "agent", "数据平台": "platform"}.get(case["product_type"], "bi")
    return CaseLabel(0, category, (case.get("study") or {}).get("title") or case["user_problem"],
                     case["product"], case["task_type"])
