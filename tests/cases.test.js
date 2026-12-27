"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const cases = require("../pipeline/assets/cases.js");
const studies = require("../pipeline/assets/design-studies.js");

const records = [
  {
    productType: "Data Agent",
    taskType: "问数据",
    designQuestions: "入口与提问|可信与溯源",
    searchText: "Databricks Genie One 业务用户 文件协作 Agent 配置"
  },
  {
    productType: "数据平台",
    taskType: "管任务",
    designQuestions: "任务编排|治理与评估",
    searchText: "Snowflake CoWork Automations 调度 运行结果 邮件交付"
  },
  {
    productType: "BI",
    taskType: "看结果",
    designQuestions: "结果表达",
    searchText: "ThoughtSpot Spotter 仪表盘 指标解释"
  }
];

test("case filters combine product type, task and search", () => {
  assert.equal(cases.filterCases(records, { product: "Data Agent" }).length, 1);
  assert.equal(cases.filterCases(records, { task: "管任务" })[0].productType, "数据平台");
  assert.equal(cases.filterCases(records, { query: "email" }).length, 0);
  assert.equal(cases.filterCases(records, { query: "邮件" }).length, 1);
  assert.equal(cases.filterCases(records, {
    product: "BI", task: "问数据", query: "spotter"
  }).length, 0);
});

test("search is trimmed and case-insensitive", () => {
  assert.equal(cases.normalized("  GENIE One "), "genie one");
  assert.equal(cases.matchesCase(records[0], { query: "  genie one " }), true);
});

test("design-question navigation combines with secondary filters", () => {
  assert.equal(cases.filterCases(records, { question: "可信与溯源" }).length, 1);
  assert.equal(cases.filterCases(records, {
    question: "任务编排", product: "数据平台"
  })[0].taskType, "管任务");
  assert.equal(cases.filterCases(records, {
    question: "结果表达", task: "问数据"
  }).length, 0);
});

test("comparison selection toggles and never exceeds three cases", () => {
  assert.deepEqual(cases.selectedAfterToggle([], "a", 3), ["a"]);
  assert.deepEqual(cases.selectedAfterToggle(["a"], "a", 3), []);
  assert.deepEqual(cases.selectedAfterToggle(["a", "b", "c"], "d", 3), ["a", "b", "c"]);
});

test("study URLs only select a valid evidence step", () => {
  assert.equal(studies.stepFromHash("#step-3", 4), 3);
  for (const hash of ["#step-0", "#step--1", "#step-100", "#step-2x", "#anything", ""]) {
    assert.equal(studies.stepFromHash(hash, 4), 1);
  }
});

test("image viewer only accepts same-origin cached media", () => {
  const base = "https://datahot.xiahongbin.com/cases/hex-threads.html";
  assert.equal(studies.safeImage("../case-media/hex-threads/home.png", base), "https://datahot.xiahongbin.com/case-media/hex-threads/home.png");
  for (const value of ["https://evil.test/a.png", "javascript:alert(1)", "data:image/png,", "../cases.html", "../private/a.png"]) {
    assert.equal(studies.safeImage(value, base), "");
  }
});

const catalogue = [
  { category: "business", tag: "运营管理", searchText: "Dashtera 车队检修" },
  { category: "business", tag: "财务管理", searchText: "Amazon QuickSight 云成本" },
  { category: "bi", tag: "查询编辑", searchText: "Metabase 修改 SQL 结果不对" },
  { category: "agent", tag: "纠错与反馈", searchText: "Wren 修改 SQL 结果不对" },
  { category: "agent", tag: "语义与上下文", searchText: "Aloudata 指标口径" },
];

test("category, subcategory and query survive a share or back navigation", () => {
  const state = cases.stateFromUrl("/cases.html?category=business&tag=运营管理&q=Dashtera", catalogue);
  assert.deepEqual(cases.filterCases(catalogue, state), [catalogue[0]]);
  const href = cases.pathForState("/cases.html?utm_source=qa#read", state);
  assert.ok(href.includes("utm_source=qa"));
  assert.ok(href.endsWith("#read"));
  assert.deepEqual(cases.stateFromUrl(href, catalogue), state);
  state.tag = "财务管理";
  assert.equal(cases.filterCases(catalogue, state).length, 0);
  state.query = "";
  assert.deepEqual(cases.filterCases(catalogue, state), [catalogue[1]]);
});

test("old design question URLs open the complete catalogue and keep other filters", () => {
  const state = cases.stateFromUrl("/cases.html?question=任务编排&task=管任务&product=数据平台", records);
  assert.equal(state.category, "all");
  assert.deepEqual(cases.filterCases(records, state), [records[1]]);
  assert.deepEqual(cases.stateFromUrl(cases.pathForState("/cases.html", state), records), state);
  assert.equal(cases.stateFromUrl("/cases.html?question=无效", records).question, "");
  assert.equal(cases.stateFromUrl("/cases.html?category=business&tag=查询编辑", catalogue).tag, "");
});

test("case search tolerates Chinese and Latin spacing, capitalization and word order", () => {
  for (const query of ["修改 SQL", "修改sql", "修改  SqL", "结果不对"]) {
    assert.deepEqual(cases.filterCases(catalogue, { query }), catalogue.slice(2, 4));
  }
  assert.deepEqual(cases.filterCases(catalogue, { query: "指标口径" }), [catalogue[4]]);
  assert.deepEqual(cases.filterCases(catalogue, { query: "SQL Metabase" }), [catalogue[2]]);
  assert.deepEqual(cases.filterCases(catalogue, { query: "结果不对", category: "bi" }), [catalogue[2]]);
  assert.equal(cases.filterCases(catalogue, { query: "nothing matches this" }).length, 0);
});
