#!/usr/bin/env python3
"""
daily_report.py  —  AI 日报生成 & Telegram 推送脚本
=====================================================
功能：
  1. 从 telegram-watch 的 SQLite 数据库中提取指定群聊 / 指定用户的消息
  2. 将原始消息发送给 LLM（兼容 OpenAI / DeepSeek / Kimi 等）生成结构化总结
  3. 根据 LLM 返回的 JSON 生成精美 HTML 日报（风格对标参考模板）
  4. 通过 Telegram Bot API 将 HTML 文件发送到指定群聊（可选 Forum Topic）

环境变量（必填）：
  LLM_API_KEY        —  LLM 服务的 API Key
  LLM_BASE_URL       —  LLM API 的 Base URL（如 https://api.deepseek.com/v1）
  LLM_MODEL          —  模型名称（如 deepseek-chat）
  TG_BOT_TOKEN       —  Telegram Bot Token
  TG_CHAT_ID         —  目标群聊 ID（含负号前缀）

环境变量（可选）：
  TG_TOPIC_ID        —  Forum Topic ID（如需发送到子频道）
  DB_PATH            —  数据库路径，默认 data/tgwatch.sqlite3
  TARGET_CHAT_ID     —  源群聊 ID（筛选消息来源），默认不筛选
  TRACKED_USER_IDS   —  逗号分隔的用户 ID，默认提取全部
  TRACKED_USER_NAMES —  逗号分隔的用户昵称（与 ID 一一对应）
  SINCE_HOURS        —  回溯小时数，默认 24
  REPORT_DIR         —  报告输出目录，默认 reports
  TIMEZONE           —  时区名称，默认 Asia/Shanghai
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from typing import Any

import requests
from zoneinfo import ZoneInfo

# ──────────────────────────── 配置 ────────────────────────────

LLM_API_KEY  = os.environ.get("LLM_API_KEY", "")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1")
LLM_MODEL    = os.environ.get("LLM_MODEL", "deepseek-chat")

TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "")
TG_CHAT_ID   = os.environ.get("TG_CHAT_ID", "")
TG_TOPIC_ID  = os.environ.get("TG_TOPIC_ID", "")

DB_PATH          = os.environ.get("DB_PATH", "data/tgwatch.sqlite3")
TARGET_CHAT_ID   = os.environ.get("TARGET_CHAT_ID", "")
TRACKED_USER_IDS = os.environ.get("TRACKED_USER_IDS", "")
TRACKED_USER_NAMES = os.environ.get("TRACKED_USER_NAMES", "")
SINCE_HOURS      = int(os.environ.get("SINCE_HOURS", "24"))
REPORT_DIR       = os.environ.get("REPORT_DIR", "reports")
TIMEZONE         = os.environ.get("TIMEZONE", "Asia/Shanghai")


def _check_env() -> list[str]:
    """检查必填环境变量，返回缺失列表。"""
    missing: list[str] = []
    for name in ("LLM_API_KEY", "TG_BOT_TOKEN", "TG_CHAT_ID"):
        if not os.environ.get(name):
            missing.append(name)
    return missing


# ──────────────────────────── 数据库 ────────────────────────────

def fetch_messages(
    db_path: str,
    since: datetime,
    until: datetime,
    *,
    sender_ids: list[int] | None = None,
    chat_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    """从 tgwatch 数据库中提取消息。"""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    params: list[Any] = []
    conditions: list[str] = ["date >= ?", "date <= ?"]
    params.append(since.isoformat())
    params.append(until.isoformat())

    if sender_ids:
        ph = ",".join("?" for _ in sender_ids)
        conditions.append(f"sender_id IN ({ph})")
        params.extend(sender_ids)

    if chat_ids:
        ph = ",".join("?" for _ in chat_ids)
        conditions.append(f"chat_id IN ({ph})")
        params.extend(chat_ids)

    where = " AND ".join(conditions)
    query = f"SELECT * FROM messages WHERE {where} ORDER BY date ASC"

    rows = conn.execute(query, params).fetchall()
    messages = [dict(row) for row in rows]
    conn.close()
    return messages


def build_user_map(ids_str: str, names_str: str) -> dict[int, str]:
    """构建 user_id → 昵称 映射。"""
    if not ids_str:
        return {}
    ids = [int(x.strip()) for x in ids_str.split(",") if x.strip()]
    names = [x.strip() for x in names_str.split(",") if x.strip()] if names_str else []
    # 如果昵称不足，用 ID 补齐
    while len(names) < len(ids):
        names.append(str(ids[len(names)]))
    return dict(zip(ids, names))


# ──────────────────────────── LLM ────────────────────────────

SYSTEM_PROMPT = """\
你是一位专业的金融/交易聊天记录分析师。
你将收到一段 Telegram 群聊的原始消息记录，请对其进行深度分析和总结。

请严格按照以下 JSON 格式返回结果（不要输出任何其他内容）：
{
  "title": "简短标题（如：04-20 全天聊天记录总结）",
  "subtitle": "一句话概述今日核心主题（如：A股5浪主升攻坚 · 科创50强势 · 英维克主升浪开启）",
  "overview": "概览段落，200-400字，包含来源、主要发言人、全天情绪、时段分布等",
  "sections": [
    {
      "title": "章节标题（如：指数全景 & 5浪推演）",
      "subsections": [
        {
          "title": "子标题（如：上证指数）",
          "points": ["要点1", "要点2", "..."]
        }
      ]
    }
  ],
  "highlights": [
    {
      "type": "info|warning|danger",
      "text": "重要提醒内容"
    }
  ],
  "action_items": ["明日执行清单1", "执行清单2", "..."],
  "risks": ["风险提示1", "风险提示2", "..."],
  "stats": {
    "total_messages": 0,
    "speakers": 0,
    "time_window": "09:23→次日00:26"
  }
}
"""


def call_llm(messages_text: str) -> dict[str, Any]:
    """调用 LLM API 并解析 JSON 响应。"""
    headers = {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": messages_text},
        ],
        "temperature": 0.3,
        "max_tokens": 8000,
    }

    url = f"{LLM_BASE_URL.rstrip('/')}/chat/completions"
    print(f"[LLM] 正在调用 {LLM_MODEL} …")

    resp = requests.post(url, headers=headers, json=payload, timeout=120)
    resp.raise_for_status()

    content = resp.json()["choices"][0]["message"]["content"]

    # 尝试从 markdown 代码块中提取 JSON
    if "```json" in content:
        content = content.split("```json")[1].split("```")[0]
    elif "```" in content:
        content = content.split("```")[1].split("```")[0]

    return json.loads(content.strip())


# ──────────────────────────── HTML 生成 ────────────────────────────

HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>{title}</title>
<style>
* {{box-sizing: border-box; margin: 0; padding: 0;}}
body {{
  font-family: -apple-system, BlinkMacSystemFont, "Helvetica Neue", "PingFang SC", "Microsoft YaHei", sans-serif;
  background: linear-gradient(135deg, #f5f7fa 0%, #e8eef3 100%);
  color: #1a202c;
  line-height: 1.7;
  padding: 20px;
}}
.container {{max-width: 1100px; margin: 0 auto;}}
.hero {{
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: #fff; padding: 40px 36px; border-radius: 16px;
  box-shadow: 0 10px 30px rgba(0,0,0,.15);
  margin-bottom: 24px;
}}
.hero h1 {{font-size: 2rem; font-weight: 700; margin-bottom: 8px;}}
.hero .subtitle {{font-size: 1.05rem; opacity: .92;}}
.stats {{display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-top: 24px;}}
.stat-card {{
  background: rgba(255,255,255,.15); backdrop-filter: blur(6px);
  padding: 14px 16px; border-radius: 10px; border: 1px solid rgba(255,255,255,.2);
}}
.stat-num {{font-size: 1.7rem; font-weight: 700; display: block;}}
.stat-label {{font-size: .82rem; opacity: .85; margin-top: 2px;}}
.card {{
  background: #fff; padding: 28px 32px; border-radius: 14px;
  box-shadow: 0 4px 18px rgba(0,0,0,.06);
  margin-bottom: 22px;
}}
.card h2 {{
  font-size: 1.3rem; border-left: 5px solid #667eea; padding-left: 12px;
  margin-bottom: 16px; color: #2d3748;
}}
.card h3 {{
  font-size: 1.08rem; margin: 18px 0 10px; color: #4a5568;
  border-bottom: 1px dashed #cbd5e0; padding-bottom: 6px;
}}
.card p {{margin-bottom: 10px; color: #2d3748;}}
.card ul {{margin: 10px 0 14px 24px;}}
.card li {{margin-bottom: 6px;}}
.tag {{
  display: inline-block; padding: 2px 9px; background: #edf2f7;
  border-radius: 10px; font-size: .8em; color: #4a5568; margin-right: 4px;
}}
.callout {{
  background: #fef3c7; border-left: 4px solid #f59e0b;
  padding: 14px 18px; border-radius: 6px; margin: 12px 0;
}}
.callout.info {{background: #dbeafe; border-color: #3b82f6;}}
.callout.danger {{background: #fee2e2; border-color: #ef4444;}}
footer {{text-align: center; color: #718096; font-size: .85em; margin: 24px 0 8px;}}
</style>
</head>
<body>
<div class="container">

<div class="hero">
  <h1>📊 {title}</h1>
  <div class="subtitle">{subtitle}</div>
  <div class="stats">
    <div class="stat-card"><span class="stat-num">{total_messages}</span><span class="stat-label">消息总数</span></div>
    <div class="stat-card"><span class="stat-num">{speakers}</span><span class="stat-label">主要发言人</span></div>
    <div class="stat-card"><span class="stat-num">{time_window}</span><span class="stat-label">时间窗口</span></div>
  </div>
</div>

<div class="card">
<h2>一、概览</h2>
<p>{overview}</p>
</div>

{sections_html}

{highlights_html}

{actions_html}

{risks_html}

<footer>
  由 telegram-watch + AI 自动生成 · {gen_time}
</footer>

</div>
</body>
</html>
"""


def _render_sections(sections: list[dict]) -> str:
    """渲染章节 HTML。"""
    parts: list[str] = []
    for i, sec in enumerate(sections, 2):
        inner = ""
        for sub in sec.get("subsections", []):
            inner += f'<h3>{escape(sub["title"])}</h3>\n<ul>\n'
            for pt in sub.get("points", []):
                inner += f"<li>{escape(pt)}</li>\n"
            inner += "</ul>\n"
        parts.append(
            f'<div class="card">\n'
            f'<h2>{"一二三四五六七八九十"[i-1] if i <= 10 else str(i)}、{escape(sec["title"])}</h2>\n'
            f'{inner}'
            f'</div>\n'
        )
    return "\n".join(parts)


def _render_highlights(highlights: list[dict]) -> str:
    """渲染重要提醒。"""
    if not highlights:
        return ""
    parts: list[str] = []
    type_map = {"info": "info", "warning": "", "danger": "danger"}
    icon_map = {"info": "🚀", "warning": "📌", "danger": "⚠️"}
    for h in highlights:
        t = h.get("type", "warning")
        cls = f' {type_map.get(t, "")}' if type_map.get(t) else ""
        icon = icon_map.get(t, "📌")
        parts.append(f'<div class="callout{cls}"><strong>{icon}</strong> {escape(h["text"])}</div>')
    return '<div class="card">\n<h2>重要提醒</h2>\n' + "\n".join(parts) + "\n</div>\n"


def _render_actions(items: list[str]) -> str:
    """渲染执行清单。"""
    if not items:
        return ""
    inner = "\n".join(f"<li>{escape(x)}</li>" for x in items)
    return (
        '<div class="card">\n'
        '<h2>明日执行清单</h2>\n'
        f'<div class="callout info"><strong>📋 执行清单：</strong><ol>{inner}</ol></div>\n'
        '</div>\n'
    )


def _render_risks(items: list[str]) -> str:
    """渲染风险提示。"""
    if not items:
        return ""
    inner = "\n".join(f"<li>{escape(x)}</li>" for x in items)
    return (
        '<div class="card">\n'
        '<h2>风险提示</h2>\n'
        f'<div class="callout danger"><strong>⚠️ 风险提示：</strong><ol>{inner}</ol></div>\n'
        '</div>\n'
    )


def generate_html(data: dict[str, Any], gen_time: str) -> str:
    """根据 LLM 返回的结构化数据生成 HTML。"""
    stats = data.get("stats", {})
    return HTML_TEMPLATE.format(
        title=escape(data.get("title", "AI 日报")),
        subtitle=escape(data.get("subtitle", "")),
        total_messages=stats.get("total_messages", "N/A"),
        speakers=stats.get("speakers", "N/A"),
        time_window=escape(str(stats.get("time_window", "N/A"))),
        overview=escape(data.get("overview", "")),
        sections_html=_render_sections(data.get("sections", [])),
        highlights_html=_render_highlights(data.get("highlights", [])),
        actions_html=_render_actions(data.get("action_items", [])),
        risks_html=_render_risks(data.get("risks", [])),
        gen_time=escape(gen_time),
    )


# ──────────────────────────── Telegram 推送 ────────────────────────────

def send_to_telegram(file_path: str, caption: str = "") -> None:
    """通过 Bot API 将 HTML 文件发送到 Telegram。"""
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendDocument"
    data: dict[str, Any] = {"chat_id": TG_CHAT_ID}
    if caption:
        data["caption"] = caption
    if TG_TOPIC_ID:
        data["message_thread_id"] = int(TG_TOPIC_ID)

    with open(file_path, "rb") as f:
        files = {"document": (Path(file_path).name, f, "text/html")}
        print(f"[TG] 正在发送到 chat_id={TG_CHAT_ID} …")
        resp = requests.post(url, data=data, files=files, timeout=60)

    if resp.status_code == 200:
        print("[TG] ✅ 发送成功!")
    else:
        print(f"[TG] ❌ 发送失败: {resp.status_code} {resp.text}")
        resp.raise_for_status()


# ──────────────────────────── 主逻辑 ────────────────────────────

def main() -> None:
    missing = _check_env()
    if missing:
        print(f"❌ 缺少必填环境变量: {', '.join(missing)}")
        print("请在 .env 文件中设置或通过 export 导出。")
        sys.exit(1)

    tz = ZoneInfo(TIMEZONE)
    now = datetime.now(tz)
    since = now - timedelta(hours=SINCE_HOURS)
    until = now

    # 解析用户 ID
    sender_ids = (
        [int(x.strip()) for x in TRACKED_USER_IDS.split(",") if x.strip()]
        if TRACKED_USER_IDS else None
    )
    chat_ids = (
        [int(x.strip()) for x in TARGET_CHAT_ID.split(",") if x.strip()]
        if TARGET_CHAT_ID else None
    )

    user_map = build_user_map(TRACKED_USER_IDS, TRACKED_USER_NAMES)

    # 1. 提取消息
    print(f"[DB] 从 {DB_PATH} 提取 {since.isoformat()} ~ {until.isoformat()} 的消息 …")
    messages = fetch_messages(DB_PATH, since, until, sender_ids=sender_ids, chat_ids=chat_ids)
    if not messages:
        print("[DB] ⚠️ 未找到任何消息，退出。")
        sys.exit(0)
    print(f"[DB] 共提取 {len(messages)} 条消息。")

    # 2. 构建 LLM 输入文本
    lines: list[str] = []
    for msg in messages:
        sid = msg.get("sender_id", 0)
        name = user_map.get(sid, str(sid))
        text = msg.get("text", "")
        if not text:
            continue
        date_str = msg.get("date", "")
        lines.append(f"[{date_str}] {name} ({sid}): {text}")

    messages_text = "\n".join(lines)
    if not messages_text.strip():
        print("[LLM] ⚠️ 消息内容为空（可能全是媒体），退出。")
        sys.exit(0)

    # 截断过长的文本（防止超出 LLM 上下文）
    max_chars = 60_000
    if len(messages_text) > max_chars:
        messages_text = messages_text[:max_chars] + "\n\n[…消息过多，已截断]"
        print(f"[LLM] 消息文本已截断至 {max_chars} 字符。")

    # 3. 调用 LLM
    try:
        summary = call_llm(messages_text)
    except Exception as e:
        print(f"[LLM] ❌ 调用失败: {e}")
        sys.exit(1)

    # 补充统计信息
    if "stats" not in summary:
        summary["stats"] = {}
    summary["stats"]["total_messages"] = len(messages)
    sender_set = {m.get("sender_id") for m in messages if m.get("sender_id")}
    summary["stats"]["speakers"] = len(sender_set)
    if messages:
        first_dt = messages[0].get("date", "")
        last_dt = messages[-1].get("date", "")
        summary["stats"]["time_window"] = f"{first_dt} → {last_dt}"

    # 4. 生成 HTML
    gen_time = now.strftime("%Y-%m-%d %H:%M:%S %Z")
    html = generate_html(summary, gen_time)

    report_dir = Path(REPORT_DIR)
    report_dir.mkdir(parents=True, exist_ok=True)
    date_str = now.strftime("%Y-%m-%d")
    report_path = report_dir / f"{date_str}_AI日报.html"
    report_path.write_text(html, encoding="utf-8")
    print(f"[HTML] ✅ 报告已保存: {report_path}")

    # 5. 推送到 Telegram
    caption = f"📊 {summary.get('title', 'AI 日报')} — {gen_time}"
    send_to_telegram(str(report_path), caption=caption)


if __name__ == "__main__":
    main()
