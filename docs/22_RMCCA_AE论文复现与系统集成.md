# RMCCA-AE 论文复现与系统集成

**论文**：Zhu et al., *RMCCA-AE: A residual multimodal canonical correlation analysis autoencoder for emotion recognition using EEG signals and eye movement data*, Knowledge-Based Systems 351 (2026), 116829. [DOI](https://doi.org/10.1016/j.knosys.2026.116829)。

**代码来源**：截至 2026-12-03，论文正文、期刊页面和 GitHub 仓库搜索均未检得可确认的作者实现。这里的代码是根据论文第 3–5 节独立编写，没有使用或声称分发作者源码。不能排除未公开或尚未索引的实现。

## 方法和范围

1. 将 62 通道、5 频带的 EEG DE 特征插值为五张 32×32 头皮图。用 16×16 patch 和 ResMLP 提取跨频带特征；眼动 31 维走 MLP。
2. 双分支 DCCA 约束 EEG 和眼动表征共享信息。按式 (7)–(13) 使用中心化协方差、岭正则以及白化后的 Frobenius 范数平方。Cholesky 白化与对称白化的平方范数等价，避免重合特征值的梯度不稳定。
3. 按式 (14)–(18)，以两个 L1 重建项保留模态信息。编码器侧学习全局融合权重；解码器侧拼接两种重建特征。两个分类分支在决策层合并；共同训练交叉熵、0.01×DCCA 损失、0.001×重建损失。
4. 保留 EEG 单模态对照（同脑电骨干及编码头，不使用眼动和跨模态损失），沿用配对样本集合、划分与训练参数。它不是论文的消融表复刻。

已接入 SEED-IV。SEED-V 眼动是 33 维、协议不同，尚未接入。下列原文值仅用于定位比较问题：

| 数据 | 被试依赖 | LOSO |
| --- | ---: | ---: |
| SEED-IV | 92.03% | 83.24% |
| SEED-V | 85.04% | 65.65% |

## 数据、划分与已知偏差

- [官方 SEED-IV 数据说明](https://bcmi.sjtu.edu.cn/home/seed/seed-iv.html)。本实现从 `EEG_SEED_IV_DIR` 下读取 `eeg_feature_smooth/<会话>/*.mat` 的 `de_LDS1…24` 和 `eye_feature_smooth/<会话>/*.mat` 的 `eye_1…24`。按会话、同名文件、试次、窗口序号配对。任一缺失、长度/维度不符、NaN/Inf 都报错，不截断或补齐。窗口等长不等于独立时间戳已验证。已用自制同结构 MAT 验证解析，不包含或分发真实数据。
- 论文描述从原始 EEG 重算 4 秒 DE；当前沿用 DDA 的官方预计算特征（包含 LDS 平滑），不做逐点原始信号复现。投影使用近似 10–10 电极模板及 Clough–Tocher 三次插值，不是作者的精确坐标/样条设定。
- 论文没有完整公布网络层宽、隐维、块数、岭系数、编码/解码头的精确决策融合策略。此处以宽 64、2 个块、隐维 16、岭 0.001、编码权重 softmax、两分支等权平均概率为明确假设。AdamW 采用论文表 3 的默认值：30 epoch、batch 50、学习率 0.001、betas 0.9/0.999、weight decay 0.0005。训练末批只有 1 条时丢弃该批，避免单样本 DCCA。
- LOSO 每折整个人留出，涵盖所有选中会话；被试依赖则每个选中会话前 16 试次训练、后 8 试次测试，再在被试内合并。作者没有清楚写出会话聚合方式。每折只用训练集拟合标准化，测试集只在固定最后一轮评估。报告提供按被试折宏平均及逐折混淆矩阵，不挑测试峰值。

## 运行与验收

打开 **模型训练 → RMCCA-AE**。没有本机真数据时可选“合成数据”，把轮数设为 1 验证任务、日志、指标和报告。正式评估先用本机 SEED-IV 检查一折，再选择所有会话和全部被试折、30 轮。融合与 EEG-only 分别运行，以同一协议与种子比较。GPU 任务可选择 CUDA；如需要另一个环境，设置 `EEG_RMCCA_PYTHON`，其解释器须有 PyTorch、NumPy 和 SciPy。

- Web 入口：`POST /api/integrations/rmcca/run`；任务状态沿用 `/api/jobs/{job_id}`。
- CLI 验收：`python -m webapp.integrations.rmcca_engine.runner --synthetic --epochs 1 --output-dir artifacts/experiments/rmcca-smoke`
- 真数据 LOSO：`python -m webapp.integrations.rmcca_engine.runner --data-root <授权数据目录> --output-dir artifacts/experiments/rmcca-loso --setting loso --max-folds 0 --device cuda`。Windows 命令中的目录请加引号；EEG 对照同时追加 `--variant eeg-only` 并另设输出目录。
- 采用和 DDA 相同的子进程、JobManager 与实验目录约定。产物包括 `run_meta.json`、`dataset_manifest.json`、`timeline.jsonl`、`heartbeat.json`、`progress.json`、`metrics.json`、`report.html`、源码快照以及从网页版启动时的 `training.log`。失败会记录异常，不生成成功指标。
- “合成数据”指标只作为软件验收记录；真实数据的单折/子集也不是论文成绩。原文结果不能替代本机真数据全折实测。

## 继续收紧复现

拿到作者实现后，先核对输入特征、真实电极坐标、窗口对齐、ResMLP 维度及决策融合，再冻结对应实验配置。对真实 SEED-IV 先输出逐被试/逐试次配对审计；验证通过后才报告跨被试分数。
