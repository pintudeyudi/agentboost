# AgentBoost 可插拔套件

把仓库根目录加入调用方的 Python 模块搜索路径，使用 Python 3.9 及以上版本。工具执行、环境管理、输入校验和结果判分留在原 Harness。每次任务独立选择模块，不安装全局钩子，不修改环境变量。

```python
import agentboost

baseline = agentboost.load()
commands = agentboost.load(modules=["parallel"])
writer = agentboost.load(modules=["skill", "guidance"])
offline = agentboost.load(modules=["image", "triage"])
```

| 模块 | 调用入口 | 使用时机 |
|---|---|---|
| `parallel` | `commands.dispatch(argv, run, ...)` | 工具下发前为核准的单线程命令添加原生并发参数 |
| `skill` | `writer.prompt()` | 真实录制时按需加入系统提示，提供鲲鹏多核执行规则 |
| `guidance` | `writer.prompt()` | 选取仓库 AGENTS.md 的文件处理和语义约束，两套同时启用时省去重复的并发指导 |
| `image` | `offline.references()` | 按相对路径取得构建指南、示例、平台调优、案例、运行和测量协议 |
| `triage` | `offline.triage(csv_path, top=3)` | 离线调用原版分析脚本，返回每例命令热点文本 |

`references()` 只列出本次启用模块的文件。可对各文件内容、加载入口和实际系统提示分别取 SHA-256 摘要，写入调用方的版本记录。调用 `prompt()` 只产生文本，调用方决定何时加入模型请求。固定命令实验只开关 `parallel`，保留原始 Tape、指令与评分。

## 只执行一次

以下片段演示如何接入已审核的任务。调用方独立验证沙箱镜像、可执行文件路径和版本、输入及工作目录。参数批准清单来自审定的实验配置。不可用模型生成的参数自行批准同一次请求。

```python
def send_tool(argv, run, approved, query_guest):
    policy = {
        "tool": approved["argv"][0],
        "option": approved["option"],
        "shared_total": approved["shared_total"],
        "default_parallelism": approved["default_parallelism"],
        "max_workers": approved["max_workers"],
        "work_units": approved["work_units"],
        "worker_bytes": approved["worker_bytes"],
        "reserve_bytes": approved["reserve_bytes"],
    }
    return commands.dispatch(
        argv, run, approved_argv=approved["argv"], insert_at=approved["insert_at"],
        policy=policy, guest=query_guest, allow_parallel=approved["allow_parallel"],
    )
```

- `run` 是现有执行函数，对结构化参数接收元组。返回值为 `(原执行结果, 回执)`。原命令执行出现错误时由调用方处理，不会再次执行。
- 参数中已有指定并发数、默认多线程、自动选核、总工作量不固定、未获准或整段 shell 时，命令原样交给调用方，跳过资源探测。禁止把 shell 文本切词后强行改写。
- 仅对默认 `single` 且总量由线程共享的程序启用。支持 `--threads=N`、`--workers=N`、`-jN`、`-TN`、`-PN`。位置索引从 0 起，1 表示紧随可执行文件。
- `query_guest` 在实际沙箱中执行 `python3 agentboost/probe.py --self`，将标准输出解析成字典。工作进程有独立限制时传入其 PID 和启动时钟刻度。调用方负责为探测设置超时。探针只读，返回 CPU 亲和性、可见 cgroup 各级 CPU 配额和剩余内存。
- 核数取亲和性、CPU 配额整核数、工具上限、独立单元数和内存可容纳线程数的最小值。内存上限按剩余字节减去 `reserve_bytes` 后除以同类任务实测的 `worker_bytes` 向下取整。证据缺失或上限低于两线程时不调整。
- 回执含命令调整前后的摘要、原因、目标线程数、各项上限和决策纳秒数。并行是否真正生效还需核对运行时线程、CPU 核秒、耗时和正确性。

## 云端检查与回退

在测试环境的仓库根目录执行下列两条命令。第一条验证模块，第二条验证上游测量协议并运行原版分析自检。

```sh
python3 -B -m unittest discover -s tests -v
sh skills/sandbox-runtime-perf-tenant-image/references/check-sync.sh
```

移除相应模块名即可在下一次调用停用。若需完全消除分发耗时，使用原执行器直接调用。镜像调整独立构建，回退时切回记录的基线镜像摘要。离线分析只输入脱敏计时表，保留失败与重试记录。上游分组按命令累计时间，跨命令重叠、间隙与独立判分应由测评方单独计算。

## 构建阶段

通过 `offline.references()["agentboost/image.py"]` 取得独立构建脚本。镜像构建服务使用目标解释器显式运行它，传入已审核包名和 `base` 或 `pyc`。前者盘点已加载模块，后者只补编译缺失或失效的字节码。该操作写入镜像的 `/etc/sandbox-runtime/perf.json`。导入套件、开启 `image` 或调用 `references()` 都不会自动执行构建。

`tests/test_parallel_command.py` 使用固定 257 项和实际独立进程核验单路与双路结果完全一致，也检查了下发次数、顺序和进程数。该测试的资源限制是测试夹具，不能用于判断目标机器性能。
