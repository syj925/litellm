# 交接说明（2026-11-29）

这份说明给接手的服务器端 Claude 会话使用，记录到目前为止做了什么、服务器现状、剩余工作和注意事项。先读完本文件，再读 [README.md](README.md) 的“服务器部署”一节和仓库根目录 `AGENTS.md`

## 所有者的固定要求

- 用中文回复
- 数据库只用 PostgreSQL 和 Redis，不用 SQLite
- 展示界面时展示客户看到的页面，不要只给管理员页面
- 任何时候都不要在输出里打印密钥、密码、`.env` 内容或连接串中的凭据
- 之前对话里出现过管理员密码，需要更换（见“待办运维”）
- 提交信息用 conventional commits，不加任何 Claude 署名或 Co-Authored-By

## 来龙去脉

所有者的正式产品是 `retail_portal` 分支：上游 LiteLLM v1.106.6（`61c6ab7839`）加上所有者自己的 84 个提交，包含 retail 账号、预付钱包、资源池与按 Key 路由、按客户和公开模型的折扣、模型广场、站点定价页、表达式定价、渠道管理、预算、OIDC、SCIM、审计、请求策略和公开首页等

11-28 到 11-29 之间，另一个云端会话在不知道 `retail_portal` 存在的情况下，从上游 main（v1.109，`9252709cab`）新拉了 `claude/litellm-project-review-3f49ck` 分支开发，并部署到了本服务器。那条分支做了组织限流档位、客户导航与消费页、原生自助注册、组织成员邀请和“资源分组”等功能，其中资源分组和组织折扣与 retail 已有功能重复。所有者确认以 `retail_portal` 为主线，那条分支不再合并也不再部署，只作为移植参考（底座版本不同，不能直接 cherry-pick，只能参照思路手工移植）

## 已完成

| 提交 | 内容 |
|---|---|
| `1758178939` | 新增 `compose.base.yaml`（PostgreSQL 16 独立数据卷、只绑定 `127.0.0.1:4000`）和 README 部署说明 |
| `8f8a6cf773` | 登录加固：scrypt 校验移到工作线程；没设密码的账号与密码错误返回相同的 401 并同样计入限流 |
| `f812e99aa7` | 注册加固：可信反向代理识别真实 IP（IPv6 按 /64）、全站每小时上限 `RETAIL_SIGNUP_GLOBAL_HOURLY_LIMIT`（默认 60）、注册密码走原生密码规则和泄露检查 |
| `3ecefaf888` | 客户界面：隐藏 LiteLLM 动态、博客、版本号、升级徽标、Enterprise 推销和显示开关；客户不再请求管理员专用接口；“Create API key”“Sign in”等文案；建 Key 后表单不关和残留提示的问题；邀请页与注册页显示密码规则 |
| `03cae38e80` | `config.yaml` 加 `trusted_proxy_ranges: ["172.16.0.0/12"]`；`RETAIL_REGISTRATION_ENABLED` 可配置 |
| 本次提交 | 本交接说明；README 的 compose 命令补上 `--project-directory .`；`X-Forwarded-For` 说明按服务器实际配置修正 |

测试情况：retail 与登录相关 Python 测试 2,986 个通过，界面 `npm run typecheck` 和 `next build` 通过。以下失败在改动前就存在，未修：`create_key_button.integration.test.tsx` 57 个失败（测试环境里提交按钮一直禁用，疑似资源池改版后没更新）；`UserModelCatalog.integration.test.tsx` 没有 mock `next/font/local` 无法加载；`SignupPanel.tsx` 与 `create_key_button.tsx` 的 ESLint 嵌套三元告警

## 服务器现状（fxg-0261）

- 运行中：retail 栈，Compose 项目名 `retail`，目录 `/opt/retail-deploy/litellm`（源码检出，挂载给线上容器）与 `/opt/retail-deploy/stack`（`.env` 权限 600，含 `LITELLM_MASTER_KEY`、`LITELLM_SALT_KEY`、`UI_USERNAME`、`UI_PASSWORD`、`POSTGRES_PASSWORD`、`RETAIL_REDIS_PASSWORD`）。当前部署的是 `1758178939`，后面 4 个提交尚未部署
- 数据库是全新的数据卷，迁移 213 个全部成功，97 张 `LiteLLM_*` 表、34 张 `retail_*` 表，目前没有模型
- 旧栈：`/opt/litellm-deploy`，Compose 项目 `litellm-fork`，三个容器已停止未删除，数据卷和镜像保留。数据库备份在 `/opt/litellm-deploy/backup-20261129-145214.sql.gz` 与 `backup-20261129-191424.sql.gz`
- 同机还有 `new-api-vip` 的容器、PostgreSQL 和 Redis，与本项目无关，不要动
- OpenResty：`conf.d/litellm.conf` 是 80 端口默认站点，反代到 `127.0.0.1:4000`，`X-Real-IP` 与 `X-Forwarded-For` 都设为 `$remote_addr`。已封禁暴力猜密码的 `173.33.138.182`，并对 `/login`、`/v2/login`、`/v3/login/exchange`、`/retail/signup`、`/sso/key/generate`、`/onboarding/claim_token`、`/api/user/login` 按 IP 限流（10 次每分钟，突发 5，超出返回 429）。改动前的配置备份在 `/opt/litellm-deploy/litellm.conf.bak-20261129-194922`
- 回滚 retail 到旧栈：在 `stack` 目录用 README 里的 compose 命令执行 `stop litellm`，再在 `/opt/litellm-deploy` 执行 `docker compose -p litellm-fork start db redis litellm`

## 待办运维

1. 部署 `03cae38e80` 及之后的提交：在 `/opt/retail-deploy/litellm` 拉取 `origin/retail_portal`，用 Node 24.19.0 重新构建 `ui/litellm-dashboard/out`（`docker run --rm -v <路径>:/w -w /w node:24.19.0 sh -c "npm ci && npm run build"`），在 `stack/.env` 加 `RETAIL_REGISTRATION_ENABLED=false`，然后按 README 命令 `up -d --force-recreate --no-deps litellm`。验证启动时间、两个 worker、健康检查、`/ui/` 200，以及登录限流日志里不再全部是 `172.20.0.1`
2. 更换管理员密码：由所有者自己改 `stack/.env` 的 `UI_PASSWORD` 后重建 litellm 容器，不要在会话里生成或回显新密码
3. 模型、渠道和价格配置完成并验收后，再把 `RETAIL_REGISTRATION_ENABLED` 改回 `true`
4. 站点目前是明文 HTTP，正式接客户前应配置域名和 HTTPS

## 剩余移植清单（按顺序）

参考实现都在 `origin/claude/litellm-project-review-3f49ck`，用 `git show <提交>` 阅读。新后端代码放在 `litellm/proxy/retail/` 下（整个目录已挂载）；改动其他上游文件时必须加进 `compose.override.yaml` 的挂载列表，否则线上不生效。不要改 Prisma schema，新表用可重复执行的 `*_schema.sql`

1. 缓存分析页（参考 `3ee612b9d3`、`764d5800af` 中的 Cache Analysis 部分）。只是界面，retail 已有 `cost-optimization/_components/CacheLeakageCard.tsx` 和 `useDailyActivityRange.ts`。去掉基于原生成本的“预计节省金额”卡片，或改用 retail 缓存价格重算；页面加进 `utils/dashboardAccess.ts` 的 `customerPages`。约 200 行，风险低
2. 客户导航整理（参考 `7bb407ccf8`）。retail 已按角色过滤导航，可把客户菜单整理成“开发”和“账单与用量”（钱包、账单、报表、用量、限流、缓存）两组，手工合并 `leftnav.tsx`。约 150 行，风险低
3. 限流档位，按 retail 账号（Key 的 `user_id`）而非原生组织（参考 `6316e4a87e`、`b9eb1004d3`、`35af1c0491`、`cc8cf2a80d`）。新建 `litellm/proxy/retail/rate_limit_tier_schema.sql`（档位表、账号档位分配和覆盖值 JSON）；按 `retail_wallets.total_credited_nanos` 累计充值自动升档；管理入口放在客户钱包管理 `AdminWalletsPanel.tsx`；把按模型的 RPM、ITPM、OTPM 预留手工移植到 1.106 的 v3 限流器（该文件需加入挂载列表）；峰值用 Redis 按小时分桶；跳过批处理档位（retail 的异步 Batch 不走预付流程）；客户限流页和管理页的界面 hooks 改用 `retailRequest`；新路由加入 `_types.py` 的 `internal_user_routes` 和 `customerPages`；确认 429 文案经 `customer_response_privacy.py` 后仍可读；必须兼容 `RETAIL_REQUIRE_COORDINATION_REDIS` 的失败即拒绝模式和多 worker。约 2,000 行后端加 900 行界面，风险中高，是最大的一项
4. 消费总览（参考 `3ee612b9d3`）。原版基于原生 `spend` 和原生预算，而 retail 有意不向客户展示原生成本，所以要改用 retail 数据重做：钱包余额、账本扣费、模型预算与月度预算、档位峰值、缓存命中占比。依赖第 3 项。约 400 行界面，主要风险是泄露原生成本

明确不移植：原生组织免授权（retail 有自己的组织体系，故意保留原生授权限制）、原生自助注册（retail 已有 `/retail/signup`）、会话和 Key 绑定原生组织、原生 org_admin 权限收窄、组织成员邮件邀请（与 retail 由站点管理员确认客户归属的规则冲突）、消费上限页（retail 钱包页已有模型预算和月度预算）、资源分组与组织折扣（retail 资源池和折扣已覆盖）

已知未处理的小问题：已知账号仍会执行 scrypt 而未知账号不会，响应时间可能暴露账号是否存在；`password_endpoints.py` 仍在事件循环里校验密码；浏览器标签标题仍是 “LiteLLM Dashboard”

## 在服务器上开发的注意事项

- 不要在 `/opt/retail-deploy/litellm` 里直接改代码，它挂载给线上容器，重建容器就会生效。另外检出一份，例如 `/opt/retail-dev`，在那里开发、测试并推送，部署时再到部署目录拉取
- 测试用单独的 PostgreSQL 和 Redis 容器，不要连线上数据库
- `npm ci`、`next build` 和大批量测试很占内存与 CPU，会影响线上服务，尽量在低峰期做
- 推送需要服务器上有该仓库的 GitHub 写权限，只在 `retail_portal` 上追加提交，不要强推或改写历史
- 部署前读 README 的“服务器部署”一节，compose 命令必须带 `--project-directory .`
