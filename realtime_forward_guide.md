# 原生模式：配置专属 Bot 实时转发特定发言指南

这份指南将教你如何使用本项目的原生**常驻守护进程模式 (`run`)**，实现"低延迟、零风险"的实时消息搬运。
系统会在底层使用你的个人号作为隐形监听者，一旦发现目标博主发言，立刻交由你的专属 Bot 机器人转发到你私有群组的指定子频道（Topic）。

---

## 阶段一：准备工作

### 1.1 获取个人号的 API 凭证 (`api_id` / `api_hash`)

这一对值是让程序以你的个人号身份登录 Telegram 用的。

1. 用浏览器打开 [my.telegram.org](https://my.telegram.org/)
2. 输入你的手机号（带国家代码，如 `+8613800138000`），点 Next
3. 你会在 Telegram 上收到一条验证码消息，输入后登录
4. 点击 **"API development tools"**
5. 如果是第一次，填写一个 App 名称和简介（随便写即可）
6. 创建后页面上会显示 **`App api_id`**（纯数字）和 **`App api_hash`**（一串字母+数字）
7. **保存好这两个值**，待会填到 `config.toml` 的 `[telegram]` 段落

> ⚠️ `api_id` 和 `api_hash` 等同于你的 Telegram 账号密码，不要泄露给任何人！

---

### 1.2 创建 Telegram Bot 并获取 Token

Bot Token 是让程序以你的 Bot 机器人身份发送消息用的。

1. 在 Telegram 中搜索 **`@BotFather`**，打开与它的对话
2. 发送 `/newbot`
3. BotFather 会让你输入 Bot 名称（显示名），随便取一个，例如 `我的转发助手`
4. 再输入 Bot 用户名（必须以 `bot` 结尾），例如 `my_forward_helper_bot`
5. 创建成功后，BotFather 会回复一条消息，其中包含形如下面这样的 Token：

```
Use this token to access the HTTP API:
7123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

6. **整行复制这个 Token**（包含冒号前的数字和冒号后的字符串），这就是你的 **Bot Token**
7. 保存好，待会**首次启动时**在终端提示符中输入

> 💡 这个 Token **不需要填到 config.toml 里的任何字段**。程序首次运行时会在终端中以交互方式问你，输入一次后会自动保存到 `data/tgwatch_sender.session` 文件中，以后不再需要输入。

---

### 1.3 把 Bot 拉进你的接收群

1. 在 Telegram 中打开你的**私有接收群**（你要把消息转发到这里的那个群）
2. 点击群名 → 添加成员 → 搜索你刚创建的 Bot 用户名 → 添加
3. **赋予权限**：进入群设置 → 管理员 → 把 Bot 设为管理员 → 至少开启"发送消息"权限
4. 如果你的群开启了 Forum（子频道/Topic），Bot **需要管理员权限才能在 Topic 中发消息**

---

### 1.4 获取博主的数字用户 ID

你在 Telegram 上看到的 `@username` 是英文用户名，但程序配置中需要的是**纯数字的 user_id**。以下提供 4 种方法：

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
2. 选择"复制消息链接"，得到类似：
   `https://t.me/c/1003204715107/12345`
3. 注意：这个链接中的数字是消息 ID，**不是用户 ID**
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

如果你的群开启了 Forum 模式（有子频道/Topic），你还需要获取具体 Topic 的 ID：

1. 在电脑端 Telegram 中，进入你接收群的某个 Topic
2. **右键点击**该 Topic 内的任意一条消息 → 选择 **"复制消息链接"**
3. 得到类似链接：

```
https://t.me/c/1001234567890/555/666
                               ^^^
                               这个 555 就是 Topic ID
```

4. 链接结构为：`https://t.me/c/{群ID后几位}/{TopicID}/{消息ID}`
5. **中间的数字 `555`** 就是 Topic ID，记下来填到配置中

---

## 阶段二：配置 `config.toml`

在项目根目录新建或修改 `config.toml`。下面是完整的配置示例，**每一行都有中文注释**：

```toml
config_version = 1.0

# ═══════════════════════════════════════════════════
# 1. 监听模块：用你的个人号在后台"看"消息
# ═══════════════════════════════════════════════════
[telegram]
api_id = 1234567                          # ← 填你在 my.telegram.org 获取的 api_id（纯数字）
api_hash = "abcdef1234567890abcdef123456"  # ← 填你的 api_hash（引号内的字符串）
session_file = "data/tgwatch.session"      # 登录凭证保存位置，首次登录后自动生成

# ═══════════════════════════════════════════════════
# 2. 发送模块（Bot 账号）
#    ⚡ Bot Token 不写在这里！首次运行时终端会提示你输入
#    输入后自动保存到下面 session_file 指定的文件中
# ═══════════════════════════════════════════════════
[sender]
session_file = "data/tgwatch_sender.session"

# ═══════════════════════════════════════════════════
# 3. 实时转发策略 + 防封号保护
# ═══════════════════════════════════════════════════
[realtime]
push_mode = "realtime"          # "realtime" = 逐条实时转发；"interval" = 定时批量汇总
report_interval_minutes = 120   # 即使是实时模式，每2小时也会生成一份 HTML 汇总报告
rate_limit_per_minute = 20      # 每分钟最多发 20 条（防封号）
rate_limit_per_hour = 200       # 每小时最多发 200 条
rate_limit_per_day = 1000       # 每天最多发 1000 条
min_interval_sec = 3.0          # 两条消息之间至少间隔 3 秒
media_extra_delay_sec = 2.0     # 发送带图片/文件的消息额外等待 2 秒
warmup_minutes = 5.0            # 冷启动前 5 分钟降速运行
warmup_rate = 5                 # 冷启动期间每分钟最多 5 条

# ═══════════════════════════════════════════════════
# 4. 接收设置：你的私有群 + 子频道路由
# ═══════════════════════════════════════════════════
[control_groups.main]
control_chat_id = -1008888888888    # ← 你的接收群 ID（见 1.5 节获取方式）
is_forum = true                      # true = 这个群开了 Forum 子频道模式
topic_routing_enabled = true         # true = 启用精准 Topic 路由

# 路由映射表
# 格式：[control_groups.main.topic_target_map."被监控群的ID"]
# 被监控群ID = 下面 [[targets]] 中的 target_chat_id
[control_groups.main.topic_target_map."-1001111111111"]
6954545171 = 555       # ← 博主 FLT 的消息 → 转发到 Topic 555
7918931318 = 555       # ← 博主 Shufen 的消息 → 也转发到 Topic 555
# 如果你想让两个博主分别发到不同 Topic，改成不同的数字即可：
# 6954545171 = 555
# 7918931318 = 666

# ═══════════════════════════════════════════════════
# 5. 监听目标：你要监控哪个群里的哪些人
# ═══════════════════════════════════════════════════
[[targets]]
name = "MyTargetGroup"                     # 给这个监控配置起个名（随便写）
control_group = "main"                     # 绑定上面的接收设置
target_chat_id = -1001111111111            # ← 被监控的目标群 ID（博主发言的那个群）
tracked_user_ids = [6954545171, 7918931318] # ← 你关注的博主数字 ID（见 1.4 节获取方式）

# 可选：给 ID 起别名，日志和转发消息中会显示这个名字
[targets.tracked_user_aliases]
6954545171 = "FLT"
7918931318 = "Shufen"

# ═══════════════════════════════════════════════════
# 6. 存储设置
# ═══════════════════════════════════════════════════
[storage]
db_path = "data/tgwatch.sqlite3"
media_dir = "data/media"

# ═══════════════════════════════════════════════════
# 7. 报告设置
# ═══════════════════════════════════════════════════
[reporting]
reports_dir = "reports"
timezone = "Asia/Shanghai"       # 时区，影响报告中的时间显示

# ═══════════════════════════════════════════════════
# 8. 显示设置
# ═══════════════════════════════════════════════════
[display]
template = "normal"
show_ids = true
time_format = "%Y.%m.%d %H:%M:%S (%Z)"
language = "zh"                  # "zh" = 中文界面，"en" = 英文
```

---

## 阶段三：启动与常驻运行

配置好文件后，在终端（命令行）中执行以下命令启动常驻守护进程：

```bash
python -m tgwatch run --config config.toml
```

### 首次启动的交互流程

由于你配置了双账号分离模式（个人号监听 + Bot 发送），首次启动时终端会**依次弹出两个提示**：

#### 第一次提示：登录你的个人号（监听用）

```
Next: log in primary account (A).
primary account (A) phone (or bot token): 
```

在这里输入**你自己的手机号**（带国家代码），例如：

```
+8613800138000
```

然后 Telegram 会给你发一条验证码，输入验证码完成登录。

#### 第二次提示：登录你的 Bot（发送用）

```
Next: log in sender account (B).
sender account (B) phone (or bot token): 
```

在这里输入你从 **@BotFather 获取的 Bot Token**，例如：

```
7123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

> ⚠️ 注意：这里不是输手机号！是输入完整的 Bot Token（数字:字母 的格式）

#### 登录成功后

- 两个 `.session` 文件会自动保存到 `data/` 目录
- **以后再次启动就不需要重新输入了**，直接运行 `python -m tgwatch run --config config.toml` 即可

### 运行效果

- 终端会打印一行日志：`Realtime push mode active...`，表明进入了严密的防封号 7 层限速保护状态。
- 前 5 分钟属于"冷启动热身"，发送速度会被故意压低，这是正常的防风控策略。
- 此后，只要这两个博主在目标群里发话（无论是纯文字还是图文），系统都会在极短时间内拉取下来，并让你的专属 Bot 稳稳地把消息转发到你指定的 Topic 中！
- **断线重连**：如果你把它挂在服务器上，遇到短暂的网络波动，底层的守护程序会自动进行指数级退避重连，恢复后还会给你的私有群发一条"已重连"的通知。

---

## 常见问题 FAQ

### Q：如果我的接收群没有开 Forum（没有 Topic），怎么配？

把下面两行改成 `false` 即可，消息会直接发到群的主聊天区域：

```toml
is_forum = false
topic_routing_enabled = false
```

此时 `topic_target_map` 部分可以整段删除。

### Q：我想监控多个群里的不同博主，怎么加？

在 `config.toml` 中添加更多 `[[targets]]` 块即可：

```toml
[[targets]]
name = "GroupB"
control_group = "main"
target_chat_id = -1002222222222
tracked_user_ids = [4444444]

[targets.tracked_user_aliases]
4444444 = "另一个博主"
```

同时在 `topic_target_map` 中添加对应的路由：

```toml
[control_groups.main.topic_target_map."-1002222222222"]
4444444 = 777  # 转发到 Topic 777
```

### Q：Bot Token 会过期吗？

一般不会。除非你在 @BotFather 中手动 `/revoke` 了它。如果过期了，重新找 BotFather 获取新 Token，删除旧的 `data/tgwatch_sender.session` 文件，再重新启动即可。

### Q：`@userinfobot` 查不到 ID 怎么办？

有些用户设置了隐私保护（禁止转发），这种情况下 `@userinfobot` 可能无法识别。此时可以：

1. 用方法四（数据库查询法）：先跑一次 `tgwatch once`，再从数据库中查
2. 或者在那个博主发言的群里，用 Telegram Desktop 的开发者工具（需要开启实验性功能）查看消息的 JSON 数据
