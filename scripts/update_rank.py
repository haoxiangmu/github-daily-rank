#!/usr/bin/env python3
"""GitHub 每日飙升榜生成器（仅标准库）。

数据源：
  1. GitHub Trending 日/周/月榜页面（候选 + 周期涨星）
  2. GitHub Search API 按主题补 AI & Agent / 币圈 & Web3 候选池
  3. data/snapshots.json 每日 Star 快照，算真实 24h / 7d 涨幅与排名变化

口径：
  - 有昨日快照时涨幅为实测差值；否则用 Trending 周期涨星（周/月折算日均并标注 †）。
  - 专区首期无快照时按总 Star 播种排序并明确标注，次日起切换为 24h 涨幅。
  - 中文版项目描述为机器翻译中文（Google Translate 免费端点，备选 MyMemory，
    结果缓存于 data/translations.json，原文不变不重译；翻译失败回落英文原述，
    绝不拖垮整轮更新）；英文版保持英文原述。已含中文的描述直接用原文。
"""
import datetime
import email.utils
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
OWNER = "haoxiangmu"
REPO = "github-daily-rank"
SITE = f"https://{OWNER}.github.io/{REPO}/"
GH = f"https://github.com/{OWNER}/{REPO}"
SITE_NAME = "GitHub 每日飙升榜"
KEYWORDS = ("GitHub 每日飙升榜,GitHub 热门项目,开源项目排行榜,Daily Trending,"
            "AI & Agent,币圈 & Web3,GitHub Trending,开源项目,Star 涨幅")
TZ = ZoneInfo("Asia/Shanghai")
TODAY = datetime.datetime.now(TZ).date()
TOKEN = os.environ.get("GITHUB_TOKEN", "")

# 榜单规模：全品类日榜 Top 50，专区各 Top 20，周榜 Top 50
MAIN_LIMIT = 50
SECTION_LIMIT = 20
WEEKLY_LIMIT = 50
MAIN_CARD_LIMIT = 20     # 站点主榜 1–20 精美卡片，21–50 紧凑行
SECTION_CARD_LIMIT = 10  # 站点专区 1–10 卡片，11–20 紧凑行

AI_TOPICS = ["ai-agent", "llm", "mcp", "rag", "artificial-intelligence", "generative-ai"]
WEB3_TOPICS = ["web3", "blockchain", "defi", "ethereum", "solana", "cryptocurrency"]
AGENT_WORDS = ["agent", "agents", "autonomous", "mcp", "multi-agent", "agentic"]
AI_WORDS = ["llm", "gpt", "ai", "rag", "machine learning", "deep learning",
            "transformer", "diffusion", "neural", "chatbot", "embedding", "inference"]
WEB3_WORDS = ["blockchain", "web3", "crypto", "ethereum", "solana", "defi",
              "bitcoin", "nft", "smart contract", "wallet", "onchain", "on-chain"]


def http_get(url, accept="text/html"):
    headers = {"User-Agent": "github-daily-rank/1.0", "Accept": accept}
    if TOKEN and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "ignore")


def clean(text):
    return html.unescape(re.sub(r"<[^>]+>", " ", text or "")).strip()


def num(text):
    return int(text.replace(",", "")) if text else 0


def fetch_trending(since):
    """解析 Trending 页面，返回候选列表。"""
    try:
        page = http_get(f"https://github.com/trending?since={since}")
    except Exception as e:
        print(f"WARN trending {since}: {e}", file=sys.stderr)
        return []
    out = []
    for art in re.findall(r'<article class="Box-row">(.*?)</article>', page, re.S):
        m = None
        for href in re.findall(r'href="/([\w.-]+/[\w.-]+)"', art):
            if href.split("/")[1] not in ("stargazers", "forks"):
                m = href
                break
        if not m:
            continue
        desc_m = re.search(r'<p class="col-9[^"]*">(.*?)</p>', art, re.S)
        lang_m = re.search(r'itemprop="programmingLanguage">([^<]+)<', art)
        star_m = re.search(r'/stargazers"[^>]*>.*?</svg>\s*([\d,]+)', art, re.S)
        fork_m = re.search(r'/forks"[^>]*>.*?</svg>\s*([\d,]+)', art, re.S)
        grow_m = re.search(r'([\d,]+)\s+stars?\s+(today|this week|this month)', art)
        out.append({
            "full_name": m,
            "description": clean(desc_m.group(1)) if desc_m else "",
            "language": lang_m.group(1).strip() if lang_m else "",
            "stars": num(star_m.group(1)) if star_m else 0,
            "forks": num(fork_m.group(1)) if fork_m else 0,
            "topics": [],
            "growth_trending": num(grow_m.group(1)) if grow_m else None,
            "period": since,
        })
    print(f"trending {since}: {len(out)}")
    return out


def search_topic(topic):
    since = (TODAY - datetime.timedelta(days=30)).isoformat()
    q = f"topic:{topic} pushed:>{since}"
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
        {"q": q, "sort": "stars", "order": "desc", "per_page": 30})
    for attempt in range(3):
        try:
            data = json.loads(http_get(url, "application/vnd.github+json"))
            break
        except Exception as e:
            print(f"WARN search {topic} try{attempt}: {e}", file=sys.stderr)
            time.sleep(15 * (attempt + 1))
    else:
        return []
    out = []
    for it in data.get("items", []):
        out.append({
            "full_name": it["full_name"],
            "description": it.get("description") or "",
            "language": it.get("language") or "",
            "stars": it.get("stargazers_count", 0),
            "forks": it.get("forks_count", 0),
            "topics": it.get("topics") or [],
            "growth_trending": None,
            "period": None,
        })
    print(f"search {topic}: {len(out)}")
    time.sleep(1)
    return out


def has_word(text, words):
    text = text.lower()
    return any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", text) for w in words)


def classify(repo):
    """返回 (is_ai_agent, ai_label, is_web3)。"""
    topics = " ".join(repo["topics"]).lower()
    text = f"{repo['full_name']} {repo['description']} {topics}"
    is_agent = has_word(text, AGENT_WORDS) or "ai-agent" in topics or "agents" in topics
    is_ai = is_agent or has_word(text, AI_WORDS) or any(
        t in topics for t in ("llm", "rag", "mcp", "artificial-intelligence",
                              "machine-learning", "generative-ai", "deep-learning"))
    is_web3 = has_word(text, WEB3_WORDS) or any(
        t in topics for t in ("web3", "blockchain", "defi", "ethereum",
                              "solana", "cryptocurrency", "bitcoin"))
    label = "Agent" if is_agent else ("AI" if is_ai else "")
    return is_ai, label, is_web3


def build_pool():
    pool = {}
    def merge(item, source):
        r = pool.setdefault(item["full_name"], {
            "full_name": item["full_name"], "description": "", "language": "",
            "stars": 0, "forks": 0, "topics": [], "sources": set(),
            "g_daily": None, "g_weekly": None, "g_monthly": None})
        r["sources"].add(source)
        if item["description"] and not r["description"]:
            r["description"] = item["description"]
        if item["language"] and not r["language"]:
            r["language"] = item["language"]
        r["stars"] = max(r["stars"], item["stars"])
        r["forks"] = max(r["forks"], item["forks"])
        for t in item["topics"]:
            if t not in r["topics"]:
                r["topics"].append(t)
        if item["period"]:
            r["g_" + item["period"]] = item["growth_trending"]
    for since in ("daily", "weekly", "monthly"):
        for item in fetch_trending(since):
            merge(item, "trending")
    for topic in AI_TOPICS:
        for item in search_topic(topic):
            merge(item, "ai")
    for topic in WEB3_TOPICS:
        for item in search_topic(topic):
            merge(item, "web3")
    for r in pool.values():
        is_ai, label, is_web3 = classify(r)
        r["is_ai"] = is_ai or "ai" in r["sources"]
        r["ai_label"] = label or ("AI" if r["is_ai"] else "")
        r["is_web3"] = is_web3 or "web3" in r["sources"]
        r["url"] = f"https://github.com/{r['full_name']}"
    print(f"pool total: {len(pool)}")
    return pool


def load_snapshots():
    p = ROOT / "data" / "snapshots.json"
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            d.setdefault("stars", {})
            d.setdefault("ranks", {})
            return d
        except Exception as e:
            print(f"WARN snapshots unreadable: {e}", file=sys.stderr)
    return {"stars": {}, "ranks": {}}


# ---------- 中文翻译层（免费端点 + 缓存，失败回落英文原述） ----------

TRANSLATE_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def load_translations():
    p = ROOT / "data" / "translations.json"
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception as e:
            print(f"WARN translations unreadable: {e}", file=sys.stderr)
    return {}


def is_mostly_chinese(text):
    cjk = len(re.findall(r"[一-鿿]", text or ""))
    latin = len(re.findall(r"[A-Za-z]", text or ""))
    return cjk > 0 and cjk / (cjk + latin) >= 0.25


def _translate_google(text):
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx"
           "&sl=en&tl=zh-CN&dt=t&q=" + urllib.parse.quote(text))
    req = urllib.request.Request(url, headers={"User-Agent": TRANSLATE_UA})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.loads(r.read().decode("utf-8", "ignore"))
    return "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()


def _translate_mymemory(text):
    url = ("https://api.mymemory.translated.net/get?q="
           + urllib.parse.quote(text) + "&langpair=en|zh-CN")
    req = urllib.request.Request(url, headers={"User-Agent": TRANSLATE_UA})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.loads(r.read().decode("utf-8", "ignore"))
    zh = ((data.get("responseData") or {}).get("translatedText") or "").strip()
    if "MYMEMORY WARNING" in zh.upper() or "QUERY LENGTH LIMIT" in zh.upper():
        return ""
    return zh


def translate_text(text):
    """Google 优先（失败重试 1 次），备选 MyMemory；全失败返回空串。"""
    for fn, attempts in ((_translate_google, 2), (_translate_mymemory, 1)):
        for i in range(attempts):
            try:
                zh = fn(text)
                if zh and (re.search(r"[一-鿿]", zh) or zh != text):
                    return zh
            except Exception as e:
                print(f"WARN translate via {fn.__name__} failed: {e}",
                      file=sys.stderr)
            if i + 1 < attempts:
                time.sleep(1.5)
    return ""


def ensure_translations(rows, cache):
    """给上榜项目补 description_zh；只译去重后的上榜项目，失败回落原文。

    成功译文写入 cache（key=full_name, value={en, zh}）；失败不入缓存，
    次日自动重试。已含中文的描述直接用原文。返回新增翻译条数。
    """
    seen, added = set(), 0
    for r in rows:
        name = r["full_name"]
        if name in seen:
            continue
        seen.add(name)
        desc = (r.get("description") or "").strip()
        if not desc:
            r["description_zh"] = ""
            continue
        hit = cache.get(name) or {}
        if hit.get("zh") and hit.get("en") and (
                hit["en"] == desc
                or desc.startswith(hit["en"][:60])
                or hit["en"].startswith(desc[:60])):
            # 同一描述的截断/完整变体复用译文，保护人工修正不被重译覆盖
            cache[name] = {"en": desc, "zh": hit["zh"]}
            r["description_zh"] = hit["zh"]
            continue
        if is_mostly_chinese(desc):
            cache[name] = {"en": desc, "zh": desc}
            r["description_zh"] = desc
            continue
        zh = translate_text(desc)
        time.sleep(0.35)  # 小延迟防限流
        if zh:
            cache[name] = {"en": desc, "zh": zh}
            r["description_zh"] = zh
            added += 1
        else:
            r["description_zh"] = desc  # 回落英文原述，不入缓存
    # 同名项目在多榜出现时共享译文
    by_name = {}
    for r in rows:
        if r.get("description_zh"):
            by_name[r["full_name"]] = r["description_zh"]
    for r in rows:
        if not r.get("description_zh"):
            r["description_zh"] = by_name.get(r["full_name"], "")
    print(f"translations: {len(seen)} ranked projects, {added} newly translated, "
          f"cache size {len(cache)}")
    return added


def prior_date(snap, days_back_max=3):
    for i in range(1, days_back_max + 1):
        d = (TODAY - datetime.timedelta(days=i)).isoformat()
        if d in snap["stars"]:
            return d, i
    return None, None


def compute_growth(pool, snap):
    prev, gap = prior_date(snap)
    prev_stars = snap["stars"].get(prev, {}) if prev else {}
    for r in pool.values():
        r["growth"], r["growth_src"] = None, ""
        if r["full_name"] in prev_stars and r["stars"] >= prev_stars[r["full_name"]]:
            r["growth"] = round((r["stars"] - prev_stars[r["full_name"]]) / gap)
            r["growth_src"] = "实测"
        elif r["g_daily"] is not None:
            r["growth"], r["growth_src"] = r["g_daily"], "Trending今日"
        elif r["g_weekly"] is not None:
            r["growth"], r["growth_src"] = round(r["g_weekly"] / 7), "周榜折算†"
        elif r["g_monthly"] is not None:
            r["growth"], r["growth_src"] = round(r["g_monthly"] / 30), "月榜折算†"
    return prev


def rank_section(candidates, limit):
    """返回 (榜单, 口径)。有足够涨幅数据按涨幅，否则按总 Star 播种。"""
    with_growth = [r for r in candidates if r["growth"] is not None]
    if len(with_growth) >= min(limit, 10):
        rows = sorted(with_growth, key=lambda r: -r["growth"])[:limit]
        if len(rows) < limit:
            # 首期有涨幅候选不足时，尾部按总 Star 补齐并标注口径；
            # 次日起全池有昨日快照，50 名均为实测涨幅。
            chosen = {r["full_name"] for r in rows}
            rest = sorted((r for r in candidates
                           if r["full_name"] not in chosen),
                          key=lambda r: -r["stars"])
            rows += rest[:limit - len(rows)]
            return rows, "growth_seed"
        return rows, "growth"
    return sorted(candidates, key=lambda r: -r["stars"])[:limit], "seed"


def change_label(name, section, snap, prev, idx):
    if not prev:
        return "—"
    prev_list = snap["ranks"].get(prev, {}).get(section, [])
    if name not in prev_list:
        return "NEW"
    delta = prev_list.index(name) - idx
    if delta > 0:
        return f"↑{delta}"
    if delta < 0:
        return f"↓{-delta}"
    return "—"


def fmt(n):
    return f"{n:,}"


def esc_md(text, limit=90):
    text = (text or "").replace("|", "\\|").replace("\n", " ").strip()
    return text[:limit] + ("…" if len(text) > limit else "")


MEDALS = {0: "🥇", 1: "🥈", 2: "🥉"}


TAG_EN = {"开源": "Open Source", "币圈 & Web3": "Crypto & Web3"}


def md_table(rows, section, snap, prev, mode, lang="zh"):
    if lang == "en":
        head = ("| # | Project | Change | Tag | Stars | 24h Growth | Language | "
                "Description (original) |\n|---|---|---|---|---|---|---|---|")
    else:
        head = "| # | 项目 | 变化 | 标签 | Star | 24h 涨幅 | 语言 | 描述（中文） |\n|---|---|---|---|---|---|---|---|"
    lines = [head]
    for i, r in enumerate(rows):
        medal = MEDALS.get(i, str(i + 1))
        tag = r["ai_label"] if section == "ai" else ("币圈 & Web3" if section == "web3" else
              (r["ai_label"] or ("币圈 & Web3" if r["is_web3"] else "开源")))
        if lang == "en":
            tag = TAG_EN.get(tag, tag)
        growth = "—" if mode == "seed" or r["growth"] is None else f"+{fmt(r['growth'])}"
        if r["growth_src"] and "†" in r["growth_src"]:
            growth += "†"
        lines.append(
            f"| {medal} | [{r['full_name']}]({r['url']}) | "
            f"{change_label(r['full_name'], section, snap, prev, i)} | {tag} | "
            f"{fmt(r['stars'])} | {growth} | {r['language'] or '—'} | "
            f"{esc_md(r['description'] if lang == 'en' else (r.get('description_zh') or r['description']))} |")
    return "\n".join(lines)


def mode_note(mode, section_name, lang="zh"):
    if lang == "en":
        if mode == "seed":
            return (f"> Methodology: {section_name} has no previous-day snapshot "
                    "on day one, so it is seeded by total stars; from tomorrow "
                    "it ranks by 24-hour star growth.\n")
        if mode == "growth_seed":
            return ("> Methodology: ranked by 24-hour star growth († = daily "
                    "average derived from the Trending weekly/monthly chart); "
                    "on day one the tail is filled by total stars (growth "
                    "shown as —) until snapshots cover the full pool.\n")
        return ("> Methodology: ranked by 24-hour star growth († = daily average "
                "derived from the Trending weekly/monthly chart; others are "
                "measured or Trending daily gains).\n")
    if mode == "seed":
        return (f"> 口径：{section_name}首期无昨日快照，按总 Star 播种排序；"
                "明日起切换为 24 小时涨幅排名。\n")
    if mode == "growth_seed":
        return ("> 口径：按 24 小时 Star 涨幅排名（† 为 Trending 周/月榜折算日均）；"
                "首期有涨幅候选不足，尾部按总 Star 补齐（涨幅显示 —），"
                "明日起全池有昨日快照、整榜均为实测涨幅。\n")
    return "> 口径：按 24 小时 Star 涨幅排名（† 为 Trending 周/月榜折算日均，其余为实测或 Trending 今日涨星）。\n"


def archive_dates():
    """日榜归档日期（archive/YYYY/MM/*.md），降序。"""
    base = ROOT / "archive"
    dates = []
    if base.exists():
        for f in base.rglob("*.md"):
            if "weekly" in f.parts:
                continue
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", f.stem):
                dates.append(f.stem)
    return sorted(set(dates), reverse=True)


def weekly_dates():
    """周榜归档日期（archive/weekly/*.md），降序。"""
    base = ROOT / "archive" / "weekly"
    dates = []
    if base.exists():
        for f in base.glob("*.md"):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", f.stem):
                dates.append(f.stem)
    return sorted(set(dates), reverse=True)


def group_by_month(daily, weekly):
    """[(YYYY-MM, [日榜日期升序], [周榜日期升序]), ...]，新月份在前。"""
    months = {}
    for d in daily:
        months.setdefault(d[:7], ([], []))[0].append(d)
    for d in weekly:
        months.setdefault(d[:7], ([], []))[1].append(d)
    return [(ym, sorted(v[0]), sorted(v[1]))
            for ym, v in sorted(months.items(), reverse=True)]


def archive_links(lang="zh"):
    """固定高度两栏表：最近 7 期日榜 | 最近 4 期周榜，不足用 — 占位。"""
    daily = archive_dates()[:7]
    weekly = weekly_dates()[:4]
    head = ("| 最近 7 期日榜 | 最近 4 期周榜 |" if lang == "zh"
            else "| Latest 7 Daily | Latest 4 Weekly |")
    lines = [head, "|---|---|"]
    for i in range(7):
        if i < len(daily):
            ds = daily[i]
            kind = "日榜" if lang == "zh" else "Daily"
            left = f"[{ds} · {kind}](archive/{ds[:4]}/{ds[5:7]}/{ds}.md)"
        else:
            left = "—"
        if i < len(weekly):
            ds = weekly[i]
            kind = "周榜" if lang == "zh" else "Weekly"
            right = f"[{ds} · {kind}](archive/weekly/{ds}.md)"
        else:
            right = "—"
        lines.append(f"| {left} | {right} |")
    return "\n".join(lines)


def render_archive_readme():
    """archive/README.md 索引，按年月分节。"""
    lines = ["# 历史归档 · GitHub 每日飙升榜", "",
             "每日榜单按年月归档（全品类日榜 · AI & Agent 专区 · 币圈 & Web3 专区）；"
             "每周一另有周榜。站点版归档页按月折叠，见仓库 README 的全部归档链接。", ""]
    groups = group_by_month(archive_dates(), weekly_dates())
    if not groups:
        lines.append("暂无归档。")
    for ym, daily, weekly in groups:
        y, m = ym.split("-")
        lines += [f"## {y} 年 {int(m)} 月", ""]
        for d in reversed(daily):
            lines.append(f"- [{d} · 日榜]({y}/{m}/{d}.md)")
        for d in reversed(weekly):
            lines.append(f"- [{d} · 周榜](weekly/{d}.md)")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_readme(main, ai, web3, modes, snap, prev, lang="zh"):
    date = TODAY.isoformat()
    daily_rel = f"archive/{TODAY:%Y/%m}/{date}.md"
    badges = (
        f"[![Daily Update](https://github.com/{OWNER}/{REPO}/actions/workflows/daily.yml/badge.svg)]"
        f"({GH}/actions/workflows/daily.yml)\n"
        f"[![Site](https://img.shields.io/badge/Site-GitHub%20Pages-11151d?style=flat-square)]({SITE})\n"
        f"[![Stars](https://img.shields.io/github/stars/{OWNER}/{REPO}?style=flat-square&color=f5b301)]"
        f"({GH}/stargazers)\n"
        f"[![License](https://img.shields.io/github/license/{OWNER}/{REPO}?style=flat-square)](LICENSE)")
    if lang == "en":
        return f"""<div align="center">

<img src="assets/banner.svg" alt="GitHub Daily Trending Rank banner" width="100%">

# GitHub Daily Trending Rank · GitHub 每日飙升榜

**Overall Daily Top 50 + AI & Agent Top 20 + Crypto & Web3 Top 20, auto-updated daily at 08:00 Beijing time**

{badges}

<sub>[简体中文](README.md) · <b>English</b></sub>

[🌐 Live Rankings]({SITE}) · [📅 Archive]({SITE}archive.html) · [📡 RSS]({SITE}feed.xml) · [📮 Recommend a Project]({GH}/issues/new?template=recommend.yml)

</div>

---

A daily leaderboard of trending GitHub projects and open-source repositories: we track surging projects on GitHub Trending and rank them by 24-hour star growth across three boards — Overall Daily Top 50, AI & Agent Top 20, and Crypto & Web3 Top 20 — updated automatically every day at 08:00 Beijing time.

<div align="center">

<img src="assets/share-card.svg" alt="Today's Overall Daily Top 5 share card" width="720">

<sub>Today's Overall Daily Top 5 · full boards on the [live site]({SITE})</sub>

</div>

**📍 Quick links:** [📈 Overall Daily Top 10](#-overall-daily-top-10) · [🤖 AI & Agent Top 5](#-ai--agent-top-5) · [⛓️ Crypto & Web3 Top 5](#-crypto--web3-top-5) · [🏅 Featured Badge](#-featured-badge) · [📚 Archive](#-archive) · [🔍 Methodology](#-methodology)

---

## 📈 Overall Daily Top 10

**{date} · Top 10 of today's Overall Daily Top 50**

{mode_note(modes['main'], 'The overall board', 'en')}
{md_table(main[:10], 'main', snap, prev, modes['main'], 'en')}

👉 [See today's full Top 50 and all three boards]({daily_rel})

---

## 🤖 AI & Agent Top 5

{mode_note(modes['ai'], 'AI & Agent', 'en')}
{md_table(ai[:5], 'ai', snap, prev, modes['ai'], 'en')}

---

## ⛓️ Crypto & Web3 Top 5

{mode_note(modes['web3'], 'Crypto & Web3', 'en')}
{md_table(web3[:5], 'web3', snap, prev, modes['web3'], 'en')}

---

## 🏅 Featured Badge

Ranked projects can embed this badge in their README to link back to the leaderboard:

[![GitHub Daily Rank featured project](assets/badge.svg)]({GH})

```markdown
[![GitHub Daily Rank featured project](https://raw.githubusercontent.com/{OWNER}/{REPO}/main/assets/badge.svg)]({GH})
```

---

## 📚 Archive

{archive_links(lang='en')}

- [Full archive (site)]({SITE}archive.html)

---

## 🔍 Methodology

```mermaid
flowchart LR
    A[GitHub Trending + Search API] --> B[Daily star snapshots]
    B --> C[24h / 7d growth + rank changes]
    C --> D[Chinese translation layer]
    D --> E[Three boards]
    E --> F[README zh/en]
    E --> G[Pages site]
    E --> H[RSS / sitemap]
```

<details>
<summary>Methodology details (sources, growth math, descriptions)</summary>

- **Sources:** GitHub Trending daily/weekly/monthly charts + GitHub Search API topic pools (AI & Agent / Crypto & Web3). Daily star snapshots compute real 24h / 7d growth and rank changes (NEW / ↑ / ↓).
- **No snapshot yet:** first-day or newly pooled projects use Trending period gains converted to a daily average, marked †; a board's first issue is seeded by total stars and switches to growth ranking the next day.
- **Descriptions** are the projects\' original text; the Chinese edition shows machine translations of them (see README.md).
- **Weekly board:** an extra weekly ranking is generated every Monday. The generator is open source: [scripts/update_rank.py](scripts/update_rank.py), run daily by GitHub Actions.

</details>

---

## 📮 Recommend a Project

Found a great project? [Open an issue to recommend it]({GH}/issues/new?template=recommend.yml); accepted projects join the candidate pool and get tracked for growth.

---

## 📄 License

[MIT](LICENSE)

---

<div align="center">

Updated daily at 08:00 Beijing time · If this is useful, please leave a ⭐ Star

**[🌐 Live Site]({SITE}) · [📅 Archive]({SITE}archive.html) · [📡 RSS]({SITE}feed.xml) · [🌐 简体中文](README.md)**

</div>
"""
    return f"""<div align="center">

<img src="assets/banner.svg" alt="GitHub 每日飙升榜横幅" width="100%">

# GitHub 每日飙升榜 · Daily Trending Rank

**全品类日榜 Top 50 + AI & Agent 专区 Top 20 + 币圈 & Web3 专区 Top 20，每天北京时间 08:00 自动更新**

{badges}

<sub><b>简体中文</b> · [English](README.en.md)</sub>

[🌐 在线榜单站点]({SITE}) · [📅 历史归档]({SITE}archive.html) · [📡 RSS 订阅]({SITE}feed.xml) · [📮 投稿推荐项目]({GH}/issues/new?template=recommend.yml)

</div>

---

GitHub 热门项目与开源项目排行榜：追踪 GitHub Trending 上的飙升项目，按 24 小时 Star 涨幅排名，分全品类日榜 Top 50、AI & Agent 专区 Top 20 与币圈 & Web3 专区 Top 20 三榜，每天北京时间 08:00 自动更新。

<div align="center">

<img src="assets/share-card.svg" alt="今日全品类日榜 Top 5 分享卡" width="720">

<sub>今日全品类日榜 Top 5 · 完整三榜见[在线站点]({SITE})</sub>

</div>

**📍 快速入口：** [📈 全品类日榜 Top 10](#-全品类日榜-top-10) · [🤖 AI & Agent 专区 Top 5](#-ai--agent-专区-top-5) · [⛓️ 币圈 & Web3 专区 Top 5](#-币圈--web3-专区-top-5) · [🏅 上榜徽章](#-上榜徽章) · [📚 历史归档](#-历史归档) · [🔍 数据口径与方法](#-数据口径与方法)

---

## 📈 全品类日榜 Top 10

**{date} · 今日全品类日榜 Top 50 前 10 名**

{mode_note(modes['main'], '主榜')}
{md_table(main[:10], 'main', snap, prev, modes['main'])}

👉 [查看今日完整 Top 50 与三榜详情]({daily_rel})

---

## 🤖 AI & Agent 专区 Top 5

{mode_note(modes['ai'], 'AI & Agent 专区')}
{md_table(ai[:5], 'ai', snap, prev, modes['ai'])}

---

## ⛓️ 币圈 & Web3 专区 Top 5

{mode_note(modes['web3'], '币圈 & Web3 专区')}
{md_table(web3[:5], 'web3', snap, prev, modes['web3'])}

---

## 🏅 上榜徽章

项目上榜后，可把徽章贴到你的 README，链接回本榜单：

[![GitHub Daily Rank 上榜项目](assets/badge.svg)]({GH})

```markdown
[![GitHub Daily Rank 上榜项目](https://raw.githubusercontent.com/{OWNER}/{REPO}/main/assets/badge.svg)]({GH})
```

---

## 📚 历史归档

{archive_links()}

- [全部归档（站点）]({SITE}archive.html)

---

## 🔍 数据口径与方法

```mermaid
flowchart LR
    A[GitHub Trending + Search API] --> B[每日 Star 快照]
    B --> C[24h / 7d 涨幅与排名变化]
    C --> D[中文翻译层]
    D --> E[三榜生成]
    E --> F[中英 README]
    E --> G[Pages 站点]
    E --> H[RSS / sitemap]
```

<details>
<summary>口径详情（数据源、涨幅算法、描述翻译）</summary>

- **数据源：** GitHub Trending 日/周/月榜 + GitHub Search API 主题候选池（AI & Agent / 币圈 & Web3），每日存 Star 快照算真实 24h / 7d 涨幅与排名变化（NEW / ↑ / ↓）。
- **无快照时：** 首期或新入池项目用 Trending 周期涨星折算日均并以 † 标注；专区首期按总 Star 播种排序，次日起按涨幅排名。
- **项目描述** 中文版为机器翻译中文（英文原述见 [README.en.md](README.en.md)，译文缓存于 data/translations.json，翻译失败时回落英文原述）。
- **每周一** 额外生成周榜。脚本开源：[scripts/update_rank.py](scripts/update_rank.py)，GitHub Actions 每日自动运行。

</details>

---

## 📮 投稿

发现好项目？[提交 issue 推荐]({GH}/issues/new?template=recommend.yml)，入选后会进入候选池跟踪涨幅。

---

## 📄 License

[MIT](LICENSE)

---

<div align="center">

每天北京时间 08:00 更新 · 觉得有用请点个 ⭐ Star 支持

**[🌐 在线站点]({SITE}) · [📅 历史归档]({SITE}archive.html) · [📡 RSS 订阅]({SITE}feed.xml) · [🌐 English](README.en.md)**

</div>
"""

def render_archive(main, ai, web3, modes, snap, prev):
    date = TODAY.isoformat()
    return f"""# GitHub 每日飙升榜 · {date}

[← 返回仓库首页]({GH}) · [🌐 在线站点]({SITE})

## 📈 全品类日榜 Top 50

{mode_note(modes['main'], '主榜')}
{md_table(main, 'main', snap, prev, modes['main'])}

## 🤖 AI & Agent 专区 Top 20

{mode_note(modes['ai'], 'AI & Agent 专区')}
{md_table(ai, 'ai', snap, prev, modes['ai'])}

## ⛓️ 币圈 & Web3 专区 Top 20

{mode_note(modes['web3'], '币圈 & Web3 专区')}
{md_table(web3, 'web3', snap, prev, modes['web3'])}

---
数据口径见 [README]({GH}#-数据口径与方法)。描述为机器翻译中文，英文原述见 [README.en.md]({GH}/blob/main/README.en.md)。
"""


def svg_escape(t):
    return html.escape(t or "", quote=True)


def render_banner(top1):
    date = TODAY.isoformat()
    sub = f"今日第 1 名：{top1['full_name']}" if top1 else ""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="240" viewBox="0 0 1200 240">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="0">
<stop offset="0" stop-color="#0b0e14"/><stop offset="0.7" stop-color="#11151d"/>
<stop offset="1" stop-color="#1a2130"/></linearGradient></defs>
<rect width="1200" height="240" fill="url(#g)"/>
<rect width="1200" height="3" fill="#f5b301"/>
<text x="60" y="62" font-family="sans-serif" font-size="24" fill="#f5b301" letter-spacing="8">GITHUB DAILY RANK</text>
<text x="60" y="130" font-family="sans-serif" font-size="56" font-weight="bold" fill="#ffffff">GitHub 每日飙升榜</text>
<text x="60" y="176" font-family="sans-serif" font-size="23" fill="#c9d1d9">全品类日榜 Top 50 · AI &amp; Agent 专区 Top 20 · 币圈 &amp; Web3 专区 Top 20 · 每日 08:00 更新</text>
<text x="60" y="214" font-family="sans-serif" font-size="22" fill="#94a3b8">{date} · {svg_escape(sub)}</text>
</svg>
"""

def render_share_card(main):
    date = TODAY.isoformat()
    rows = ""
    for i, r in enumerate(main[:5]):
        y = 210 + i * 78
        growth = f"+{fmt(r['growth'])}" if r["growth"] is not None else ""
        rows += (f'<text x="60" y="{y}" font-family="sans-serif" font-size="34" font-weight="bold" '
                 f'fill="#f5b301">{i + 1}</text>'
                 f'<text x="120" y="{y}" font-family="sans-serif" font-size="34" fill="#ffffff">'
                 f'{svg_escape(r["full_name"][:38])}</text>'
                 f'<text x="1140" y="{y}" text-anchor="end" font-family="sans-serif" font-size="32" '
                 f'fill="#3fb950">{growth}</text>')
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">
<rect width="1200" height="630" fill="#0b0e14"/>
<rect width="1200" height="3" fill="#f5b301"/>
<text x="60" y="90" font-family="sans-serif" font-size="52" font-weight="bold" fill="#ffffff">GitHub 每日飙升榜</text>
<text x="60" y="140" font-family="sans-serif" font-size="28" fill="#8b949e">{date} · 全品类日榜 Top 5 · {OWNER}.github.io/{REPO}</text>
{rows}
<text x="60" y="600" font-family="sans-serif" font-size="24" fill="#8b949e">AI &amp; Agent / 币圈 &amp; Web3 专区见站点 · 每日 08:00 更新</text>
</svg>
"""


BADGE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="260" height="40" viewBox="0 0 260 40">
<rect width="260" height="40" rx="6" fill="#0d1117"/>
<rect width="150" height="40" rx="6" fill="#1f3a5f"/>
<text x="75" y="26" text-anchor="middle" font-family="sans-serif" font-size="15" fill="#ffffff">GitHub Daily Rank</text>
<text x="205" y="26" text-anchor="middle" font-family="sans-serif" font-size="15" fill="#f5b301">上榜项目 ★</text>
</svg>
"""


CSS = """
:root{
--bg:#0b0e14;--surface:#11151d;--surface-2:#161c26;--surface-3:#1c2431;
--border:#232b38;--border-strong:#2e394a;--text:#e8edf5;--muted:#94a3b8;
--faint:#64748b;--accent:#f5b301;--accent-ink:#161200;--green:#34d399;
--red:#f87171;--link:#7cc4ff;--star:#fbbf24;
--ai:#c4b5fd;--agent:#93c5fd;--web3:#67e8f9;--oss:#cbd5e1;
--shadow:0 1px 2px rgba(0,0,0,.35),0 8px 24px -16px rgba(0,0,0,.6);
--radius:16px;--maxw:1040px;
--font:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif;
--mono:ui-monospace,"SF Mono",SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace}
@media(prefers-color-scheme:light){:root{
--bg:#f6f7f9;--surface:#ffffff;--surface-2:#f1f4f8;--surface-3:#e7ecf2;
--border:#e2e8f0;--border-strong:#cbd5e1;--text:#0f172a;--muted:#526179;
--faint:#8494ab;--accent:#d97706;--accent-ink:#ffffff;--green:#059669;
--red:#dc2626;--link:#0969da;--star:#d97706;
--ai:#7c3aed;--agent:#2563eb;--web3:#0891b2;--oss:#64748b;
--shadow:0 1px 2px rgba(15,23,42,.05),0 10px 28px -18px rgba(15,23,42,.25)}}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--text);font-family:var(--font);
font-size:16px;line-height:1.55;-webkit-font-smoothing:antialiased;
font-variant-numeric:tabular-nums}
a{color:var(--link);text-decoration:none}
a:hover{text-decoration:underline;text-underline-offset:3px}
a:focus-visible,button:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:6px}
/* ---------- Hero ---------- */
header.hero{position:relative;overflow:hidden;text-align:center;
padding:56px 20px 40px;border-bottom:1px solid var(--border);
background:
 radial-gradient(720px 300px at 50% -120px,rgba(245,179,1,.14),transparent 65%),
 radial-gradient(560px 260px at 85% -80px,rgba(96,140,255,.10),transparent 65%),
 linear-gradient(180deg,var(--surface-2),var(--bg))}
header.hero::before{content:"";position:absolute;inset:0;pointer-events:none;
background-image:linear-gradient(var(--border) 1px,transparent 1px),
linear-gradient(90deg,var(--border) 1px,transparent 1px);
background-size:44px 44px;opacity:.16;
-webkit-mask-image:radial-gradient(640px 300px at 50% 0,#000 30%,transparent 75%);
mask-image:radial-gradient(640px 300px at 50% 0,#000 30%,transparent 75%)}
header.hero>*{position:relative}
.kicker{font-family:var(--mono);letter-spacing:.42em;text-indent:.42em;
color:var(--accent);font-size:12px;font-weight:700}
header.hero h1{margin:14px 0 8px;font-size:clamp(30px,5.4vw,46px);
line-height:1.15;letter-spacing:-.01em;font-weight:800}
header.hero .sub{color:var(--muted);margin:4px 0;font-size:15px}
header.hero .sub.en{color:var(--faint);font-size:13px}
.stats{display:flex;justify-content:center;flex-wrap:wrap;gap:8px;margin:24px auto 0;max-width:760px}
.stat{background:var(--surface);border:1px solid var(--border);border-radius:12px;
padding:8px 16px;min-width:118px;box-shadow:var(--shadow)}
.stat b{display:block;font-family:var(--mono);font-size:18px;line-height:1.3}
.stat span{color:var(--muted);font-size:12px}
.stat b.gold{color:var(--accent)}.stat b.green{color:var(--green)}
/* ---------- Sticky segmented nav ---------- */
nav.tabs{position:sticky;top:12px;z-index:20;display:flex;gap:4px;
justify-content:center;flex-wrap:wrap;width:fit-content;max-width:calc(100vw - 24px);
margin:-22px auto 0;padding:5px;border-radius:999px;
background:color-mix(in srgb,var(--surface) 78%,transparent);
border:1px solid var(--border-strong);box-shadow:var(--shadow);
backdrop-filter:blur(14px) saturate(1.4);-webkit-backdrop-filter:blur(14px) saturate(1.4)}
nav.tabs button{appearance:none;border:0;background:transparent;color:var(--muted);
font:inherit;font-size:14px;font-weight:600;padding:8px 18px;border-radius:999px;
cursor:pointer;white-space:nowrap;transition:background .18s ease,color .18s ease}
nav.tabs button:hover{color:var(--text);background:var(--surface-3)}
nav.tabs button.active{background:var(--accent);color:var(--accent-ink)}
/* ---------- Board ---------- */
main{max-width:var(--maxw);margin:0 auto;padding:32px 16px 64px}
section.board h2{font-size:21px;margin:0 0 6px;letter-spacing:-.01em}
.note{color:var(--muted);font-size:13px;margin:0 0 18px;max-width:860px}
.card{position:relative;display:flex;gap:16px;align-items:center;
background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);
padding:16px 20px;margin-bottom:10px;box-shadow:var(--shadow);
transition:transform .18s ease,border-color .18s ease}
.card:hover{transform:translateY(-2px);border-color:var(--border-strong)}
.card.top1,.card.top2,.card.top3{padding:20px;background:linear-gradient(180deg,var(--surface-2),var(--surface))}
.card.top1{border-color:rgba(245,179,1,.55)}
.card.top1::before,.card.top2::before,.card.top3::before{content:"";position:absolute;
left:0;top:14px;bottom:14px;width:3px;border-radius:3px}
.card.top1::before{background:linear-gradient(180deg,#ffd34d,#f5b301)}
.card.top2::before{background:linear-gradient(180deg,#e2e8f0,#94a3b8)}
.card.top3::before{background:linear-gradient(180deg,#f0a35e,#b45309)}
.rank{width:40px;height:40px;border-radius:12px;flex:none;display:flex;
align-items:center;justify-content:center;font-family:var(--mono);
font-weight:800;font-size:16px;background:var(--surface-3);color:var(--muted);
border:1px solid var(--border)}
.top1 .rank,.top2 .rank,.top3 .rank{width:48px;height:48px;font-size:20px;border:0}
.top1 .rank{background:linear-gradient(145deg,#ffd34d,#f5b301);color:#231a00}
.top2 .rank{background:linear-gradient(145deg,#e8eef6,#aeb9c6);color:#1e293b}
.top3 .rank{background:linear-gradient(145deg,#f0a35e,#c26a1b);color:#fff7ed}
.body{flex:1;min-width:0}
.name{font-weight:700;font-size:16.5px;line-height:1.35;word-break:break-all;
display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.name a{color:var(--text)}
.name a:hover{color:var(--link)}
.top1 .name,.top2 .name,.top3 .name{font-size:18px}
.chg{font-family:var(--mono);font-size:11px;font-weight:700;line-height:1;
padding:3px 7px;border-radius:999px;background:var(--surface-3);color:var(--muted)}
.chg.new{background:var(--accent);color:var(--accent-ink)}
.chg.up{color:var(--green)}.chg.down{color:var(--red)}
.desc{color:var(--muted);font-size:13.5px;margin-top:4px;
display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.meta{margin-top:8px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;
color:var(--faint);font-size:12.5px}
.tag{font-size:11.5px;font-weight:700;line-height:1;padding:4px 9px;border-radius:999px;
border:1px solid currentColor;background:color-mix(in srgb,currentColor 10%,transparent)}
.tag.ai{color:var(--ai)}.tag.agent{color:var(--agent)}
.tag.web3{color:var(--web3)}.tag.oss{color:var(--oss)}
.lang{display:inline-flex;align-items:center;gap:6px}
.lang i{width:10px;height:10px;border-radius:50%;flex:none;
box-shadow:inset 0 0 0 1px rgba(127,140,160,.35)}
.num{text-align:right;flex:none;min-width:104px}
.growth{font-family:var(--mono);color:var(--green);font-weight:800;font-size:18px;line-height:1.25}
.top1 .growth{font-size:21px}
.growth.seed{color:var(--faint)}
.bar{height:4px;border-radius:4px;background:var(--surface-3);margin:6px 0 6px auto;width:96px;overflow:hidden}
.bar i{display:block;height:100%;border-radius:4px;
background:linear-gradient(90deg,var(--green),color-mix(in srgb,var(--green) 55%,var(--accent)))}
.stars{color:var(--muted);font-size:12.5px;font-family:var(--mono)}
.stars b{color:var(--star);font-weight:700}
/* ---------- Compact rows (21–50 / 11–20) ---------- */
.more-head{display:flex;align-items:center;gap:14px;margin:28px 0 14px;
color:var(--muted);font-size:14px;font-weight:700;letter-spacing:.02em}
.more-head::before,.more-head::after{content:"";flex:1;height:1px;background:var(--border)}
.compact{display:flex;flex-direction:column;background:var(--surface);
border:1px solid var(--border);border-radius:var(--radius);overflow:hidden;box-shadow:var(--shadow)}
.crow{display:flex;align-items:center;gap:14px;padding:11px 18px;
border-bottom:1px solid var(--border);transition:background .15s ease}
.crow:last-child{border-bottom:0}
.crow:hover{background:var(--surface-2)}
.crank{width:34px;flex:none;text-align:center;font-family:var(--mono);
font-weight:800;font-size:14px;color:var(--muted)}
.cbody{flex:1;min-width:0}
.cname{font-weight:700;font-size:15px;line-height:1.35;word-break:break-all;
display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.cname a{color:var(--text)}.cname a:hover{color:var(--link)}
.cdesc{color:var(--muted);font-size:13px;margin-top:2px;white-space:nowrap;
overflow:hidden;text-overflow:ellipsis}
.cmeta{margin-top:5px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;
color:var(--faint);font-size:12px}
.cnum{text-align:right;flex:none;min-width:92px}
.cgrowth{font-family:var(--mono);color:var(--green);font-weight:800;font-size:15.5px;line-height:1.3}
.cgrowth.seed{color:var(--faint)}
/* ---------- Archive / footer ---------- */
.archive{display:flex;flex-direction:column;gap:8px}
.archive a{display:flex;justify-content:space-between;align-items:center;gap:12px;
background:var(--surface);border:1px solid var(--border);border-radius:12px;
padding:14px 18px;color:var(--text);box-shadow:var(--shadow);
transition:transform .18s ease,border-color .18s ease}
.archive a:hover{transform:translateY(-1px);border-color:var(--border-strong);text-decoration:none}
.archive .d{font-family:var(--mono);font-weight:700}
.archive .arr{color:var(--faint)}
details.month{background:var(--surface);border:1px solid var(--border);
border-radius:14px;margin:12px 0;padding:6px 16px 14px;box-shadow:var(--shadow)}
details.month summary{cursor:pointer;font-weight:700;font-size:16px;
padding:10px 2px;color:var(--text)}
details.month summary .cnt{color:var(--muted);font-weight:400;font-size:13px}
.days{display:grid;grid-template-columns:repeat(7,1fr);gap:8px;margin-top:8px}
.days a{display:block;text-align:center;padding:9px 2px;border:1px solid var(--border);
border-radius:10px;color:var(--text);text-decoration:none;font-size:13px;
font-family:var(--mono)}
.days a:hover{border-color:var(--accent);text-decoration:none}
.days a.weekly{border-color:var(--accent);color:var(--star);font-weight:700}
footer{text-align:center;color:var(--muted);font-size:13px;line-height:1.9;
padding:34px 16px 44px;border-top:1px solid var(--border)}
/* ---------- Responsive ---------- */
@media(max-width:640px){
 header.hero{padding:40px 16px 34px}
 .stat{min-width:calc(50% - 8px);flex:1}
 nav.tabs{top:8px;border-radius:20px;padding:5px}
 nav.tabs button{padding:8px 12px;font-size:13px}
 main{padding:26px 12px 52px}
 .card{gap:12px;padding:14px 14px 14px 16px;align-items:flex-start}
 .card.top1,.card.top2,.card.top3{padding:16px 14px 16px 16px}
 .rank{width:34px;height:34px;font-size:14px;border-radius:10px}
 .top1 .rank,.top2 .rank,.top3 .rank{width:40px;height:40px;font-size:17px}
 .name{font-size:15px}.top1 .name,.top2 .name,.top3 .name{font-size:16px}
 .num{min-width:82px}.growth{font-size:16px}.top1 .growth{font-size:18px}
 .bar{width:76px}
 .crow{gap:10px;padding:10px 12px}.crank{width:28px;font-size:13px}
 .cname{font-size:14px}.cnum{min-width:76px}.cgrowth{font-size:14.5px}}
@media(max-width:380px){
 .desc{-webkit-line-clamp:3}
 .num{min-width:72px}.stars{font-size:11.5px}
 nav.tabs button{padding:7px 9px;font-size:12.5px}}
@media(prefers-reduced-motion:reduce){
 html{scroll-behavior:auto}
 *,*::before,*::after{transition:none!important;animation:none!important}
 .card:hover,.archive a:hover{transform:none}}
"""

JS = """
function show(id,btn){document.querySelectorAll('section.board').forEach(function(s){
s.style.display=(s.id===id)?'block':'none';});
document.querySelectorAll('nav.tabs button[data-board]').forEach(function(b){
var on=b.dataset.board===id;b.classList.toggle('active',on);
b.setAttribute('aria-selected',on?'true':'false');});
if(history.replaceState)history.replaceState(null,'','#'+id);}
window.addEventListener('load',function(){var h=location.hash.replace('#','');
if(['main','ai','web3'].indexOf(h)>=0)show(h);});
"""


LANG_COLORS = {
    "Python": "#3572A5", "TypeScript": "#3178C6", "JavaScript": "#F1E05A",
    "Rust": "#DEA584", "Go": "#00ADD8", "C++": "#F34B7D", "C": "#555555",
    "Java": "#B07219", "Dart": "#00B4AB", "Solidity": "#AA6746",
    "Shell": "#89E051", "HTML": "#E34C26", "CSS": "#663399", "Vue": "#41B883",
    "Swift": "#F05138", "Kotlin": "#A97BFF", "Ruby": "#701516", "PHP": "#4F5D95",
    "Jupyter Notebook": "#DA5B0B", "C#": "#178600", "Zig": "#EC915C",
    "Move": "#4A137A", "Cairo": "#FF4A48", "Anchor": "#000000",
}


def html_cards(rows, section, snap, prev, mode):
    """分层展示：前 card_limit 名精美卡片，其余紧凑列表行。"""
    card_limit = MAIN_CARD_LIMIT if section == "main" else SECTION_CARD_LIMIT
    growths = [r["growth"] for r in rows
               if mode != "seed" and r["growth"] is not None]
    max_growth = max(growths) if growths else 0
    out = []
    for i, r in enumerate(rows):
        tag = r["ai_label"] if section == "ai" else ("币圈 & Web3" if section == "web3" else
              (r["ai_label"] or ("币圈 & Web3" if r["is_web3"] else "开源")))
        tag_cls = {"AI": "tag ai", "Agent": "tag agent",
                   "币圈 & Web3": "tag web3"}.get(tag, "tag oss")
        tag_label = {"币圈 & Web3": "币圈 & Web3 · Crypto & Web3",
                     "开源": "开源 · Open Source"}.get(tag, tag)
        if mode == "seed" or r["growth"] is None:
            growth = '<div class="growth seed">—</div>'
            cgrowth = '<div class="cgrowth seed">—</div>'
            bar = ""
        else:
            pct = max(4, round(r["growth"] / max_growth * 100)) if max_growth else 0
            growth = f'<div class="growth">+{fmt(r["growth"])}</div>'
            cgrowth = f'<div class="cgrowth">+{fmt(r["growth"])}</div>'
            bar = f'<div class="bar" aria-hidden="true"><i style="width:{pct}%"></i></div>'
        chg = change_label(r["full_name"], section, snap, prev, i)
        chg_cls = ("chg new" if chg == "NEW" else
                   "chg up" if chg.startswith("↑") else
                   "chg down" if chg.startswith("↓") else "chg")
        lang = r["language"] or "—"
        lang_color = LANG_COLORS.get(lang, "#8b949e")
        top_cls = f" top{i + 1}" if i < 3 else ""
        if i == card_limit and len(rows) > card_limit:
            out.append(f'<h3 class="more-head">{card_limit + 1}–{len(rows)} 名'
                       f' · Ranks {card_limit + 1}–{len(rows)}</h3>'
                       '<div class="compact">')
        if i >= card_limit:
            out.append(f"""<article class="crow"><div class="crank">{i + 1}</div>
<div class="cbody"><div class="cname"><a href="{r['url']}">{html.escape(r['full_name'])}</a>
<span class="{chg_cls}">{chg}</span></div>
<div class="cdesc" title="{html.escape(r['description'][:300], quote=True)}">{html.escape((r.get('description_zh') or r['description'])[:160])}</div>
<div class="cmeta"><span class="{tag_cls}">{html.escape(tag_label)}</span>
<span class="lang"><i style="background:{lang_color}"></i>{html.escape(lang)}</span></div></div>
<div class="cnum">{cgrowth}<div class="stars"><b>★</b> {fmt(r['stars'])}</div></div></article>""")
            continue
        out.append(f"""<article class="card{top_cls}"><div class="rank">{i + 1}</div>
<div class="body"><div class="name"><a href="{r['url']}">{html.escape(r['full_name'])}</a>
<span class="{chg_cls}">{chg}</span></div>
<div class="desc" title="{html.escape(r['description'][:300], quote=True)}">{html.escape((r.get('description_zh') or r['description'])[:160])}</div>
<div class="meta"><span class="{tag_cls}">{html.escape(tag_label)}</span>
<span class="lang"><i style="background:{lang_color}"></i>{html.escape(lang)}</span>
<span>Fork {fmt(r['forks'])}</span></div></div>
<div class="num">{growth}{bar}<div class="stars"><b>★</b> {fmt(r['stars'])}</div></div></article>""")
    if len(rows) > card_limit:
        out.append("</div>")
    return "\n".join(out)

def json_ld(canonical, item_list=None):
    graph = [{
        "@type": "WebSite", "name": SITE_NAME, "url": SITE,
        "inLanguage": "zh-CN",
        "description": "全品类日榜、AI & Agent 专区、币圈 & Web3 专区，每天 08:00 更新的 GitHub 热门开源项目排行榜。",
        "publisher": {"@type": "Person", "name": OWNER, "url": f"https://github.com/{OWNER}"},
    }]
    if item_list:
        graph.append({
            "@type": "ItemList", "name": f"{SITE_NAME}全品类日榜 Top {MAIN_LIMIT}",
            "url": canonical, "numberOfItems": len(item_list),
            "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": name, "url": url}
                for i, (name, url) in enumerate(item_list)],
        })
    data = {"@context": "https://schema.org", "@graph": graph}
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def html_page(title, desc, canonical, body, css_href="style.css", prefix="",
              item_list=None):
    t, d = html.escape(title), html.escape(desc)
    og_image = SITE + "og-image.png"
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{t}</title>
<meta name="description" content="{d}">
<meta name="keywords" content="{KEYWORDS}">
<meta name="author" content="{OWNER}">
<meta name="robots" content="index,follow">
<meta name="theme-color" content="#0d1117">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:locale" content="zh_CN">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:type" content="website">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{og_image}">
<meta property="og:image:width" content="1280">
<meta property="og:image:height" content="640">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{t}">
<meta name="twitter:description" content="{d}">
<meta name="twitter:image" content="{og_image}">
<link rel="canonical" href="{canonical}">
<link rel="icon" type="image/svg+xml" href="{prefix}favicon.svg">
<link rel="alternate" type="application/rss+xml" title="{SITE_NAME} RSS" href="{prefix}feed.xml">
<link rel="stylesheet" href="{css_href}">
<script type="application/ld+json">{json_ld(canonical, item_list)}</script>
</head><body>{body}
<footer>GitHub 每日飙升榜 · Daily Trending Rank · 每天北京时间 08:00 更新 Updated daily 08:00 Beijing time<br>
<a href="{GH}">GitHub 仓库 Repository</a> ·
<a href="{prefix}feed.xml">RSS 订阅 RSS Feed</a> ·
<a href="{GH}/issues/new?template=recommend.yml">投稿推荐 Recommend</a></footer>
</body></html>
"""


def render_site(main, ai, web3, modes, snap, prev, daily_rel):
    date = TODAY.isoformat()
    boards = ""
    for sec, rows, label in (("main", main, f"全品类日榜 Top {MAIN_LIMIT} · Overall Daily Top {MAIN_LIMIT}"),
                             ("ai", ai, f"AI & Agent 专区 Top {SECTION_LIMIT} · AI & Agent Top {SECTION_LIMIT}"),
                             ("web3", web3, f"币圈 & Web3 专区 Top {SECTION_LIMIT} · Crypto & Web3 Top {SECTION_LIMIT}")):
        display = "block" if sec == "main" else "none"
        note = ("首期无昨日快照，按总 Star 播种排序，明日起按 24h 涨幅。"
                " Seeded by total stars on day one; growth ranking from tomorrow."
                if modes[sec] == "seed" else
                "按 24 小时 Star 涨幅排名（† 为折算日均）；首期尾部按总 Star 补齐，明日起整榜实测。"
                " Ranked by 24h growth; day-one tail filled by total stars."
                if modes[sec] == "growth_seed" else
                "按 24 小时 Star 涨幅排名，† 为 Trending 周/月榜折算日均。"
                " Ranked by 24h star growth († = derived daily average).")
        boards += (f'<section class="board" id="{sec}" style="display:{display}">'
                   f'<h2>{html.escape(label)}</h2><p class="note">{date} · {note} 描述为机器翻译中文（悬停查看英文原述），英文版见 README.en.md。 Descriptions are machine-translated into Chinese; hover for the original English.</p>'
                   f'{html_cards(rows, sec, snap, prev, modes[sec])}</section>')
    total_growth = sum(r["growth"] for r in main if r["growth"] is not None)
    top1 = main[0] if main else None
    top1_growth = (f"+{fmt(top1['growth'])}"
                   if top1 and top1["growth"] is not None else "—")
    body = f"""<header class="hero"><div class="kicker">GITHUB DAILY RANK</div>
<h1>GitHub 每日飙升榜</h1>
<p class="sub">全品类日榜 Top 50 · AI &amp; Agent 专区 Top 20 · 币圈 &amp; Web3 专区 Top 20</p>
<p class="sub en">Overall Daily Top 50 · AI &amp; Agent Top 20 · Crypto &amp; Web3 Top 20</p>
<div class="stats">
<div class="stat"><b>{date}</b><span>本期日期 Issue Date</span></div>
<div class="stat"><b class="gold">{top1_growth}</b><span>榜首 24h 涨幅 Top Growth</span></div>
<div class="stat"><b class="green">+{fmt(total_growth)}</b><span>Top 50 总涨幅 Total Growth</span></div>
<div class="stat"><b>08:00</b><span>每天更新 Daily (Beijing)</span></div>
</div></header>
<nav class="tabs" role="tablist" aria-label="榜单切换 Boards">
<button type="button" role="tab" data-board="main" aria-selected="true" class="active" onclick="show('main',this)">今日榜 Today</button>
<button type="button" role="tab" data-board="ai" aria-selected="false" onclick="show('ai',this)">AI &amp; Agent 专区</button>
<button type="button" role="tab" data-board="web3" aria-selected="false" onclick="show('web3',this)">币圈 &amp; Web3</button>
<button type="button" onclick="location.href='archive.html'">历史归档 Archive</button></nav>
<main>{boards}</main><script>{JS}</script>"""
    desc = (f"{date} GitHub 每日飙升榜：全品类 Top 50、AI & Agent 专区 Top 20、币圈 & Web3 专区 Top 20，"
            "按 24 小时 Star 涨幅排名，每天 08:00 更新。")
    top10 = [(r["full_name"], r["url"]) for r in main]
    index = html_page(f"GitHub 每日飙升榜 {date} | Daily Trending Rank · AI & Agent · 币圈 & Web3",
                      desc, SITE, body, item_list=top10)
    daily = html_page(f"GitHub 每日飙升榜 {date} | 全品类 Top 50 · AI & Agent · 币圈 & Web3",
                      desc, SITE + daily_rel, body, css_href="../style.css",
                      prefix="../", item_list=top10)
    return index, daily


def render_archive_index():
    groups = group_by_month(daily_pages(), weekly_dates())
    blocks = []
    for i, (ym, daily, weekly) in enumerate(groups):
        y, m = ym.split("-")
        chips = []
        for d in daily:
            chips.append(f'<a href="d/{d}.html" title="{d} · 日榜">{d[5:]}</a>')
        for d in weekly:
            chips.append(f'<a class="weekly" '
                         f'href="{GH}/blob/main/archive/weekly/{d}.md" '
                         f'title="{d} · 周榜">周榜 {d[5:]}</a>')
        open_attr = " open" if i == 0 else ""
        blocks.append(
            f'<details class="month"{open_attr}>'
            f"<summary>{y} 年 {int(m)} 月 "
            f'<span class="cnt">（日榜 {len(daily)} 期 · 周榜 {len(weekly)} 期）</span>'
            f'</summary><div class="days">{"".join(chips)}</div></details>')
    links = "\n".join(blocks)
    body = f"""<header class="hero"><div class="kicker">ARCHIVE</div>
<h1>历史归档 Archive</h1>
<p class="sub">全品类日榜 · AI &amp; Agent 专区 · 币圈 &amp; Web3 专区</p>
<p class="sub en">Overall Daily Top 50 · AI &amp; Agent Top 20 · Crypto &amp; Web3 Top 20</p>
</header>
<nav class="tabs" aria-label="导航 Navigation">
<button type="button" onclick="location.href='index.html'">← 今日榜单 Today</button>
<button type="button" class="active" aria-current="page">历史归档 Archive</button></nav>
<main>{links or '<p class="note">暂无</p>'}</main>"""
    return html_page("历史归档 | GitHub 每日飙升榜",
                     "GitHub 每日飙升榜历史归档：全品类、AI & Agent、币圈 & Web3 每日榜单。",
                     SITE + "archive.html", body)

FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect width="64" height="64" rx="12" fill="#0d1117"/>
<path d="M12 44 L26 30 L36 38 L52 18" fill="none" stroke="#f5b301" stroke-width="6"
 stroke-linecap="round" stroke-linejoin="round"/>
<path d="M40 18 h12 v12" fill="none" stroke="#f5b301" stroke-width="6"
 stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""


def daily_pages():
    """docs/d 下全部每日页日期，降序。"""
    return sorted((p.stem for p in (ROOT / "docs" / "d").glob("*.html")
                   if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.stem)), reverse=True)


def render_sitemap():
    dates = daily_pages()
    latest = dates[0] if dates else TODAY.isoformat()
    entries = [(SITE, latest, "daily", "1.0"),
               (SITE + "archive.html", latest, "daily", "0.8")]
    for i, d in enumerate(dates):
        entries.append((f"{SITE}d/{d}.html", d,
                        "daily" if i == 0 else "monthly",
                        "0.9" if i == 0 else "0.6"))
    urls = "\n".join(
        f"<url><loc>{loc}</loc><lastmod>{mod}</lastmod>"
        f"<changefreq>{freq}</changefreq><priority>{pri}</priority></url>"
        for loc, mod, freq, pri in entries)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"{urls}\n</urlset>\n")


def render_robots():
    return f"User-agent: *\nAllow: /\n\nSitemap: {SITE}sitemap.xml\n"


def render_feed(limit=30):
    items = ""
    for d in daily_pages()[:limit]:
        dt = datetime.datetime.combine(datetime.date.fromisoformat(d),
                                       datetime.time(8, 0), tzinfo=TZ)
        title = (f"GitHub 每日飙升榜 {d} | 全品类日榜 · AI & Agent 专区 · "
                 "币圈 & Web3 专区")
        desc = (f"{d} GitHub 热门开源项目排行榜：全品类日榜 Top 50、"
                "AI & Agent 专区 Top 20、币圈 & Web3 专区 Top 20，"
                "按 24 小时 Star 涨幅排名。")
        link = f"{SITE}d/{d}.html"
        items += (f"<item><title>{html.escape(title)}</title>"
                  f"<link>{link}</link><guid isPermaLink=\"true\">{link}</guid>"
                  f"<pubDate>{email.utils.format_datetime(dt)}</pubDate>"
                  f"<description>{html.escape(desc)}</description></item>\n")
    now = email.utils.format_datetime(datetime.datetime.now(TZ))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<title>{SITE_NAME} · Daily Trending Rank</title>
<link>{SITE}</link>
<description>全品类日榜、AI &amp; Agent 专区、币圈 &amp; Web3 专区，每天北京时间 08:00 更新的 GitHub 热门开源项目排行榜。</description>
<language>zh-CN</language>
<lastBuildDate>{now}</lastBuildDate>
{items}</channel></rss>
"""


def render_404():
    body = """<header class="hero"><div class="kicker">404</div>
<h1>页面不存在 Page Not Found</h1>
<p class="sub">这个页面可能已移动，或地址有误。</p>
<p class="sub en">This page may have moved, or the address is wrong.</p>
</header>
<nav class="tabs" aria-label="导航 Navigation">
<button type="button" class="active" onclick="location.href='index.html'">今日榜单 Today</button>
<button type="button" onclick="location.href='archive.html'">历史归档 Archive</button></nav>
<main><p class="note" style="text-align:center">全品类日榜 · AI &amp; Agent 专区 ·
币圈 &amp; Web3 专区，每天北京时间 08:00 更新。<br>
Overall Daily Top 50 · AI &amp; Agent Top 20 · Crypto &amp; Web3 Top 20, updated daily 08:00 Beijing time.</p></main>"""
    return html_page("404 页面不存在 | GitHub 每日飙升榜",
                     "页面不存在，返回 GitHub 每日飙升榜今日榜单：全品类日榜、AI & Agent 专区、币圈 & Web3 专区。",
                     SITE + "404.html", body)

def render_og_image(path):
    """1280x640 分享图。PIL/中文字体不可用时保留已有图，不让每日任务失败。"""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("WARN PIL unavailable, keep existing og-image.png", file=sys.stderr)
        return False
    font_candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
    ]
    font_path = next((p for p in font_candidates if Path(p).exists()), None)
    if not font_path:
        print("WARN no CJK font, keep existing og-image.png", file=sys.stderr)
        return False
    img = Image.new("RGB", (1280, 640), (13, 17, 23))
    dr = ImageDraw.Draw(img)
    for x in range(1280):  # 横向渐变：深蓝 -> 紫
        t = x / 1279
        dr.line([(x, 0), (x, 640)],
                fill=(int(13 + 97 * t), int(17 + 47 * t), int(23 + 178 * t)))
    dr.rectangle([0, 470, 1280, 640], fill=(13, 17, 23))
    f = lambda s: ImageFont.truetype(font_path, s)
    dr.text((80, 80), "GITHUB DAILY RANK", font=f(34), fill=(139, 148, 158))
    dr.text((80, 140), "GitHub 每日飙升榜", font=f(96), fill=(255, 255, 255))
    dr.text((80, 280), "全品类日榜 Top 50", font=f(52), fill=(245, 179, 1))
    dr.text((80, 355), "AI & Agent 专区 Top 20 · 币圈 & Web3 专区 Top 20", font=f(38),
            fill=(201, 209, 217))
    dr.text((80, 515), f"{TODAY.isoformat()} · 每天北京时间 08:00 更新",
            font=f(40), fill=(230, 237, 243))
    dr.text((80, 575), f"{OWNER}.github.io/{REPO}", font=f(32),
            fill=(88, 166, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    print("wrote", path)
    return True


def weekly_rows(pool, snap):
    """周榜行：优先 7d 快照差值，否则 Trending 周榜涨星。"""
    week_ago = (TODAY - datetime.timedelta(days=7)).isoformat()
    base = snap["stars"].get(week_ago, {})
    rows = []
    for r in pool.values():
        g, derived = None, False
        if r["full_name"] in base:
            g = r["stars"] - base[r["full_name"]]
        elif r["g_weekly"] is not None:
            g = r["g_weekly"]
        elif r["g_monthly"] is not None:
            g, derived = round(r["g_monthly"] * 7 / 30), True
        elif r["g_daily"] is not None:
            g, derived = r["g_daily"] * 7, True
        if g is not None:
            rows.append((g, r, derived))
    rows.sort(key=lambda x: -x[0])
    rows = rows[:WEEKLY_LIMIT]
    if len(rows) < WEEKLY_LIMIT:
        chosen = {r["full_name"] for _, r, _ in rows}
        rest = sorted((r for r in pool.values()
                       if r["full_name"] not in chosen),
                      key=lambda r: -r["stars"])
        rows += [(None, r, False) for r in rest[:WEEKLY_LIMIT - len(rows)]]
    return rows


def render_weekly(pool, snap):
    """周一生成周榜。"""
    rows = weekly_rows(pool, snap)
    lines = [f"# GitHub 每周飙升榜 Top {WEEKLY_LIMIT} · {TODAY.isoformat()}", "",
             f"[← 返回仓库首页]({GH}) · [🌐 在线站点]({SITE})", "",
             "> 口径：优先 7 天快照差值，其次 Trending 周榜涨星；† 为月榜/日榜折算周涨幅，首期尾部按总 Star 补齐（涨幅显示 —）。",
             "",
             "| # | 项目 | Star | 本周涨幅 | 语言 | 描述（中文） |",
             "|---|---|---|---|---|---|"]
    for i, (g, r, derived) in enumerate(rows):
        growth = "—" if g is None else f"+{fmt(g)}" + ("†" if derived else "")
        lines.append(f"| {MEDALS.get(i, i + 1)} | [{r['full_name']}]({r['url']}) | "
                     f"{fmt(r['stars'])} | {growth} | {r['language'] or '—'} | "
                     f"{esc_md(r.get('description_zh') or r['description'])} |")
    return "\n".join(lines) + "\n"


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    print("wrote", path.relative_to(ROOT))


def main():
    pool = build_pool()
    if len(pool) < 20:
        print("ERROR pool too small, abort to avoid overwriting good data", file=sys.stderr)
        return 1
    snap = load_snapshots()
    prev = compute_growth(pool, snap)
    all_repos = list(pool.values())
    main, main_mode = rank_section(all_repos, MAIN_LIMIT)
    ai, ai_mode = rank_section([r for r in all_repos if r["is_ai"]], SECTION_LIMIT)
    web3, web3_mode = rank_section([r for r in all_repos if r["is_web3"]], SECTION_LIMIT)
    modes = {"main": main_mode, "ai": ai_mode, "web3": web3_mode}
    print("modes", modes)
    # 中文翻译层：只译三榜（+周一的周榜）去重后的上榜项目，失败回落英文
    translations = load_translations()
    ranked = main + ai + web3
    if TODAY.weekday() == 0:
        ranked = ranked + [r for _, r, _ in weekly_rows(pool, snap)]
    ensure_translations(ranked, translations)
    for name, rows in (("main", main), ("ai", ai), ("web3", web3)):
        print(name, [(r["full_name"], r["growth"], r["stars"]) for r in rows[:3]])

    date = TODAY.isoformat()
    # 先写当期归档与站点，再写 README（归档索引需要包含今天）
    write(ROOT / "archive" / f"{TODAY:%Y}" / f"{TODAY:%m}" / f"{date}.md",
          render_archive(main, ai, web3, modes, snap, prev))
    if TODAY.weekday() == 0:
        write(ROOT / "archive" / "weekly" / f"{date}.md", render_weekly(pool, snap))
    write(ROOT / "archive" / "README.md", render_archive_readme())
    index, daily = render_site(main, ai, web3, modes, snap, prev, f"d/{date}.html")
    write(ROOT / "docs" / "index.html", index)
    write(ROOT / "docs" / "d" / f"{date}.html", daily)
    write(ROOT / "docs" / "style.css", CSS)
    write(ROOT / "docs" / "archive.html", render_archive_index())
    write(ROOT / "docs" / "sitemap.xml", render_sitemap())
    write(ROOT / "docs" / "robots.txt", render_robots())
    write(ROOT / "docs" / "feed.xml", render_feed())
    write(ROOT / "docs" / "favicon.svg", FAVICON_SVG)
    write(ROOT / "docs" / "404.html", render_404())
    render_og_image(ROOT / "docs" / "og-image.png")
    write(ROOT / "assets" / "banner.svg", render_banner(main[0] if main else None))
    write(ROOT / "assets" / "share-card.svg", render_share_card(main))
    write(ROOT / "assets" / "badge.svg", BADGE_SVG)
    write(ROOT / "README.md", render_readme(main, ai, web3, modes, snap, prev, "zh"))
    write(ROOT / "README.en.md", render_readme(main, ai, web3, modes, snap, prev, "en"))

    # 更新快照（同日重复运行覆盖当日，不重复累积）
    snap["stars"][date] = {r["full_name"]: r["stars"] for r in all_repos}
    snap["ranks"][date] = {"main": [r["full_name"] for r in main],
                           "ai": [r["full_name"] for r in ai],
                           "web3": [r["full_name"] for r in web3]}
    cutoff = (TODAY - datetime.timedelta(days=45)).isoformat()
    snap["stars"] = {d: v for d, v in snap["stars"].items() if d >= cutoff}
    snap["ranks"] = {d: v for d, v in snap["ranks"].items() if d >= cutoff}
    write(ROOT / "data" / "translations.json",
          json.dumps(translations, ensure_ascii=False, indent=1, sort_keys=True))
    write(ROOT / "data" / "snapshots.json",
          json.dumps(snap, ensure_ascii=False, indent=1, sort_keys=True))
    print("done", date)
    return 0


if __name__ == "__main__":
    sys.exit(main())
