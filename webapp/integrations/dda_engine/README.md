# DDA 系统内置复现引擎

训练页的 DDA 功能使用本目录，不依赖桌面外部 checkout。Web 层通过独立 Python 子进程运行 `run_seed4_dda.py`，避免训练与服务进程互相阻塞。

- `UDDA/`：上游源码，来源和固定提交见 `upstream.json`；原始许可证保留于 `LICENSE`（GPL v2）。
- `run_seed4_dda.py`：本项目 SEED-IV UDDA/SDDA 旁路实现。
- `dda_report.py`：实验报告生成。
- `requirements-sidecar.txt`：通用依赖；`requirements-cuda.txt`：原本机 CUDA 12.6 环境记录，可选。

上游训练脚本的 GDD/LSD 被注释，因此系统通过本地 runner 实现相关目标；不能将能运行等同于已完成严格论文复现。数据、虚拟环境、权重和运行结果都在仓库外。

默认用当前 Python 解释器；`EEG_DDA_PYTHON` 可指定独立训练环境。数据位置由 `EEG_SEED_IV_DIR` 配置，运行结果写入系统实验目录。
