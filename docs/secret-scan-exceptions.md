# 已审公开值的秘密扫描例外

Issue #310 的范围是修复文章中已证明公开的值及固定浏览器存储标识的误报，保持未知凭证和隔离失败检查有效。配置仍继承 Gitleaks 默认规则；不修改扫描器、采集预算、发布流程或 quarantine 的安全分支。

当前核实 329 个唯一值，对应现有文章目录的 340 处命中：328 个 Git 对象标识和 1 个公开证书指纹。按文章和官方来源分组的精确清单在 [public-sourcegraph-values.json](../tests/fixtures/public-sourcegraph-values.json)。该清单只保存已核实的公开值与来源，不复制原扫描报告或可能包含凭证的文章片段。

| 文章 | 唯一值 | 官方公开来源与语义 |
|---|---:|---|
| `3d97a90b8c5b` | 77 | [Apache Iceberg Go 发布文章](https://iceberg.apache.org/blog/apache-iceberg-go-0.8.0-release/)中的完整 GitHub 对象 URL |
| `dfb9071b69e0` | 251 | [Google Cloud BigQuery release notes](https://docs.cloud.google.com/bigquery/docs/release-notes)中的完整 GitHub 对象 URL |
| `1cffe8c0886e` | 1 | AWS 的 [IAM 访问控制文章](https://aws.amazon.com/blogs/big-data/enable-cross-cloud-analytics-with-amazon-s3-tables-and-google-bigquery-part-1-iam-based-access-control/)与 [Lake Formation 文章](https://aws.amazon.com/blogs/big-data/enable-cross-cloud-analytics-with-amazon-s3-tables-and-google-bigquery-part-2-access-control-with-lake-formation/)中的证书 `--thumbprint-list` 参数 |

官方原文覆盖全部值；没有声称对全部 Git 对象逐一调用 API。原失败运行未保存候选输入，当前基线验证不等同于逐字节重放那次失败候选，也不能从脱敏日志推断那次具体命中。

这些文章值的例外只作用于 `sourcegraph-access-token`：`regexTarget = "secret"`，每个值完整 `^literal$` 锚定，并用 `condition = "AND"` 与精确路径 `^site/data/latest\.json$` 或 `^data/latest\.json$` 相交。后者是统一发布把 `site/` 内容放到 `gh-pages` 根目录后的同一文件；同一份 878 条文章的目录在该发布路径复现了同样的 340 处命中，唯一值集合仍是原已审的 329 个。不得改成默认 OR、整行 URL、任意十六进制模式或整文件放行。当前两个缓存用原配置扫描均无命中，因此不扩展缓存路径。

浏览器推荐功能的 `EXPOSURE_KEY` 和 `VISIT_KEY` 是源码中固定的本地存储标识，用于曝光记录与访问快照；不用于认证、请求授权或访问外部服务。`generic-api-key` 在两个历史提交的源码和拒写测试中共误报 6 次，已用原扫描器对实际历史差异复现。该规则增加两个独立的 `regexTarget = "secret"`、`condition = "AND"` 例外，分别完整锚定实际公开常量值及下列精确路径：

| 常量 | 允许路径 |
|---|---|
| `EXPOSURE_KEY` | `pipeline/assets/for-me.js`、`tests/for-you-freshness-browser.cjs`、`for-me.js` |
| `VISIT_KEY` | `pipeline/assets/for-me.js`、`for-me.js` |

根目录 `for-me.js` 是已验收脚本的实际发布位置，原扫描器对同一脚本复现 2 处命中。测试从源码读取这两个常量，避免在其他文件复制可能被误判的完整字面值。其他路径、加前后缀的值、同一行的未知凭证仍拦截；`VISIT_KEY` 不因另一个常量用于测试而获得测试路径例外。既有 Google Forms 与 curl 示例规则保持原样。

验证必须使用官方 Gitleaks 8.24.0，与 CI 一致。定向测试覆盖两个确切目录路径中的全部已审值、同一行相邻的带前缀和裸值 canary、给已审值加凭证前缀、其他路径、同文件其他凭证规则、两个存储标识的路径和前后缀边界、全部新增文件自扫描，以及真实 staged scanner → quarantine → 复扫链路。已审公开基线得以保留，未知不安全基线仍失败关闭。测试输出只记录数量和状态，不输出匹配值。

发布前还必须抓取所有远端 heads 和 tags，以 `--all` 完整扫描历史，包括未合并分支与 `gh-pages`。只扫主线祖先或 staged 内容不足以证明历史扫描通过；原始报告只留在私有目录，交付记录耗时、计数、规则和位置。发布路径中的同一数据与资产也要实测，避免发布后下一轮扫描再次拦截已审核的公开值。

新增值仍默认阻断。后续例外必须先有官方公开来源和语义证明，再逐值加入清单与该规则，并重跑所有负例及完整候选扫描；不得因为“看起来像 SHA”自动豁免。审核或配置错误可通过撤回本规则新增的 allowlist 恢复原拦截行为。
