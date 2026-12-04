# AGENTS.md

本文件适用于整个仓库。墨记是一款微信记账小程序，包含小程序前端、FastAPI 服务端和独立的 Web 管理端。排查问题时先对照当前页面、路由和测试，再查阅功能文档。`docs/` 下的需求计划和 README 中的发布记录可能描述历史方案，核对线上行为时应确认实际部署的版本。

## 工作环境

- 默认使用 Windows 和 PowerShell。交流、代码注释、README、错误提示和说明文档优先使用简体中文，保留 API、变量、库名和常见技术术语的英文原名。
- 保持 UTF-8。中文显示异常时先检查终端代码页、PowerShell 输出编码和编辑器编码，可用 `Get-Content -Encoding UTF8` 复核。转换文件编码前先说明原因并等用户确认。按 `.gitattributes` 保持部署用 `.sh` 文件为 LF。

## 功能与代码入口

| 功能 | 常查入口 |
| --- | --- |
| 微信登录、昵称与本机体验 | `frontend/pages/login/`、`frontend/pages/profile/`、`frontend/store/auth.ts`、`backend/app/api/v1/auth.py` |
| 个人账本、手动记账、明细、收支统计、分类明细和消费日历 | `frontend/pages/`、`frontend/store/ledger.ts`、`backend/app/api/v1/ledger.py` |
| 多人账本、邀请、成员管理和操作记录 | `frontend/pages/shared-books/`、`frontend/pages/shared-book/`、`frontend/pages/book-invite/`、`backend/app/services/shared.py` |
| 公共分类和账本自定义分类 | `frontend/components/CategoryManager.vue`、`frontend/common/data/categories.ts`、`backend/app/category_catalog.py`、`backend/app/services/categories.py` |
| 独立月预算、两级分组和预算项目归集 | `frontend/pages/budget-settings/`、`frontend/pages/budget-overview/`、`frontend/store/budget.ts`、`frontend/store/budget-summary.ts`、`backend/app/services/budget_months.py` |
| 按账本和月份导出 Excel、旧本地账单导出 CSV | `frontend/pages/profile/`、`frontend/common/services/bill-export.ts`、`backend/app/api/v1/ledger.py` 的 `bill_export` |
| 墨记助手的自然语言记账、连续补充和图片识别 | `frontend/components/assistant/QuickRecord.vue`、`frontend/store/record.ts`、`backend/app/api/v1/assistant.py`、`backend/app/services/assistant.py` |
| 聊聊花费的账单查询、消费建议、连续追问、历史和预算试算 | `frontend/components/assistant/ExpenseChat.vue`、`frontend/store/chat.ts`、`frontend/common/api/chat-stream.ts`、`backend/app/api/v1/assistant_v2.py`、`backend/app/services/chat_v2*.py` |
| Web 管理端的管理员登录、数据概览、用户和账本只读查询、账号设置及登录日志 | `admin/src/`、`backend/app/api/admin.py`，管理 API 使用 `/prod-api`，小程序使用 `/api/v1` |

前端使用 uni-app、Vue 3、TypeScript 和 Pinia，`frontend/` 根目录是 HBuilderX 项目入口。改页面时核对 `pages.json`，复用 `components/` 和 `common/` 中已有组件、样式和服务。后端使用 Python 3.12、FastAPI、SQLAlchemy、PostgreSQL 和 Redis，路由、请求响应模型、业务逻辑和数据库模型分别位于 `backend/app/api/`、`schemas/`、`services/` 和 `models/`。数据结构变更时核对 `backend/alembic/` 及历史数据兼容性。

## 修改业务时要保留的行为

- 金额统一用整数分，账单日期与预算月份按北京时间自然日和自然月处理。缺省的账单时间保持为空。
- 登录后以云端数据为准，体验区使用独立的本地数据。旧账号的本地账单可导出，避免在登录、迁移或重置体验区时自动上传或清除。云端写入失败时保留错误提示和重试入口。切换账号、账本或月份时，防止旧缓存和迟到响应覆盖新页面。
- 个人账本仅本人可访问。共享读写、导出和聊天查账由服务端校验当前有效成员身份。邀请预览后需明确确认才加入。保留账单原记账人、操作记录，以及已有的版本校验和幂等重试行为。共享账本的聊天历史按用户隔离。
- 公共分类 ID 保持稳定。自定义分类按账本和收支类型校验，软删除后保留历史名称和统计归属。修改分类时同步检查记账、统计、导出和助手。
- 月预算按账本与月份独立保存。沿用上月只带入项目和额度，支出按账单日期归集。保留旧独立项目与两级分组的兼容行为。总预算已用包含未关联项目的有效支出，删除预算项目或整月预算时保留原账单。
- 文字或图片识别先生成可编辑草稿，确认后复用账单保存流程。消费分析和聊天预算试算保持只读，金额与账单依据由后端核对。改聊天接口时同时检查 V1 兼容、V2 能力协商、SSE 断流恢复和重复请求。

## 本地开发与验证

- 在 HBuilderX 导入 `frontend/`，也可在 `frontend/` 执行 `npm ci` 后运行 `npm run dev:mp-weixin`。将 `frontend/unpackage/dist/dev/mp-weixin` 导入微信开发者工具。`npm run dev:h5` 可辅助验证移动布局，微信登录、分享、导出预览和流式响应等平台行为用微信开发者工具或真机核对。
- 后端虚拟环境使用 `backend/.venv`，依赖由 `backend/requirements-dev.txt` 安装。配置参考 `backend/.env.example`，从仓库根目录可运行 `.\backend\.venv\Scripts\python.exe backend/run.py`。启动时不会自动迁移。
- 管理端要求 Node.js 22.12 或更新版本。在 `admin/` 执行 `npm ci` 后运行 `npm run dev`，默认监听 `127.0.0.1:5174`，开发代理将 `/prod-api` 转发到本地后端。
- 优先运行与改动相关的检查。小程序在 `frontend/` 运行 `npm run check` 或 `package.json` 中的单项 `check:*`，管理端在 `admin/` 运行 `npm run check`，后端在 `backend/` 运行 `.\.venv\Scripts\python.exe -m pytest` 和 Ruff。
- 安装两端 npm 依赖及后端开发依赖后，在根目录运行 `.\scripts\check.ps1` 做统一检查。追加 `-Build` 会构建管理端、微信小程序和 H5。统一检查默认关闭真实集成和模型测试，预算数据库联调可使用 `.\scripts\check-budget-integration.ps1` 的本机隔离环境。
- 联调前核对 `frontend/common/config.ts` 的实际目标地址，开发构建也可能指向正式后端。涉及业务写入的验证使用本地或隔离环境。密钥、连接凭据和真实业务数据留在配置及受控环境中，提交示例配置时使用占位值。线上部署、正式库迁移和小程序上传按用户授权执行。

## 参考文档

- 启动和开发：[小程序](frontend/README.md)、[后端](backend/README.md)、[Web 管理端](admin/README.md)
- 账本与预算：[多人账本](backend/docs/shared-books.md)、[收支分类](backend/docs/categories.md)、[独立月预算](backend/docs/monthly-budget.md)
- 助手：[文字聊天与图片记账](backend/docs/conversational-record.md)、[聊聊花费 V2 协议](backend/docs/chat-v2-api.md)、[聊聊花费前端状态](frontend/docs/chat-v2-state.md)
- 部署与迁移：[正式部署说明](backend/docs/deployment.md)、[发布记录](backend/docs/releases/)
