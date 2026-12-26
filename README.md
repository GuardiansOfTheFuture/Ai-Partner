# 小暖 AI 伴侣

基于 LangGraph、FastAPI 和微信小程序的对话应用，支持角色隔离的跨会话偏好、文档检索重排和工具调用。

## 功能

- **四角色女友**: 甜妹小糖 / 御姐若琳 / 清纯清禾 / 辣妹辣辣
- **亮亮导师**: 专业成长导师，专属复刻音色
- **情感感知**: 识别用户情绪（开心/难过/生气/焦虑）+ 意图（倾诉/求助/闲聊）
- **语音合成**: CosyVoice 实时 TTS，LLM 智能判断是否出声
- **RAG 知识库**: 文档上传 → 自动分块 → ChromaDB → 对话中自然引用
- **对话记忆**: MySQL 持久化，历史对话可回溯
- **管理后台**: 仪表盘 / 知识库管理 / 用户管理 / 对话记录 / 系统配置

## 技术栈

```
后端:    Python FastAPI + LangChain + LangGraph
LLM:     阿里云百炼 (qwen-plus)
TTS:     百炼 CosyVoice (cosyvoice-v3-flash)
向量库:   ChromaDB
数据库:   MySQL 8.0
前端:    微信小程序
部署:    Docker Compose
```

## 项目结构

```
├── backend/
│   ├── agents/          LangGraph Agent 节点
│   ├── api/routes/      REST + WebSocket
│   ├── core/            LLM / Embedding / Vector Store
│   ├── db/              数据库连接
│   ├── models/          ORM 实体
│   ├── services/        业务服务
│   └── utils/           工具
├── mini-program/        微信小程序
├── admin/               管理后台前端
├── sql/                 建表脚本
└── docker-compose.yml   容器编排
```

## 快速启动

```bash
# 1. 安装依赖
uv sync

# 2. 配置 .env
cp .env.example .env
# 编辑 .env 填入 DASHSCOPE_API_KEY，设置 MYSQL_DATABASE=ai_girlfriend 及数据库连接信息
# 小程序登录需在后端设置 WX_APPID 和 WX_SECRET，部署时配置 ADMIN_PASSWORD 并关闭 DEBUG

# 3. MySQL 建库
mysql -u root -p < sql/init.sql

# 4. 启动
uv run uvicorn backend.main:app --reload --port 8000

# 5. 打开管理后台
# http://localhost:8000/admin/
# 管理员口令在 .env 的 ADMIN_PASSWORD 设置；开发模式未设置时可用默认口令登录并会提醒改密，
# 生产模式（DEBUG=false）未设置将拒绝登录
```

## Docker 部署

```bash
export DASHSCOPE_API_KEY=sk-xxx
docker-compose up -d
```

## 消息、偏好与检索

小程序使用微信登录。后端把每次登录的临时代码换成稳定的 OpenID，同一微信账号重新打开小程序后仍能读取偏好。请把小程序的 HTTPS 和 WSS 地址指向自己的服务，并配置对应的合法域名。微信密钥只在服务端配置。开发接口生成的临时身份与微信身份相互独立，旧开发账号的对话不会自动合并。

登录后，聊天页通过 WebSocket 进入服务端。每一轮都核对用户、会话和角色，短期画像取自当前会话最近 10 条服务端历史。感知和画像并行执行，再依次加载人设、检索文档、生成回复和调用工具。非流式接口走 LangGraph，流式接口使用 asyncio 并行执行同一组节点。

### 一分钟试用

| 在聊天页输入 | 预期结果 |
|---|---|
| `/记住 回复风格=先说结论` | 保存到当前账号和角色 |
| 新建同角色对话，发送 `/记忆` | 仍能查看该条偏好 |
| `/记住 回复风格=分三点说明` | 同一主题只保留新值 |
| 换角色后发送 `/记忆` | 看不到上一角色的偏好 |
| 回到原角色，发送 `/忘记 回复风格` | 删除该偏好，后续不再读取它 |

偏好命令直接访问 MySQL，不调用模型，也不进入消息表。每个用户与角色组合最多 32 项，每轮按主题命中、词项匹配和更新时间挑选最多 4 项，序列化后最多 480 个字符。显式偏好可能随普通消息传给所配置的模型服务，避免保存敏感信息。删除偏好不会删除既有对话记录。匿名 HTTP 对话没有长期偏好读写能力。

新库直接使用 `sql/init.sql`。已有库先备份，按顺序各执行一次下列脚本，库名与 `MYSQL_DATABASE` 保持一致。第二个脚本为 OpenID 增加区分大小写的唯一约束。若已有完全相同的非空 OpenID，请先核对账号归属，脚本遇到重复值会报错，不会合并或删除用户。

```bash
mysql -u root -p ai_girlfriend < sql/002_chat_preference.sql
mysql -u root -p ai_girlfriend < sql/003_unique_openid.sql
```

### 候选重排与回归测试

Chroma 返回最多 12 个片段。先按文本去重，在候选内用中文二元词和英文词计算 BM25 排名，再用倒数排名融合（RRF）合并向量与词项排序。上限为 3 个片段、合计 2400 字符，含文件名和分块编号。未召回的内容无法通过这一步找回。

从仓库根目录运行，无需模型密钥。Python 单元测试使用 SQLite 和模拟模型，小程序测试使用 Node.js 22 和模拟微信接口。GitHub Actions 还会启动独立的 MySQL 8.0，验证并发首次登录、账号与角色隔离及 36 次并发写入下的 32 条上限。[HTTP 和 WebSocket 集成测试](tests/chat_mysql_api.py)用两次模拟微信登录和两条独立连接验证偏好延续、遗忘与历史归属。真实微信登录、在线模型和语音调用需另行联调。

```bash
python -m unittest discover -s tests -v
node --test tests/mini_program.test.mjs
python -m eval.compare
# 使用自己的已标注候选列表
python -m eval.compare path/to/cases.json
```

[回放样例](eval/retrieval_cases.json)包含 12 条人工排列的候选列表。每项有查询、相关片段 ID 和按原始顺序排列的候选 ID 与文本。回放输出 Hit@1、Hit@3、MRR@3 和排名退步的样本编号。第 5、11 条展示了词面重合造成的误排。示例用于回归检查，不能据此推断实际向量召回、端到端正确率或线上延迟。

## 共享登录、限流与模型费用

Docker Compose 在内网启动 Redis 7，存储有期限的登录会话和限流计数。长期偏好、聊天历史仍保存在 MySQL。Redis 重启后需重新登录。切换版本时也请重新登录。

| 环境变量 | 配置方式 |
|---|---|
| REDIS_URL | Compose 默认连接内部 Redis。单机开发不配置时使用进程内会话，最多一万条 |
| SESSION_TTL_SECONDS | 登录凭证有效期，默认 86400 秒 |
| CHAT_PER_MINUTE | Compose 默认 30，独立开发默认 0 关闭。启用时必须配置 Redis |
| LLM_PRICE_MODEL | 需要估价的模型名，须与调用配置一致 |
| LLM_INPUT_CNY_PER_MILLION | 每百万输入 Token 单价，单位元 |
| LLM_OUTPUT_CNY_PER_MILLION | 每百万输出 Token 单价，单位元 |

使用 uv 单独启动且要接入 Redis 时执行 `uv run --with 'redis>=5,<7' uvicorn backend.main:app`。将计价变量导出到进程环境或通过 Compose 传入。未经授权的外网不得连接 Redis。

WebSocket 按账号共享额度，重新登录和切换角色均不重置，偏好命令也计入请求。匿名 HTTP 聊天和流式接口按客户端地址共用额度，部署代理时应正确配置可信代理。Redis 原子计数窗口从首次请求起持续 60 秒。超额返回 429，已配置 Redis 但服务故障时返回 503。

ReAct 流式回复直接转发模型分片，避免生成完整答案后再额外请求一次。每次经 ChatTongyi 工厂完成的对话模型调用输出一条 llm_usage 日志。缺少用量、价格或模型不匹配时费用为 unknown。普通输入和输出费用只作估算，未包含语音、向量化、工具费用与折扣。

[会话和工具调用测试](tests/chat_runtime.py)使用真实 Redis 与 LangChain 消息对象，模拟模型输出。若需联调真实模型，在配置好测试数据库和模型密钥的本地服务上设置 ALLOW_LIVE_MODEL=1，执行 `python3 -m eval.live_chat`。默认端口 8000，可用 CHAT_PORT 指定。该命令发送一条对话，可能产生多次模型费用。检查输出分片及服务端 llm_usage，结合供应商记录确认实际用量。此检查不涉及微信授权。

## License

MIT
