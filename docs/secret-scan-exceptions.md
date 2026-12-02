# 已审公开值的秘密扫描例外

Issue #310 的范围是修复 Sourcegraph 规则对文章中已证明公开的值的误报，保持未知凭证和隔离失败检查有效。配置仍继承 Gitleaks 默认规则；不修改扫描器、采集预算、发布流程或 quarantine 的安全分支。

当前核实 329 个唯一值，对应现有文章目录的 340 处命中：328 个 Git 对象标识和 1 个公开证书指纹。按文章和官方来源分组的精确清单在 [public-sourcegraph-values.json](../tests/fixtures/public-sourcegraph-values.json)。该清单只保存已核实的公开值与来源，不复制原扫描报告或可能包含凭证的文章片段。

| 文章 | 唯一值 | 官方公开来源与语义 |
|---|---:|---|
| `3d97a90b8c5b` | 77 | [Apache Iceberg Go 发布文章](https://iceberg.apache.org/blog/apache-iceberg-go-0.8.0-release/)中的完整 GitHub 对象 URL |
| `dfb9071b69e0` | 251 | [Google Cloud BigQuery release notes](https://docs.cloud.google.com/bigquery/docs/release-notes)中的完整 GitHub 对象 URL |
| `1cffe8c0886e` | 1 | AWS 的 [IAM 访问控制文章](https://aws.amazon.com/blogs/big-data/enable-cross-cloud-analytics-with-amazon-s3-tables-and-google-bigquery-part-1-iam-based-access-control/)与 [Lake Formation 文章](https://aws.amazon.com/blogs/big-data/enable-cross-cloud-analytics-with-amazon-s3-tables-and-google-bigquery-part-2-access-control-with-lake-formation/)中的证书 `--thumbprint-list` 参数 |

官方原文覆盖全部值；没有声称对全部 Git 对象逐一调用 API。原失败运行未保存候选输入，当前基线验证不等同于逐字节重放那次失败候选，也不能从脱敏日志推断那次具体命中。

`.gitleaks.toml` 的例外只作用于 `sourcegraph-access-token`：`regexTarget = "secret"`，每个值完整 `^literal$` 锚定，并用 `condition = "AND"` 与精确路径 `^site/data/latest\.json$` 相交。不得改成默认 OR、整行 URL、任意十六进制模式或整文件放行。当前两个缓存用原配置扫描均无命中，因此不扩展路径。

验证必须使用官方 Gitleaks 8.24.0，与 CI 一致。定向测试覆盖全部已审值、同一行相邻的带前缀和裸值 canary、给已审值加凭证前缀、其他路径、同文件其他凭证规则、全部新增文件自扫描，以及真实 staged scanner → quarantine → 复扫链路。已审公开基线得以保留，未知不安全基线仍失败关闭。测试输出只记录数量和状态，不输出匹配值。

新增值仍默认阻断。后续例外必须先有官方公开来源和语义证明，再逐值加入清单与该规则，并重跑所有负例及完整候选扫描；不得因为“看起来像 SHA”自动豁免。审核或配置错误可通过撤回本规则新增的 allowlist 恢复原拦截行为。
