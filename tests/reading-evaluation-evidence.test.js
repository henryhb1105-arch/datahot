'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {hasConcreteEvaluationEvidence} = require('./reading-evaluation-evidence.cjs');

test('concrete evaluation methods remain valid as new articles replace older rankings', () => {
  const articles = [
    {zh_title:'Uber如何评测Agent技能是否真正提升效果', zh_summary:'在隔离环境中用相同提示分别带技能和不带技能运行，由不知情的评审模型对比择优。'},
    {zh_title:'QoderWake数字员工Agent的三层架构与评测实践', zh_summary:'在300个脚本案例的内部评测中，多轮连续性从0提升至86.56。'},
    {zh_title:'Hex Evals：为分析 Agent 建立可评测的测试体系', zh_summary:'构建测试用例，按参考 SQL 校验答案，并审查对话中调用的工具。'},
    {zh_title:'Agentic Analytics基准：28模型对比评测', zh_summary:'用201个真实分析问题评测正确性、成本和速度。'},
    {zh_title:'AI分析引擎难题评测', zh_summary:'Agent在统一基准上的执行准确率为82.8%。'}
  ];
  for (const article of articles) assert(hasConcreteEvaluationEvidence(article), article.zh_title);
});

test('broad labels, generic evaluation promises and business metrics are insufficient', () => {
  const articles = [
    {zh_title:'语义层统一指标口径', zh_summary:'让分析 Agent 理解业务规则。', topics:['评测'], vendors:['Evaluation'], event_id:'d59935fed7ef'},
    {zh_title:'Agent评测平台发布', zh_summary:'提升模型效果，帮助企业创造价值。'},
    {zh_title:'Agent带来营销增长', zh_summary:'收入增长30%，并计划开展评测。'},
    {zh_title:'业务指标评测', zh_summary:'用测试用例统一销售指标口径。'},
    {zh_title:'Agent使用指南', zh_summary:'展示SQL测试用例和参考答案。'},
    {zh_title:'Agent评测', zh_summary:'将来考虑比较不同方案。'},
    {}
  ];
  for (const article of articles) assert.equal(hasConcreteEvaluationEvidence(article), false, article.zh_title);
});

test('article IDs and broad labels cannot change content evidence', () => {
  const article = {zh_title:'Agent评测',zh_summary:'用相同提示做盲评比较。'};
  assert(hasConcreteEvaluationEvidence(article));
  assert(hasConcreteEvaluationEvidence({...article,event_id:'new-unseen-id',topics:['指标治理'],vendors:['Unrelated']}));
  assert.equal(hasConcreteEvaluationEvidence({...article,zh_summary:'统一语义层。'}), false);
});
