# 管线巡检台

巡检班组沿管线路线记录隐患点，按区段核对巡检完成状态。

界面使用 Vue 3 + Vite + TypeScript。业务数据由
`frontend/src/data/` 下的本地数据层提供：首次打开用示例数据播种，之后的登记、筛选与状态流转
结果都持久化在浏览器 `localStorage` 里，刷新或重开浏览器都还在。dev server 已关掉自动打开页面，
启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端（唯一运行单元）
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/domain/           每个模块独立数据计算与状态逻辑
│   ├── src/api/local-service.ts   本地数据服务：列表、筛选、动作流转、导出
│   ├── src/data/             模块元数据 / 示例数据 / localStorage 持久化
│   └── vite.config.ts        dev server 配置（open: false，无 /api 代理）
├── .gitignore
└── docker-compose.yml
```

## 启动

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，需要自己访问。

生产构建：

```bash
cd frontend
npm run build
```

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 管线区段 | `segment` | 管线区段 | 区段编号、起点桩号、终点桩号 |
| 巡检路线 | `patrol` | 巡检路线 | 路线名称、覆盖区段、巡检频次 |
| 隐患记录 | `finding` | 隐患记录 | 隐患类型、发现时刻、所在桩号 |
| 泄漏检测 | `leak` | 泄漏检测 | 检测方式、浓度读数、检测时刻 |
| 压力记录 | `pressure` | 压力记录 | 压力数值、记录桩号、记录时刻 |
| 腐蚀评估 | `corrosion` | 腐蚀评估 | 评估位置、腐蚀等级、检测方法 |
| 维修登记 | `repair` | 维修登记 | 维修编号、维修内容、下达时刻 |
| 阴极保护 | `cathodic` | 阴极保护 | 保护点位、电位读数、测量时刻 |
| 阀门台账 | `valve` | 阀门台账 | 阀门编号、开关状态、所在桩号 |
| 标志桩 | `marker` | 标志桩 | 桩号名称、桩体类型、埋设位置 |
| 穿越记录 | `crossing` | 穿越记录 | 穿越类型、穿越位置、防护措施 |
| 廊道巡查 | `rightofway` | 廊道巡查 | 巡查段落、侵占类型、发现时刻 |
| 涂层检测 | `coating` | 涂层检测 | 检测段落、涂层类型、破损程度 |
| 清管记录 | `pigging` | 清管记录 | 清管器编号、收发站名称、运行时刻 |
| 应急演练 | `drill` | 应急演练 | 演练主题、参与班组、演练日期 |
| 作业许可 | `permit` | 作业许可 | 许可编号、作业内容、有效期至 |
| 承包商日志 | `contractor` | 承包商日志 | 承包商名称、工作内容、施工日期 |
| 班组交接 | `turnover` | 班组交接 | 交班人员、接班人员、交接地点 |

### 巡检路线：批量登记廊道待办与覆盖确认

`/patrol` 页面在通用工作台之外提供成组作业能力（规则在
`src/domain/patrol-batch.ts`，读写在 `src/api/local-service.ts`，界面在
`src/views/patrol/PatrolBatchPanel.vue`）：

- 勾选多条**原路线**（按「登记编号」原号，如 RT-B051、RT-B052），设定本次巡查时段
  （如 T01），一次「批量登记廊道待办」按每条路线覆盖的廊道原号（S-A/S-X/S-B）生成
  各自在该时段的待办；同一时段 + 同一组原路线的重复提交按批次签名去重，只生效一次，
  待办另有 `时段|路线|廊道` 唯一键。
- 待办只是任务登记（状态恒为「待办理」），**不会**把任何区段标成已上报；廊道实际
  上报经「办理上报 / 登记廊道上报」落入 `corridorReport` 巡检台账分片（上报号、
  廊道原号、时段、所属原路线齐全）。
- 路线负责人在**原路线行**点「确认记录」时，服务层先做覆盖依据核对：只认同一时段的
  实际上报，另一时段（如 T02）的同名记录不能顶替；独有段必须本路线自己上报；公共段
  本路线缺失时可采用**同一登记批次内**伙伴路线的同时段上报，并在覆盖记录与原路线行
  留存实际采用的廊道原号与上报号（如乙路线 RT-B052 采用甲的 `CR-T01-RT-B051-S-X`
  与自有 `CR-T01-RT-B052-S-B`）。依据不足则确认被拦下并逐条说明，补齐本时段上报后可
  从同一原路线继续确认。查看原批、在台账核对甲的上报都不会自动确认任何路线。
- 覆盖证据持久化在 `patrolCoverage` 分片，重开页面后「覆盖依据」弹窗与原路线行仍可
  查到实际用到的廊道原号和上报号。
- 本地存储按模块分片为 `pipeline-patrol:slice:<key>`，批量点击只写 patrol 相关小分片，
  不会序列化清管归档等大模块；同时兼容旧的整档键 `pipeline-patrol:entries`
  （合成本地试验档按整档注入，读取时自动回落）。

验收演练脚本与合成试验档在仓库外的 `verify/` 目录（Python Playwright + 系统 Chromium）：
`verify/harness/fixtures.py` 生成三份各含 8000 条清管归档的独立试验档与严格分支档，
`verify/harness/run_acceptance.py` 执行 CPU 1/6 限流的三档实点计时（中位数 ≤ 50 ms）、
重开原号核对与两条业务分支断言，报告输出到 `verify/results/`。

## 约定

- 所有模块共享 `frontend/src/views/WorkbenchView.vue|tsx`，读写统一走
  `frontend/src/api/local-service.ts`。
- 字段、状态、动作与流转目标集中在 `frontend/src/data/modules.ts`；示例数据在
  `frontend/src/data/seed.ts`。
- 状态流转由 `local-service.ts` 统一落盘，模块级字段校验和动作规则在
  `frontend/src/domain/<模块>.ts`，共享页面不写业务判断。
- 想回到初始数据：清掉浏览器里 `pipeline-patrol:entries` 这一项，或调用 `resetModule(模块)`。
