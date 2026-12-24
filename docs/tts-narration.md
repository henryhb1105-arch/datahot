# 正文听读与本地生成

新音频以已经收录的中文正文或完成译文为来源。播放器区分「正文朗读」「原文选读」「摘要朗读」；正文朗读覆盖文字正文，图表仍需查看文章。既有短音轨继续按摘要展示，不因文本版本升级而失效。翻译失败的英文页面不能标为完整中文正文。

## 文稿与内容边界

`tts-source-v2` 不再把标题、摘要、推荐理由和开头硬塞进 350 字。标题只出现一次；出版署名、明确的重复 AI 摘要、导航和图注不占用正文。一般文章按章节保留解释、完整列表、数字条件及结尾。访谈按完整问答选择，保留答者、回答开头、风险与采用条件、量化举例和必要的跨问答指代。3000 字是编辑起点，完整论证可以超过它；不会为了固定时长截断最后一句，也不会降速凑长。

`build_narration_plan` 输出正文身份、来源 hash、逐章节/逐块来源映射、选入文字及省略原因。源文残句不猜补；可疑片段省略后标为选读。正文缺少可用中文时，计划只标示现有中文摘要；深度生成跳过翻译失败、正文待核和摘要计划，保留既有音轨，不用短摘要替换已有正文音频。生成前可用 `--approved-plans <目录>` 对照冻结的 `event_id.json`；原文身份或稿件改变即拒绝生成，先重新审稿。代表稿与实际音轨分别验收，文本通过不等于音频通过。

为减少口语歧义，朗读稿把运行、在线或计费语境中的独立 `24/7` 读作「全天候」，在明确 Postgres / write-ahead log 语境中把独立 `WAL` 读作「预写日志」。这只改变合成输入，不修改原文、译文、选段或来源 hash；`spoken_normalizations` 记录来源块、原文偏移、原词与口语形式。文件路径、标识符和算式不套用这些规则。含义可核对 [Databricks 原文](https://www.databricks.com/blog/rethinking-read-replicas-lakebase-architecture)、其链接的 [Neon 架构说明](https://neon.com/blog/wal-s3-lakebase-storage-for-the-era-of-agents) 和 [PostgreSQL WAL 文档](https://www.postgresql.org/docs/current/wal-intro.html)。稿件改变时按实际新分段映射复验，只有文本与合成身份完全相同的缓存段可以继承。

## 已选择的声音、可恢复生成

Henry 已试听并选择修复后的 B：本地 Qwen3-TTS 0.6B Base / MLX 4bit，继续使用私有 `datahot-anchor-v1` 参考。正式写入版本为 `datahot-anchor-v1-mlx06b-v1`，旧音轨保留各自条目身份。完整模型权重、tokenizer 和配置指纹固定到已审核 snapshot，运行库要求 mlx-audio 0.5.5；缺环境或身份不符时明确失败，不静默回退其他声音。

仓库内 `tts_mlx_worker.py` 修正单序列解码长度错误：码本值 0 是有效内容，不能当 padding 扣除。仅接受明确未 padding 单序列，以帧数×1920计算完整长度，按参考帧数移除参考音。元数据记录总帧、参考帧、生成帧、零码数量与实际样本数，避免再次裁掉句尾。修复只在工作进程内包装 decoder，不修改全局 site-packages。worker 以不可变副本运行并校验代码 hash。

分段在完整句、分句或词边界进行，最多 100 字符。无安全边界时保留旧音轨并报告失败，不硬切术语。主进程每段回收一次子进程（worker 自身上限仍为四段），MLX 内存/缓存指导值分别为 6GiB/0（禁用空闲 GPU allocator 缓存）（不是主机硬上限），单段最多 300 秒；内存不足、超时或生成碰到 token 上限时，只在原有边界拆分，最多两层重试，不接受截断结果。失败类别与 token 数、上限或波形校验数值保存在私有缓存的 failures 目录；不记录原文或私密参考材料。中断会回收本次 worker 进程组。整轮生成、校验和编码共用最多 40 分钟的墙钟预算，给 60 分钟工作流留下提交余量。

持久缓存默认 `~/.datahot-tts/cache/source-v2`，可用 `--cache-dir` 配置；目录权限 0700，生成与 runner 必须使用同一账户。缓存不放在 checkout 的 `.local`，因此 Actions 清理工作树不会丢掉已完成段。身份覆盖模型权重/配置、参考音色的 hash、实际合成与切分代码、运行库、采样/种子、精度、设备、内存策略、编码器和编码参数；不把私密参考文本或声音复制到仓库。命中时检查文本 hash、音频 hash 和完整解码。

每段种子为 42+文章内段号，实际 seed 进入段缓存 key；OOM 子段继承父 seed，子文本也进入 key。有效采样固定 temperature=.22、top_k=18、top_p=.88、ICL repetition_penalty=1.5，与已选试听一致。

尚未完成的任务只记录私有身份与进度。后续普通运行先恢复最早的有效未完成稿，再处理新稿；源内容、合成参数或条目资格变化后不硬续旧稿。已完成分段不会再用 GPU。最终 MP3 也缓存为同一份 bytes，使用内容 hash URL，先完整写入文件，再原子替换 manifest。每完成一篇即保存可播状态，后续失败不抹掉已完成结果。

## 容量与连续可播

每篇 MP3 最多 12,000,000 bytes；所有音频最多 300,000,000 bytes；实际构建的站点最多 850,000,000 bytes。生成前以实际 `gh-pages` 文件树与本地增量的并集计算容量，不用可能缺少生成资源的源码 checkout 当成完整站点。先为一篇预留 12 MB，空间不足便延后新增。最终发布时 `release_guard.py` 再扫描完整构建目录，包含未被 manifest 引用的音频和媒体。

保留原 30 天音频清理规则，只清理 manifest 中已知且路径安全的过期项；不删除未知孤立文件。版本迁移、生成失败、时间到限、容量到限时保留仍可播的旧条目。自动运行不因声音迁移而重录已有音轨；不同 voice_version 的 ready 条目保留，只有显式定向条目或新文章使用新声音。当前声音的 v2 音轨仍会对正文及参数变化重算身份。

## 工作流与验收

既有 `tts.yml` 显式启用 MLX B backend、独立 voice_version、`source-v2` 和 3000 字编辑目标，不再受旧 350 字仓库变量影响；调度、每轮数量、保留期和统一发布入口不变。可选 `event_ids` 只接受最多四个严格 12 位十六进制 ID，通过环境变量传入，不拼接 shell；手动工作流只允许主分支代码。

`TTS_MLX_PYTHON` 与 `TTS_MLX_MODEL_PATH` 可显式覆盖运行位置；空值时使用当前同账户已验证的 HOME 相对路径：`.datahot-tts/experiments/fulltext-20260924/mlx-venv/bin/python` 和 `.cache/huggingface/hub/models--mlx-community--Qwen3-TTS-12Hz-0.6B-Base-4bit/snapshots/0d6bb6fe33f92d47a507e23b9148940e8366ab5b`。这些是非秘密的受控默认，不读取旧 A 的环境变量作为退路。运行环境需有 `mlx-audio==0.5.5`、`Pillow==12.3.0`（正文依赖）及对应已锁定运行库。preflight 检查执行文件、依赖版本、参考文件；生成前检查完整模型指纹。缺环境时明确失败，不在正式 job 自动下载模型、安装包或切声音。

`tests/tts-browser.cjs` 在真实 MP3 上检查：选择播放前零音频请求、内容身份、实际时长、播放/暂停、远距离跳转、语速、错误恢复、字节 Range 与 320/390/1440 布局。云端验收也监听 audio/manifest PR，资产提交会使用新长音轨执行这些检查；仅源码 PR 若仍只有旧音轨，报告明确列为 legacy 覆盖。

实际成品还需全量解码、分段重拼一致性、离线 ASR 对照、数字/术语/首中尾/接缝检查、响度/静音/削波与真实播放器验证。本轮工具不支持主观听音，不能把这些客观证据写成音色自然度或主观听感已经验收。

## 主机资源保护（Issue 156）

### 同音色解码内存优化

MLX B 沿用已选的模型、参考、采样、分句与语速。每个片段独立执行三步。先提取参考编码并释放编码器，再生成完整语音码，最后释放 talker 和文本分词器后解码。三个阶段复用原库的模块及权重处理函数。词表只按实际 token ID 读取模型中的原始 BF16 行，避免将完整词表常驻内存。macOS 计算权重指纹时请求跳过文件缓存，仍逐字节计算 SHA。选稿后先释放整站数据再加载模型。

`bounded_decode` 保留 300 帧窗口、25 帧左侧上下文与原注意力计算。第一个上采样块之后的因果卷积每次处理 512 行，附加最多 32 行左历史，输出丢弃重叠区。末层回看 6 行，每个残差组回看 78 行，反推步幅 3、4、5 所需输入历史为 29、28、23 行。每层立即求值。合法零码、完整帧数、整数参考切点及词尾检查继续生效。更新运行库时先核对结构、步幅、卷积核与参考编码路径，按相同文本和种子比对真实 WAV，再验收长文生成。

worker 源码 hash 进入合成与段缓存身份；新版本首次生成不把旧缓存冒充新结果，也不删除旧缓存/已发布音频。同身份的正常断点续做保持不变。内存结论分别报告 MLX allocator 峰值、active/cache 和进程树 RSS；分阶段同步探针与普通完整运行分开计时，已被资源保护中止的旧路仅是截尾观测，不能拿尚未完成的阶段峰值作完整降幅分母。优化仍须通过同输入 PCM 对照和代表长文验收，不能凭短段外推整篇或放宽下列资源门槛。

每个未命中缓存的片段都会加载模型，须先通过启动检查。子进程回收后仅在需要再合成时等距回收满 4 秒。系统正常但估计内存介于运行与启动门槛之间时，在 watchdog 监控下每 5 秒复查，最多等 20 秒。运行条件不满足立即退让。

自动队列在本轮尚无完整文章、且只因短时内存警告或余量不足延期时，可在原 40 分钟总预算内分别等待 60 秒和 120 秒后重新准入。等待期间仅保留单实例锁，worker 和 watchdog 已回收。前次回执保留为 `.before-60.json`、`.before-120.json`。严重压力、磁盘不足、探针失效、终止信号、显式文章 ID 或剩余时间不足时不启动这一恢复流程。checkout 前 hook 拒绝的任务仍等下轮调度。线上验收要核对完成篇数、实际发布的清单和音频，调度成功不能证明新内容已上线。

音频是可延期的后台任务。此前上线的主机资源保护不改变所选 B 的模型、参考音色、采样、帧长修复或合成身份，也不把历史失联归因于某个模型。MLX `set_memory_limit` 是[内存指导值](https://ml-explore.github.io/mlx/build/html/python/_autosummary/mlx.core.set_memory_limit.html)，不是独立于主机的硬内存隔离；已验长文出现约 6.19 GiB MLX 峰值，不声称严格在 6 GiB 内。进程 RSS 与 MLX 统计不同，不相加。

`tts_resources.py` 使用轻量系统读数：macOS `kern.memorystatus_vm_pressure_level` 为 1 才是 normal，2/4 是 warning/critical；`memory_pressure -Q` 只查询系统 free percentage，将其乘物理内存作为可用空间的近似值，不把 `vm_stat` free/inactive/compressed 重复相加。该估计与 pressure 是两个门槛。Linux 的 MemAvailable 仅用于 CLI/自动测试；专用生产 hook 明确要求 macOS。每次现采样，不沿用缓存读数；带时间戳的读数超过 5 秒、未知/非法/缺失值、查询超过 1 秒均按不可用延期。

| 阶段 | 内存条件 | 磁盘条件 |
| --- | --- | --- |
| 开始前（包括模型前再次检查） | 非 critical（pressure ≠ 4）；normal 时估计可用至少 4.5 GiB，warning（pressure = 2）时估计可用至少 5 GiB | HOME、工作目录、缓存、临时目录所在卷至少各 8 GiB |
| 运行中 | 非 critical（pressure ≠ 4）；normal 时估计可用至少 2.5 GiB，warning（pressure = 2）时估计可用至少 3 GiB，本次进程树 RSS 小于 5 GiB | 站点、缓存、临时目录所在卷至少各 4 GiB |

Issue #356 基于 0.6B-4bit 分段解码（#338）实测进程 RSS 约 0.6–1.5 GiB 校准上述分层阈值：macOS critical 压力（4）仍无条件中止，warning（2）在可用余量低于安全水位时立即退让，避免 16 GB Mac mini 在仍有 6+ GiB 可用内存时被偶发 warning 误杀，同时将自身 RSS 上限从 7 GiB 收紧至 5 GiB。磁盘容量守卫与现有 300 MB 音频/850 MB 站点预算互补。值在仓库中固定并审查，没有环境变量跳过保护。每次任务从安全读数重新准入，不在不安全状态忙重启，也不新增定时任务。

独立、无模型的 Python watchdog 每轮检查后间隔 2 秒；每个系统查询最多 1 秒。它覆盖整个生成父进程，包括模型等待、编码、校验和写入；模型前/分段前/编码前/成品提交前还同步检查。触发后先 SIGUSR1 请求父进程正常清理，2 秒宽限后对该任务及实际观察到的后代发送 TERM，再 3 秒后对仍存活的同身份进程 KILL；每阶段刷新后代列表，以 PID 与启动时间复核，不用进程名模糊匹配，不向 runner、其他应用或进程组广播。常规系统响应下检测周期约 2 秒加查询耗时，强制回收另至多 5 秒加身份复核；假进程回归要求整体 12 秒内。操作系统无法调度时不能承诺硬实时保证。watchdog 意外退出也会令父进程退让；现有 OpenClaw guard 的 TERM 同样进入退让，不修改它的全局规则。

资源中断不会进入 OOM/token 拆段重试。完整且通过校验的缓存、pending 和每篇原子 manifest 检查点保留；未完成片段下次重做，不作为 ready。不执行本轮剩余清理，不覆盖旧音频。ENOSPC 写失败也停止本轮而非继续加载下一篇。`--run-status` 保存无原文/私有参考内容的结构化回执；默认在专用持久缓存 resources 下，含 completed/failed/deferred、原因、已持久化篇数及本轮缓存命中/新段数。资源或时间延期 exit 78，普通合成失败仍单独计数/失败；不可写回执时日志明确 receipt_unavailable，停止优先。

### 专用 runner 的最早门槛与恢复

`ops/install-tts-resource-hook.py` 将 guard 与 `tts-job-started.sh` 固化到 `~/.datahot-tts/safety/<hash>/`，备份原 runner `.env` 及原 hook（权限 0600），只更新 `ACTIONS_RUNNER_HOOK_JOB_STARTED` 一行并保存哈希/回滚位置；它不会启动或启用服务。hook 位于 runner 应用目录外，以 `/usr/bin/python3 -I -S` 运行，不导入宿主 sitecustomize 或模型。按 [GitHub pre-job hook 契约](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/run-scripts)，它在 checkout 前同步执行，非零会让 Actions job 标失败；日志明确这是资源延期，生成与发布没有开始，不把 GitHub 的 failed 伪装为成功。新 workflow 在 checkout 前重复确认 hook 存在并准入，checkout 后核其 guard 字节与仓库一致，再加载环境。

首次启用前必须完成同版研发/独立 QA/产品验收、安装与备份读回，并列出 DataHot 旧 queued/in_progress 音频任务：仅取消已确认使用旧 workflow 的未开始音频 run，保留其他仓库/发布/采集任务。清队列与启用间再次核对；不声称健康预检能辨认全部旧 workflow 语义。由 PM 确认并恢复专用 runner，不能仅凭源码通过就说已恢复。回滚时先停止该 runner，再按安装回执恢复原 `.env` 与原 hook，保留证据；不自动回滚到未受保护的运行状态。

生成阶段 exit 78 在 Actions summary/output 中明确为 deferred，可继续提交已经完整落盘的文章检查点；没有变化不发布。若父进程卡死而由 watchdog 强停，只在有本次独立 pressure 回执时识别资源退让，不把任意信号失败当延期。普通失败保持失败；调度、每轮数量、既有锁和统一 Pages 发布入口均不变。
