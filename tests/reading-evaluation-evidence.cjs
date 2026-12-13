'use strict';

// Acceptance evidence from article copy, independent of recommendation scores,
// problem aliases, tags and event IDs. This is a bounded reading-task contract,
// not a general classifier of every possible evaluation article.
function hasConcreteEvaluationEvidence(event) {
  const text = [event?.zh_title || '', event?.zh_summary || ''].join(' ').normalize('NFKC');
  const subject = /\bagents?\b|智能体|\bSQL\b|模型|答案/i.test(text);
  const evaluation = /评测|基准|\b(?:evals?|evaluation|benchmark)\b/i.test(text);
  const material = /测试用例|测试集|脚本案例|参考\s*(?:SQL|答案)|真实分析问题|执行准确率/i.test(text);
  const pairedTrial = /相同提示|同题|配对/.test(text) && /盲评|不知情.{0,8}评审|对比|比较/.test(text);
  const measuredResult = /(?:准确率|胜率|赢得|多轮连续性|任务完成率)[^。；\n]{0,30}\d+(?:\.\d+)?\s*%?/i.test(text);
  return subject && evaluation && (material || pairedTrial || measuredResult);
}

module.exports = {hasConcreteEvaluationEvidence};
