# 验收演练（verify/）

本目录存放「巡检路线批量登记廊道待办」任务的合成本地试验档生成器与端到端验收脚本。
应用本体在 `/workspace/frontend`（Vue 3 + Vite + TS，数据持久化在浏览器 localStorage）。

## 目录

```text
verify/
├── harness/
│   ├── fixtures.py          # 生成试验档 JSON（三份 perf 档 + 一份严格分支档）
│   ├── run_acceptance.py    # 主验收：CPU 1/6 限流三档计时 + 重开核对 + 两条业务分支
│   ├── diag_timing.py       # 计时构成诊断（dev/prod × 限流开关，独立浏览器）
│   └── diag_timing2.py      # Event Timing / LongTask / 有无 8000 条大档对照
├── fixtures/                # 生成的试验档（每份约 2.7 MB，含 8000 条清管归档）
│   ├── archive-perf-1.json  # 采用分支主档（甲 T01 S-X 已上报 + T02 干扰项）
│   ├── archive-perf-2.json  # 独立试验档 2（同构数据、独立存储上下文）
│   ├── archive-perf-3.json  # 独立试验档 3
│   └── archive-strict.json  # 严格分支档（缺甲 T01 S-X，仅 T02 同名记录）
└── results/                 # 运行日志、acceptance-report.json/.md、截图 shots/
```

## 运行

需要系统 Chromium（`/usr/bin/chromium`）与 Python Playwright（本机 venv：
`/opt/s11-browser/bin/python`，Playwright 1.59）。脚本会自行在 5180 端口启动
`npm run dev`（`/workspace/frontend`），结束后自动关闭。

```bash
/opt/s11-browser/bin/python -I /workspace/verify/harness/run_acceptance.py
# 退出码 0 = 三次计时中位数 ≤ 50ms 且全部业务断言通过
```

重新生成试验档：

```bash
/opt/s11-browser/bin/python -I /workspace/verify/harness/fixtures.py
```

## 验收口径

1. **性能**：三份独立试验档分别由三个独立 Chromium 进程打开 `/patrol`；经 CDP
   `Emulation.setCPUThrottlingRate({rate: 6})` 把 CPU 调到原速度 1/6；每档真实勾选
   RT-B051、RT-B052 并实点一次「批量登记廊道待办」。页内探针记录
   `点击捕获时刻 → 点击后首个定时任务回调开始` 的毫秒数；三个读数取中位数，门槛 50 ms。
2. **持久化核对**：每档点击后重开页面，按待办原号（TD-T01-RT-B051-S-A/S-X、
   TD-T01-RT-B052-S-X/S-B）核对 4 条待办；进入清管记录页核对总数 8000 与
   PIG-ARCH-000001 / PIG-ARCH-008000 原号检索及全量连续。
3. **采用分支（archive-perf-1）**：查看原批、台账核对甲的 `CR-T01-RT-B051-S-X`
   均不自动确认乙；乙在原路线点「确认记录」后已确认，覆盖证据含甲方上报号
   `CR-T01-RT-B051-S-X`（采用本批公共段，来源 RT-B051）与自有独有段
   `CR-T01-RT-B052-S-B`；重开后证据仍在；甲用自有 S-A/S-X 上报确认。
4. **严格分支（archive-strict）**：首次确认被拦截，回执说明 S-X 在 T01 未办理且
   T02 的 `CR-T02-RT-B051-S-X` 不能顶替；乙经 S-X 待办「办理上报」生成
   `CR-T01-RT-B052-S-X` 后，从同一原路线再次确认成功，证据不含 T02；重开持久。
5. **幂等**：第一份档同勾选状态第二次实点，回执「重复提交只生效一次」，仍只有
   1 个原批、4 条待办。

最新一次结果见 `results/acceptance-report.md` 与 `acceptance-report.json`。
