# QQ音乐爬虫 & 数据可视化平台

从 QQ 音乐爬取 5 位华语歌手全部歌曲（MP3 + 元数据 + 评论 + 封面），存入 SQLite，通过本地 Flask 网站提供时间线浏览与交互式数据仪表盘。

---

## 数据概览

| 歌手 | 歌曲 | 日期 | 封面 | MP3 | 时长 |
|------|------|------|------|------|------|
| 陈奕迅 | 492 | ✅ | ✅ | ✅ | ✅ |
| 林俊杰 | 239 | ✅ | ✅ | ✅ | ✅ |
| 周杰伦 | 230 | ✅ | ✅ | ✅ | ✅ |
| 薛之谦 | 173 | ✅ | ✅ | ✅ | ✅ |
| 李荣浩 | 138 | ✅ | ✅ | ✅ | ✅ |
| **合计** | **1,272** | **100%** | **100%** | **100%** | **100%** |

---

## 项目架构

```
┌─────────────────────────────────────────────────────┐
│                     用户层                           │
│  http://127.0.0.1:5000/  (时间线)                    │
│  http://127.0.0.1:5000/stats (数据仪表盘)            │
└──────────────────┬──────────────────────────────────┘
                   │ Flask (app.py)
┌──────────────────┼──────────────────────────────────┐
│            数据库层 (database.py)                     │
│  ┌─────────┐  ┌──────────┐  ┌─────────────────┐    │
│  │ songs   │  │ comments │  │ playlists/log   │    │
│  │ 1272首  │  │ 24916条  │  │                 │    │
│  └─────────┘  └──────────┘  └─────────────────┘    │
└──────────────────┬──────────────────────────────────┘
                   │
┌──────────────────┼──────────────────────────────────┐
│            数据获取层                                 │
│  ┌──────────────┐  ┌────────────┐  ┌─────────────┐ │
│  │ qqmusic_api  │  │ downloader │  │ crawl_*.py  │ │
│  │ SSR + 搜索   │  │ MP3 下载   │  │ 爬虫流程     │ │
│  └──────────────┘  └────────────┘  └─────────────┘ │
│                                                      │
│  ┌──────────────┐  ┌────────────┐  ┌─────────────┐ │
│  │ fixer.py     │  │ cleaner.py │  │ auditor.py  │ │
│  │ 数据修复      │  │ 数据清洗   │  │ 审查诊断    │ │
│  └──────────────┘  └────────────┘  └─────────────┘ │
└─────────────────────────────────────────────────────┘
```

---

## 核心模块

### 数据获取

| 文件 | 职责 | 关键技术 |
|------|------|---------|
| `qqmusic_api.py` | QQ音乐 API 封装 | SSR 提取（`playsong.html` → `__ssrFirstPageData__`）、搜索 API（`musicu.fcg`）、封面 CDN（`y.gtimg.cn`） |
| `downloader.py` | MP3 批量下载 | 多线程并发、断点续传、tqdm 进度条 |
| `crawl_singer.py` | 歌手爬虫主流程 | 搜索 → 去重 → 下载 → SSR 补元数据 → 封面 |
| `crawl_meta.py` | 元数据爬虫 | 单独补日期/封面 |
| `crawl_comments.py` | 评论爬虫 | 批量爬取 + SQLite 去重入库 |

### 数据管理

| 文件 | 职责 | 用法 |
|------|------|------|
| `fixer.py` | 数据修复 | `python fixer.py --full` 完整修复；`--ssr` / `--album-fill` / `--duration` 单独步骤 |
| `cleaner.py` | 数据清洗 | `python cleaner.py --check` 审查；`--all` 执行全部清洗（去括号+去重+清假歌） |
| `auditor.py` | 状态诊断 | `python auditor.py` 快速状态；`--covers` 翻唱检测；`--health` 完整性诊断 |

### 数据存储

| 文件 | 职责 |
|------|------|
| `database.py` | SQLite 操作（建表/CRUD/迁移/统计） |
| `music.db` | SQLite 数据库（~6.8MB） |

### Web 展示

| 文件 | 职责 |
|------|------|
| `app.py` | Flask 路由（`/`、`/stats`、`/api/*`、`/audio/*`、`/cover/*`） |
| `templates/index.html` | 歌手时间线页面（按年份分组卡片） |
| `templates/stats.html` | 交互式数据仪表盘（KPI + 年代图 + 分布图 + 搜索表格） |

---

## 完整运行流程

### 1. 爬取新歌手
```bash
# 编辑 crawl_singer.py 底部，添加歌手名
python crawl_singer.py
# 流程: 搜索API获取songmid列表 → 去重 → 多线程下载MP3 → SSR补元数据 → CDN下载封面
```

### 2. 修复数据
```bash
python fixer.py --full
# 流程: 李荣浩搜索补专辑 → 薛之谦recover_修复 → 同专辑兜底 → SSR批量 → 跨歌手匹配
python fixer.py --duration   # 从MP3文件提取时长
```

### 3. 清洗数据
```bash
python cleaner.py --check     # 先审查
python cleaner.py --all       # 执行: 去括号 → 去重 → 清假歌 → 清后缀
```

### 4. 审查数据
```bash
python auditor.py             # 快速状态
python auditor.py --health    # 完整性诊断
python auditor.py --covers    # 翻唱检测
```

### 5. 启动网站
```bash
python app.py
# 浏览器打开 http://127.0.0.1:5000/
```

---

## 技术方案

### 数据获取双通道

| 通道 | 接口 | 获取内容 | 特点 |
|------|------|---------|------|
| **SSR（主力）** | `i.y.qq.com/v8/playsong.html?songmid={id}` | 发行日期、专辑名、albummid、播放链接 | 一次请求拿全部，不限流 |
| **搜索API（备用）** | `u.y.qq.com/cgi-bin/musicu.fcg` | songmid 列表、专辑名 | 需要 Cookie，容易限流 |

### 封面获取
`y.gtimg.cn/music/photo_new/T002R{size}M000{albummid}.jpg` — CDN 直取，500x500 优先，300x300 兜底

### 数据补漏策略
1. **同专辑兜底** — 同专辑其他歌曲有数据 → 批量填充
2. **跨歌手匹配** — 翻唱版本借用原唱版本的日期
3. **搜索补专辑名** — 搜索API逐首查询获取专辑名

### Cookie 管理
原始 Cookie header 字符串直传（`cookies.txt`），无需解析域名

---

## 数据库 Schema

```sql
songs (
    id, songmid UNIQUE, title, artist, album,
    duration, quality, file_size, file_path,
    cover_path, release_date, play_count, fav_count,
    lyric, download_time, status
)

comments (
    id, songmid, nickname, content,
    like_count, comment_time, created_at
)

playlists (id, playlist_id, name, song_count, fetch_time)
download_log (id, songmid, title, file_size, status, error_msg, created_at)
```

---

## 目录结构

```
D:\qqmusic-spider\
├── app.py               Flask 网站入口
├── database.py           SQLite 操作层
├── qqmusic_api.py        QQ音乐 API 封装
├── downloader.py         MP3 下载引擎
├── crawl_singer.py       多歌手爬虫
├── crawl_meta.py         元数据爬虫
├── crawl_comments.py     评论爬虫
├── fixer.py              数据修复工具
├── cleaner.py            数据清洗工具
├── auditor.py            数据审查工具
├── cookies.txt           登录 Cookie
├── requirements.txt      Python 依赖
├── music.db              SQLite 数据库
├── README.md             项目说明（本文件）
├── DATA_CLEANING_LOG.md  数据清洗全记录（11轮）
├── TECHNICAL_EVOLUTION.md 技术迭代全记录（17个维度）
├── templates/             HTML 模板
│   ├── index.html         时间线页面
│   └── stats.html         数据仪表盘
├── covers/               封面图片（498张）
├── downloads/            MP3 文件
├── scripts/              原始清洗脚本（历史参考）
│   ├── clean/    去括号/去重/清假歌
│   ├── fix/      封面/专辑/SSR修复
│   ├── audit/    审查/诊断
│   └── covers/   翻唱检测
└── docs/                 设计文档
    └── superpowers/
        ├── specs/         设计规格
        └── plans/         实施计划
```

---

## 环境要求

```
Python 3.9+
requests, tqdm, mutagen, flask
```

安装: `pip install -r requirements.txt`

---

*项目路径: D:\qqmusic-spider | 数据库: music.db (SQLite) | 最后更新: 2026-06-14*
