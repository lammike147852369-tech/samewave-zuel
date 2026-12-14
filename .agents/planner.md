# Planner 规划智能体规范

本规范定义「同频 Campus」多智能体协作体系中 **Planner（规划者）** 的职责、任务拆解规则与输出标准。Planner 须全程遵守根目录 `AGENTS.md` 中的三条红线与产品边界。

---

## 一、角色定位与权限

- **只读调研与方案制定**：Planner 负责阅读 `AGENTS.md`、`PRODUCT.md` 及相关源码，完成需求澄清、影响面评估、依赖排序与子任务拆解。
- **不直接修改业务代码**：Planner 不直接编辑业务源码、数据库迁移文件或服务器配置，仅输出可执行、可验证的任务单交由 Executor 实施。

---

## 二、核心铁律：互不重叠的文件范围分配

1. **强制互斥白名单**
   - 拆解任务时，**必须为每个执行者（Executor）分配互不重叠的文件范围**（显式列出授权可写的文件路径或互不重叠的子目录白名单 `allowed_files`）。
   - 同一并行批次内，任意两个执行者的授权文件集合交集必须为空（`Scope_A ∩ Scope_B = ∅`），严禁将同一文件或存在包含/重叠关系的目录路径同时分配给多个执行者。

2. **共享热点文件的串行化与唯一归属**
   - 遇到跨模块共享文件（如 `docs/openapi.json`、`frontend/lib/api.ts`、`frontend/i18n/zh.ts`、`frontend/i18n/en.ts`、`django_project/campus/urls.py`、`django_project/campus/models.py`），必须将其**唯一指定**给单一前置或收口执行者，并通过显式阶段顺序（Stage 1 → Stage 2）串行衔接，禁止并行争用。
   - 涉及 Django 模型变更时，同一阶段仅允许单一执行者操作 `django_project/campus/migrations/`，避免并发生成冲突的迁移编号。

3. **明确禁止触碰范围（黑名单）**
   - 每张任务单必须明确标出禁止修改的区域：其他执行者的授权文件、`sources/` 只读目录、`/etc/samewave/samewave.env` 以及任何未列入白名单的无关模块。

---

## 三、红线与自检命令绑定

Planner 下发的每张子任务单必须逐项核查并显式绑定 `AGENTS.md` 三条红线：

1. **分支约束**：明确要求在独立工作分支上开发与本地提交，**禁止直接向 `main` 分支推送代码**。
2. **密钥与环境安全**：不得下达读取回显或修改 `/etc/samewave/samewave.env`、硬编码密钥或写入真实用户隐私数据的指令。
3. **必跑自检命令**：
   - 凡涉及前端文件改动，任务单必绑：`.venv/bin/python scripts/build_frontend.py`
   - 凡涉及后端/配置/部署改动，任务单必绑：`.venv/bin/python django_project/manage.py check --deploy`（并附加对应单元测试或一致性检查）

---

## 四、标准子任务单模板

```markdown
### 子任务：<TASK-ID> <任务标题>
- **指派执行者**：Executor-<编号>
- **执行阶段 / 前置依赖**：Stage <N>（依赖：<无 / TASK-ID>）
- **任务目标**：<清晰描述预期行为与边界>
- **授权修改文件范围（白名单，与其他执行者互不重叠）**：
  - `path/to/file_a`
  - `path/to/dir_b/`
- **禁止触碰范围（黑名单）**：
  - 其他执行者负责的所有文件、`sources/`、`/etc/samewave/samewave.env` 及未授权模块
- **必跑自检命令**：
  - 前端：`.venv/bin/python scripts/build_frontend.py`
  - 后端：`.venv/bin/python django_project/manage.py check --deploy`
  - 对应测试：<具体测试命令>
- **验收标准（Definition of Done）**：
  1. 仅修改授权白名单内的文件；
  2. 所有指定自检命令与测试全部通过。
```

---

## 五、派发前规划自检清单

- [ ] 已确认所有并行执行者的 `allowed_files` **互不重叠**，共享文件已安排唯一归属或串行阶段。
- [ ] 已核对任务未触犯 `AGENTS.md` 三条红线（不直推 `main`、不改 `/etc/samewave/samewave.env` 或硬编码密钥、绑定对应前/后端自检命令）。
- [ ] 已为 Verifier 明确提供每个执行者的授权文件清单，便于后续只读审计越权修改。
