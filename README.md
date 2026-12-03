# EmoStudio

面向情绪识别研究的本地工作台，提供问卷管理、素材管理、多模态数据目录、EEG 信号处理、模型训练与实验记录。

## 运行

```powershell
python -m pip install -r requirements.txt
python -m webapp
```

也可使用 `start.bat` 或 `start.sh`。默认端口 8770。可选 EEG 处理依赖见 `requirements-eeg.txt`。

## 源码结构

- `eeg_emostudio/`：数据处理、质量审计、特征、模型、训练与报告。
- `webapp/`：Web 服务、页面、SQLite 存储与任务管理。
- `configs/`：配置示例。
- `tests/`：系统测试。
- `scripts/`：启动、备份与恢复工具。
- `docs/`：系统需求、设计、使用与维护文档。

## 本机数据与资料

源码仓库不包含真实数据、数据库、实验产物、周报或论文。独立 checkout 默认使用仓库内被忽略的 `data/`、`artifacts/`、`deliverables/`；可通过 `EEG_DATA_DIR`、`EEG_ARTIFACTS_DIR`、`EEG_DELIVERABLES_DIR` 覆盖。

本机整理布局将这些内容放在父目录的中文目录中，父目录 `本机配置.json` 保存相对位置。环境变量优先于该配置。质量排序表可通过 `EEG_VIDEO_QUALITY`、`EEG_AUDIO_QUALITY` 指定，原始刺激通过 `EEG_RAW_STIMULI_DIR` 指定；没有本机研究输入时对应功能显示缺少输入。

DDA 实现已内置于 `webapp/integrations/dda_engine/`，并保留上游 GPL v2 许可证和提交来源。系统通过独立子进程调用；`EEG_DDA_PYTHON` 可指定训练环境。下载数据须遵守各数据集许可，不通过本仓库再分发。

外部发布数据可用 `EEG_EXTERNAL_DATA_DIR` 指定，SEED-IV 用 `EEG_SEED_IV_DIR` 指定。本机将其集中于父目录“外部数据集”。

RMCCA-AE 独立实现和 EEG 单模态对照在“模型训练”中运行；默认使用本机 SEED-IV EEG、眼动特征。详见 [RMCCA-AE 复现说明](docs/22_RMCCA_AE论文复现与系统集成.md)。

## 数据路径兼容

存储记录保留 `data/...`、`artifacts/...` 逻辑路径，以保持既有数据集 ID 稳定；路径解析器将其映射到配置的实际目录。搬动数据后无需更改样本 ID。系统 SQLite 不纳入 Git。

## 检查与部署

```powershell
python -m unittest discover -s tests
python scripts/backup_workspace.py backup --out <仓库外的备份目录>
docker build -t eeg-emostudio .
```

容器使用 `/data`、`/artifacts`、`/deliverables` 挂载卷。测试和历史实验结果不能替代正式实验协议下的模型评估。
