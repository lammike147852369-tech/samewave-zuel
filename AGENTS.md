# 同频 Campus 多智能体运维与研发规范

本规范适用于所有参与「同频 Campus（SameWave Campus）」需求规划、代码研发、测试验收与发布运维的智能体（Planner / Executor / Verifier）。

---

## 一、技术栈与发布链路

- **Django 后端**：核心代码位于 `django_project/`（Python 3.12 + Django 5.2 LTS，业务应用 `campus`、工程配置 `campus_backend`）与 `server/` 服务层。本地开发使用项目根目录 `.venv/` 虚拟环境与 `.runtime/`（SQLite）；生产环境运行于 PostgreSQL + Gunicorn（`samewave.service`）及独立视频转码后台进程（`samewave-video.service`）。
- **前端打包**：学生端源码位于 `frontend/`（Next.js 16 静态导出 + React 19 + TypeScript），统一通过 `scripts/build_frontend.py`（执行 `.venv/bin/python scripts/build_frontend.py`）编译并导出静态产物至 `frontend/out/`，由后端同源提供服务。
- **原子发布**：生产环境通过 `deploy/self-host/release.sh` 执行原子发布与回滚——解包含前端构建产物的发布包至 `/srv/samewave/releases/<release>`、安装锁定的 Python 依赖、`pg_dump` 备份数据库、运行 `migrate` / `collectstatic` / `manage.py check --deploy`，再通过临时软链原子替换 `/srv/samewave/current` 并重启 `samewave` 与 `samewave-video`；若 `/` 或 `/admin/login/` 健康检查未返回 `200`，脚本自动回切至上一可用版本。

---

## 二、三条红线（严禁触碰）

1. **禁止直接向 `main` 分支推送代码**
   - 严禁任何智能体直接向远端 `main` 分支执行 `git push`（更严禁 `--force` 强推或重写公共提交历史）。
   - 所有代码、配置与文档变更必须在独立工作分支开发、提交并通过验证审查后，按合并 / PR 流程合入主线。

2. **禁止修改 `/etc/samewave/samewave.env` 或硬编码密钥**
   - 严禁读取回显、直接修改或覆盖生产服务器上的 `/etc/samewave/samewave.env` 配置文件。
   - 严禁在源码、脚本、配置、测试或文档中硬编码任何密钥、密码、Token、`DJANGO_SECRET_KEY`、证书私钥或真实用户隐私数据（测试统一使用虚构数据与 `@example.test` 邮箱；敏感配置一律通过环境变量注入，严禁提交 `.env`、`.runtime/`、`*.key`、`*.sqlite3` 等运行时文件）。

3. **前后端修改强制自检**
   - 修改前端代码或前端构建脚本（`frontend/`、`scripts/build_frontend.py` 等）后，必须运行并通过：
     ```bash
     .venv/bin/python scripts/build_frontend.py
     ```
   - 修改后端代码、配置或部署脚本（`django_project/`、`server/`、`deploy/` 等）后，必须运行并通过：
     ```bash
     .venv/bin/python django_project/manage.py check --deploy
     ```
   - 同时涉及前后端改动时，上述两条自检命令必须分别执行并全部通过。

---

## 三、多智能体协同分工（`.agents/` 角色规范）

本仓库采用 `Planner → Executor → Verifier` 三角色闭环协作，详细规程见 `.agents/` 目录：

| 角色 | 规范文件 | 核心职责与硬性约束 |
| --- | --- | --- |
| **Planner（规划者）** | `.agents/planner.md` | 只读调研与任务拆解；**拆解任务时必须为每个执行者分配互不重叠的文件范围（disjoint file ownership）**，**优先识别可并行推进的子任务（如后端逻辑与单元测试并行）**，并为每张任务单绑定对应自检命令。 |
| **Executor（执行者）** | `.agents/executor.md` | 按任务单落地代码与测试；**严格在指定文件范围内修改，不越权改动无关模块，并主动补充边界测试用例**；提交前完成对应前/后端自检。 |
| **Verifier（验证者）** | `.agents/verifier.md` | 独立质量门禁；**以只读模式审核 `git diff`，运行全套构建与部署安全自检命令，且每条审查结论必须附带具体的文件路径和行号**。 |

---

## 四、产品范围与边界说明

开始设计、开发或修改产品前，先阅读本目录的 `PRODUCT.md`。

- 以 `PRODUCT.md` 中“用户已确认”的范围为依据，分清实现建议、待决定事项和未来路线图。
- 当前优先注册、个人信息输入编辑及个人资料展示；后续是兴趣匹配和匹配后的线下活动。
- 不把项目自行改成仅活动报名、仅恋爱滑卡或 AI 聊天壳。
- 不默认只匹配同国籍用户，不把星座用于用户未要求的匹配规则。
- 不把演示注册、规则匹配或浏览器本地数据表述为真实账号、AI 结果或已部署的多人系统。
- 不修改项目 `sources/` 下的只读材料。

---

## 五、固定开发与交付规则

用户于 2026-10-30 明确要求，持续适用于后续所有改动：

1. 每次改动都必须编写或更新相关测试；文档和配置改动也必须完成适用的内容或一致性验证。
2. 交付用户前执行全部项目测试及相关验证，修复所有失败，确保全部通过。未执行、跳过或因环境不可用而未完成的检查不得报告为通过，不得将仍缺少必要验证的工作作为完成交付。
3. 测试与验证全部通过后，每次改动必须创建对应的 Git commit，用于追踪和回滚；交付时说明提交编号与验证结果。不得仅保留未提交的改动。
4. 不提交密钥、验证码、本机数据库、上传照片等运行时个人资料；不覆盖用户原有未提交改动，不擅自重写历史。
5. 本仓库通过 `python3 scripts/verify.py` 运行本地交付检查。正式上线另需完成 `docs/IMPLEMENTATION.md` 中列出的环境验证，不能把本机检查通过当作生产验收通过。

本规则为项目长期记忆；后续聊天与开发继续遵守。
