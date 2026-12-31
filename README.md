# agentboost
AgentBoost 是面向 ARM 等多核平台的 Agent 加速套件，通过构建期重构与运行期多核优化，提升 Agent 任务执行效率和多核资源利用率

# skills/sandbox-runtime-perf-tenant-image
面向沙箱镜像制作阶段的 Agent 镜像性能优化 skill，通过构建期重构提升 Agent 任务执行效率。

- [Skill 入口](skills/sandbox-runtime-perf-tenant-image/SKILL.md)
- [测量协议](skills/sandbox-runtime-perf-tenant-image/references/measurement.md)
- [新用例接入 Runbook](skills/sandbox-runtime-perf-tenant-image/references/runbook.md)

# skills/sandbox-runtime-perf-media-boost
面向 Skydive 类实时视频/GUI Agent 沙箱的媒体加速 skill（构建期 BoostMedia + 运行期 NUMA/线程限制/自适应 VFR/CPU Burst，零实时上下文开销）。

- [Skill 入口](skills/sandbox-runtime-perf-media-boost/SKILL.md)
- [协议与实测基线](skills/sandbox-runtime-perf-media-boost/references/protocol.md)

# AGENTS.md
面向沙箱运行时的 Agent 执行指导，通过引导 Agent 生成高性能/高效率代码，提升 Agent 任务执行效率和多核资源利用率
