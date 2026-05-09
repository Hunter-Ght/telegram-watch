# 极简模式：每日 AI 总结日报外挂指南

这份指南将教你如何配置并运行 `daily_report.py` 脚本，实现你的核心诉求：
每天自动从数据库中提取特定博主在特定群里的发言，喂给 AI 生成精美 HTML 总结日报，并由你的专属 Bot 推送到你的私有群子频道 (Forum) 里。

---

## 阶段一：准备工作

### 1.1 获取个人号的 API 凭证 (`api_id` / `api_hash`)

这一对值是让 `tgwatch` 以你的个人号身份登录 Telegram 抓取消息用的。

1. 用浏览器打开 [my.telegram.org](https://my.telegram.org/)
2. 输入你的手机号（带国家代码，如 `+8613800138000`），点 Next
3. 你会在 Telegram 上收到一条验证码消息，输入后登录
4. 点击 **"API development tools"**
5. 如果是第一次，填写一个 App 名称和简介（随便写即可）
6. 创建后页面上会显示 **`App api_id`**（纯数字）和 **`App api_hash`**（一串字母+数字）
7. **保存好这两个值**，填到 `config.toml` 的 `[telegram]` 段落

> ⚠️ `api_id` 和 `api_hash` 等同于你的 Telegram 账号密码，不要泄露给任何人！

---

### 1.2 创建 Telegram Bot 并获取 Token

Bot Token 是让脚本以 Bot 身份把日报文件发送到你群里用的。

1. 在 Telegram 中搜索 **`@BotFather`**，打开与它的对话
2. 发送 `/newbot`
3. BotFather 会让你输入 Bot 名称（显示名），随便取一个，例如 `我的日报助手`
4. 再输入 Bot 用户名（必须以 `bot` 结尾），例如 `my_daily_report_bot`
5. 创建成功后，BotFather 会回复一条消息，其中包含形如下面这样的 Token：

```
Use this token to access the HTTP API:
7123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

6. **整行复制这个 Token**（包含冒号前的数字和冒号后的字符串）
7. 保存好，待会填到 `.env` 文件的 `TG_BOT_TOKEN` 变量中

---

### 1.3 把 Bot 拉进你的接收群

1. 在 Telegram 中打开你的**私有接收群**
2. 点击群名 → 添加成员 → 搜索你刚创建的 Bot 用户名 → 添加
3. **赋予权限**：进入群设置 → 管理员 → 把 Bot 设为管理员 → 至少开启"发送消息"和"发送文件"权限
4. 如果你的群开启了 Forum（子频道/Topic），Bot **需要管理员权限才能在 Topic 中发消息**

---

### 1.4 获取博主的数字用户 ID

你在 Telegram 上看到的 `@username` 是英文用户名，但配置中需要的是**纯数字的 user_id**。以下提供 4 种方法：

#### 方法一：使用 @userinfobot（最简单 ✅ 推荐）

1. 在 Telegram 搜索 **`@userinfobot`**，打开对话
2. 把你要查询的博主的任意一条消息**转发**给 `@userinfobot`
3. 它会立即回复这条消息的发送者 ID，类似：

```
Id: 6954545171
First: FLT
Lang: zh-hans
```

其中 `Id: 6954545171` 就是你要的数字 ID。

#### 方法二：使用 @RawDataBot

1. 搜索 **`@RawDataBot`**，打开对话
2. 同样**转发**博主的消息给它
3. 它会返回一段 JSON，在 `forward_from` 部分找到 `"id": 6954545171`

#### 方法三：使用 Telegram Web/Desktop 的消息链接

1. 在桌面端 Telegram 中，右键点击该博主发的消息
2. 选择"复制消息链接"
3. 注意：消息链接中的数字是消息 ID，不是用户 ID
4. 但如果你能看到该用户的个人主页链接如 `tg://user?id=6954545171`，那个就是

#### 方法四：通过 tgwatch 的数据库查询

如果你已经运行过 `tgwatch once`，数据库中已经有消息记录了：

```bash
# 查看数据库中已采集到的所有发言人 ID 和消息数量
sqlite3 data/tgwatch.sqlite3 \
  "SELECT sender_id, COUNT(*) as cnt FROM messages GROUP BY sender_id ORDER BY cnt DESC;"
```

这会列出所有发言人的数字 ID 和消息数，你可以根据消息数量推断哪个是你要关注的博主。

如果你已知某个博主说过某句话，还可以直接搜索：

```bash
sqlite3 data/tgwatch.sqlite3 \
  "SELECT sender_id, text FROM messages WHERE text LIKE '%某个关键词%' LIMIT 5;"
```

---

### 1.5 获取群聊 ID 和 Topic（子频道）ID

#### 群聊 ID

群聊 ID 是一个**以 `-100` 开头的负数**。获取方式：

1. 把 **`@RawDataBot`** 拉进你的群里（用完可以踢掉）
2. 在群里随便发一条消息
3. `@RawDataBot` 会自动回复一段 JSON，找到 `"chat": { "id": -1001234567890 }` 就是

或者用 `@userinfobot`：在群里发送 `/start@userinfobot`，它也会回复群聊 ID。

#### Topic（子频道）ID

如果你的群开启了 Forum 模式，你还需要获取具体 Topic 的 ID：

1. 在电脑端 Telegram 中，进入你接收群的某个 Topic
2. **右键点击**该 Topic 内的任意一条消息 → 选择 **"复制消息链接"**
3. 得到类似链接：

```
https://t.me/c/1001234567890/555/666
                               ^^^
                               这个 555 就是 Topic ID
```

4. 链接结构为：`https://t.me/c/{群ID后几位}/{TopicID}/{消息ID}`
5. **中间的数字 `555`** 就是 Topic ID

---

## 阶段二：配置

### 2.1 精简 `config.toml`（用于 tgwatch 数据抓取）

在项目根目录下新建或修改 `config.toml`，你只需要下面这几行核心代码：

```toml
config_version = 1.0

[telegram]
api_id = 1234567                          # ← 你的 api_id
api_hash = "abcdef1234567890abcdef123456"  # ← 你的 api_hash
session_file = "data/tgwatch.session"

[[targets]]
name = "MyTargetGroup"
target_chat_id = -1001111111111            # ← 被监控的目标群 ID
tracked_user_ids = [6954545171, 7918931318] # ← 博主数字 ID

[targets.tracked_user_aliases]
6954545171 = "FLT"
7918931318 = "Shufen"

[storage]
db_path = "data/tgwatch.sqlite3"
media_dir = "data/media"
```

### 2.2 配置 `.env` 文件（用于 AI 日报脚本）

```bash
# 复制模板
cp .env.example .env

# 编辑填入实际值
vim .env   # 或用任何编辑器
```

`.env` 文件中需要填写的关键变量（参考 `.env.example`）：

| 变量名 | 说明 | 示例值 |
|--------|------|--------|
| `LLM_API_KEY` | LLM 服务的 API Key | `sk-xxxxxxxxxxxx` |
| `LLM_BASE_URL` | LLM API 地址 | `https://api.deepseek.com/v1` |
| `LLM_MODEL` | 模型名称 | `deepseek-chat` |
| `TG_BOT_TOKEN` | **Bot Token**（从 @BotFather 获取） | `7123456789:AAHxxxx` |
| `TG_CHAT_ID` | 接收群的群聊 ID | `-1008888888888` |
| `TG_TOPIC_ID` | Topic ID（可选） | `555` |
| `TRACKED_USER_IDS` | 博主 ID，逗号分隔 | `6954545171,7918931318` |
| `TRACKED_USER_NAMES` | 博主昵称，逗号分隔 | `FLT,Shufen` |
| `SINCE_HOURS` | 回溯小时数 | `24` |

> 💡 所有敏感信息（API Key、Bot Token 等）都在 `.env` 文件中，**不会被 git 提交**（已在 `.gitignore` 中排除）。

---

## 阶段三：运行

### 第一步：抓取数据

首次运行时会提示你输入手机号和验证码（只需一次）：

```bash
python -m tgwatch once --config config.toml --since 24h
```

这会将过去 24 小时内目标博主的所有消息保存到本地数据库。

### 第二步：生成并推送 AI 日报

```bash
source .env && python daily_report.py
```

脚本会依次执行：
1. 📥 从数据库提取消息
2. 🤖 发送给 LLM 生成结构化总结
3. 📄 渲染精美 HTML 报告（保存到 `reports/` 目录）
4. 📤 通过 Bot 推送 HTML 文件到你的 Telegram 群聊

### 一键合并运行

你也可以把两步合成一条命令：

```bash
source .env && python -m tgwatch once --config config.toml --since 24h && python daily_report.py
```

---

## 阶段四：自动化（可选）

如果你想每天定时自动执行，使用 Mac 的 `crontab`：

```bash
crontab -e
```

添加以下行（每天晚上 20:00 自动执行）：

```cron
0 20 * * * cd /Users/guan/Documents/量化/telegram-watch && source .env && python3 -m tgwatch once --config config.toml --since 24h && python3 daily_report.py >> reports/cron.log 2>&1
```

---

## 常见问题 FAQ

### Q：`@userinfobot` 查不到 ID 怎么办？

有些用户设置了隐私保护（禁止转发），可以改用方法四（数据库查询法）：先跑一次 `tgwatch once`，再从数据库中查。

### Q：如果我的接收群没有 Forum，怎么办？

不设置 `TG_TOPIC_ID` 环境变量即可，日报会直接发到群的主聊天区域。

### Q：LLM 支持哪些服务商？

只要兼容 OpenAI Chat Completions 格式的 API 都可以，包括：
- **DeepSeek**：`LLM_BASE_URL=https://api.deepseek.com/v1`
- **Kimi / Moonshot**：`LLM_BASE_URL=https://api.moonshot.cn/v1`
- **OpenAI**：`LLM_BASE_URL=https://api.openai.com/v1`
- **本地 Ollama**：`LLM_BASE_URL=http://localhost:11434/v1`

### Q：Bot Token 会过期吗？

一般不会。除非你在 @BotFather 中手动 `/revoke` 了它。
