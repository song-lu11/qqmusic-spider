# QQ音乐爬虫 — 技术路线迭代全记录

## 一、项目启动：方案选型

### 迭代 1.1 — 调研现有项目
**时间**: 2026-05-31 | **触发**: "帮我找一个github项目，能够爬取QQ音乐的MP3"

搜索了6个开源项目作为参考：
- `QQFlacMusicDownloader` — 秋城落叶，Flask+Vue3，偏向GUI下载器
- `copws/qq-music-api` — JS纯前端API封装
- `qaqbuyan/qq-music-api` — PHP+Python组合
- `MusicHelper` — Python双平台工具
- `jackspeng/QQMusicSpiders` — Python爬虫参考
- `music-dl` (0xHJK) — 多平台聚合CLI

**决策**: 用户明确"不要下载器，要爬虫代码"。**不采用任何现成项目**，完全从零构建。

---

### 迭代 1.2 — 项目结构搭建
**时间**: 2026-05-31

```
D:\qqmusic-spider\
├── qqmusic_api.py    # QQ音乐API（搜索+SSR+封面）
├── database.py       # SQLite操作
├── downloader.py     # MP3下载引擎
├── crawl_singer.py   # 歌手爬虫主流程
├── app.py            # Flask网站
├── cookies.txt       # 会员Cookie
└── templates/
    ├── index.html    # 时间线页面
    └── stats.html    # 数据仪表盘
```

---

## 二、Cookie管理：四次迭代

### 迭代 2.1 — 域名Cookie
**方案**: `load_cookies()` 加载cookie文件，分别分配 `.qq.com` 和 `.y.qq.com`

```python
# ❌ 废弃
jar = requests.cookies.RequestsCookieJar()
jar.set("uin", "xxx", domain=".qq.com")
```

**问题**: QQ音乐使用多域名（`.qq.com`, `.y.qq.com`, `i.y.qq.com`, `u.y.qq.com`），按域名分配产生重复、缺失。

---

### 迭代 2.2 — Session 持久化
**方案**: `requests.Session()` 保持cookie

```python
# ❌ 仍不稳定
session = requests.Session()
session.cookies.update(...)
```

**问题**: Session 在多线程下载时共享混乱。

---

### 迭代 2.3 — Cookie字符串直传
**方案**: 直接把cookie.txt内容作为原始字符串放进 `Cookie` header

```python
# ✅ 最终采用
with open("cookies.txt") as f:
    _raw_cookie = f.read().strip()

def _headers(extra=None):
    return {"Cookie": _raw_cookie, "User-Agent": UA, **(extra or {})}
```

**原因**: 
- 不需要解析、不需要域名匹配
- QQ音乐的cookie本身就是跨域通用的
- 用户更新cookie只需修改 `cookies.txt` 一个文件

---

### 迭代 2.4 — Cookie过期处理
**问题**: 出现 `code: 104009`（登录态失效）

**处理**:
1. 检测响应中的错误码
2. 提示用户重新登录 `y.qq.com`
3. F12 → Application → Cookies → 复制全部 → 粘贴到 `cookies.txt`

**用户操作** (2026-06-11): 重新登录后更新cookie，长度从1147 chars → 1063 chars

---

## 三、搜索通道：从主力到备用

### 迭代 3.1 — 搜索API作为主力
**方案**: `u.y.qq.com/cgi-bin/musicu.fcg` → `DoSearchForQQMusicDesktop`

```python
body = {
    "comm": {"ct": "19", "cv": "1859", "uin": "0"},
    "req": {"method": "DoSearchForQQMusicDesktop",
            "module": "music.search.SearchCgiService",
            "param": {"grp": 1, "num_per_page": 50, "page_num": 1,
                      "query": keyword, "search_type": 0}}
}
```

**问题**:
- 频繁限流 → `WinError 10060` (Max retries / ConnectTimeout)
- Cookie过期 → `104009`
- 需要翻页获取全量（每页最多50条，需迭代1-30页）
- 间隔0.5s/页，单歌手搜索耗时约15秒

---

### 迭代 3.2 — 搜索API降级为备用
**决策**: 搜索API仅用于获取 songmid 列表 + 补专辑名，**不再用于获取元数据**

使用场景：
- `crawl_singer.py`: 初次爬取时获取歌曲列表
- `fix_all.py`: 逐首搜索获取专辑名（无其他数据源时）
- 薛之谦: 用搜索补回真实songmid替代 `recover_` 临时ID

---

### 迭代 3.3 — 搜索API限流应对
**问题** (2026-06-10): `u.y.qq.com` 完全封禁，`ConnectTimeoutError`

**应对**:
- 等待6天（2026-06-11解封）
- 搜索间隔从0.5s调整到0.35-0.4s
- 超时从默认改为8s（缩短等待）
- 出错时 `continue` 跳过，不中断整体流程

---

## 四、SSR通道：核心突破

### 迭代 4.1 — SSR方案诞生
**触发**: 搜索API频繁限流，需要替代方案

**发现**: QQ音乐的 `playsong.html` 页面在服务器端渲染时把歌曲数据嵌入HTML源码

**接口**: `https://i.y.qq.com/v8/playsong.html?songmid={songmid}`

```javascript
// HTML源码中:
window.__ssrFirstPageData__ = {
  "song": {
    "id": 102065756,
    "time_public": "2003-07-31",    // ← 发行日期
    "playUrl": "https://...",        // ← 播放地址
    "album": {
      "mid": "001y2kpJ0m7U7O",      // ← 封面key
      "name": "叶惠美"               // ← 专辑名
    }
  }
};
```

**优势**: 一次HTTP请求拿到全部数据，不限流，不需要特殊权限

---

### 迭代 4.2 — SSR JSON解析（第一次试错）
**问题**: Python字符串中的 `\"` 和 `\/` 与JSON转义冲突

```python
# ❌ 直接replace失效
raw = html[...]  # 含 \\" 和 \\/
```

---

### 迭代 4.3 — SSR JSON解析（修正）
**方案**: 用 `chr(92)` 代替反斜杠，避免Python字符串转义

```python
b = chr(92)  # 反斜杠 \
raw = txt[si:ei+1].replace(b+chr(34), chr(34)).replace(b+chr(47), chr(47))
```

**固定为模式**: 所有SSR相关代码统一使用这个处理方法

---

### 迭代 4.4 — SSR字段名纠正
**问题**: 误用 `publishDate` 作为发行日期字段

**修正**: 实际字段名为 `time_public`

```python
# ✅ 正确
release_date = song.get("time_public", "")
```

---

### 迭代 4.5 — SSR可用率统计
**发现**: 仅 ~57% 的歌曲有SSR数据（约43%无数据）

**原因**: QQ音乐并非为所有歌曲做SSR渲染。翻唱、综艺现场、小众歌曲通常无SSR数据。

**应对**: SSR作为主力，无数据时启用同专辑兜底。

---

## 五、同专辑兜底：关键补漏

### 迭代 5.1 — 同专辑映射方案
**触发**: 周杰伦很多歌显示"未知"，但同专辑的其他歌有日期

**方案**: 
```sql
-- 建立 album → date 映射
SELECT DISTINCT album, release_date FROM songs WHERE release_date!='';

-- 批量填充
UPDATE songs SET release_date=? WHERE album=? AND release_date='';
UPDATE songs SET cover_path=? WHERE album=? AND cover_path='';
```

**效果**: 单次运行 +26日期 +26封面

---

### 迭代 5.2 — 同专辑映射顺序优化
**触发**: 同专辑兜底需要先有album名作key

**调整**: 修复流程顺序
1. 先搜索/SSR收割album名
2. 再跑同专辑兜底
3. 最后SSR补漏

---

## 六、封面下载

### 迭代 6.1 — QQ音乐CDN直取
**方案**: `https://y.gtimg.cn/music/photo_new/T002R{size}M000{albummid}.jpg`

**尺寸策略**: 先试 500x500，失败再试 300x300

```python
for size in ["500x500", "300x300"]:
    url = f"https://y.gtimg.cn/music/photo_new/T002R{size}M000{albummid}.jpg"
    r = requests.get(url, stream=True, timeout=10)
    if r.status_code == 200 and len(r.content) > 2000:
        # 下载成功
```

**校验**: `len(r.content) > 2000` — 避免下载到默认占位图（通常只有几百字节）

**文件命名**: 去除特殊字符 `[\\/:*?"<>|]` → `-`

---

## 七、MP3下载

### 迭代 7.1 — 音质获取
**方案**: 从SSR的 `playUrl` 字段提取播放链接

```python
play_url = song.get("playUrl", "").replace(chr(92)+"u002F", "/")
```

**音质**: 320kbps 优先，降级到128kbps

---

### 迭代 7.2 — 批量下载
**方案**: `downloader.py` — 多线程并发，`max_workers=3`

**策略**: 去重检查 → 只下载 `songmid` 不在数据库中的新歌

---

## 八、数据清洗技术演进

### 迭代 8.1 — 去括号（第一版：正则）
**方案**: `re.sub(r'[（(][^）)]*[）)]', '', title)`

**效果**: `不遗憾 (快手616真心夜)` → `不遗憾`

---

### 迭代 8.2 — 去括号（第二版：全角半角统一）
**问题**: 中文括号 `（）` 和英文括号 `()` 混用

**修正**: 正则同时匹配两者 `[（(][^）)]*[）)]`

---

### 迭代 8.3 — 去重策略（第一版：纯同名）
**方案**: `GROUP BY title HAVING COUNT(*) > 1` → 保留数据最全的

**排序规则**:
```sql
ORDER BY CASE WHEN release_date!='' THEN 0 ELSE 1 END,
         CASE WHEN album!='' THEN 0 ELSE 1 END,
         CASE WHEN cover_path!='' THEN 0 ELSE 1 END
```

---

### 迭代 8.4 — 去重策略（第二版：单连接修复）
**Bug**: `c = db.get_conn().cursor()` 和 `conn = db.get_conn()` 是两个不同连接！

```python
# ❌ Bug: c 在连接A, conn.commit() 提交连接B → DELETE 全部丢失
c = db.get_conn().cursor()
conn = db.get_conn()
c.execute("DELETE FROM songs WHERE ...")
conn.commit()  # 没用！
```

**修正**: 统一使用单一连接
```python
# ✅ 
conn = db.get_conn()
c = conn.cursor()
c.execute("DELETE FROM songs WHERE ...")
conn.commit()  # 正确
```

---

### 迭代 8.5 — 假歌检测（第一版：关键词）
**方案**: 预定义关键词黑名单

**初始关键词**: 专访, 访谈, 采访, 直播回看, MV拍摄, 花絮, Dr.CiLabo, 宣传ID, 盛典ID, 新闻, 助阵, 串烧, DJ, remix, 伴奏, 铃声, 片头

---

### 迭代 8.6 — 假歌检测（第二版：避免误杀）
**问题**: `"新闻"` 匹配 `"新闻女郎"`（陈奕迅真歌）

**修正**: 改用更具体的关键词 `"新闻频"` 替代 `"新闻"`

**保留判断**:
- 英文长标题不自动删除（`Still Moving Under Gunfire`, `Just Between The Two Of Us` 等确认真歌）
- 用户确认边界案例

---

### 迭代 8.7 — 文件后缀清理
**方案**: 检测歌名中的 `.m4a` `.flac` `.mp3` 等后缀 → 去后缀查重 → 有重复则删

**结果**: 3首全部为已存在歌曲的重复

---

### 迭代 8.8 — 歌手合并去重
**操作**: `Jay Chou`(2首) → `UPDATE artist='周杰伦'`，合并后同名去重

---

## 九、翻唱检测技术演进

### 迭代 9.1 — 手写字典匹配（第一版）
**方案**: 预定义 `{歌名: 原唱}` 字典

```python
ORIGINAL = {"反方向的钟": "周杰伦", "流年": "王菲", ...}
```

**问题**:
- 字典需要手工维护，不完整
- 子串匹配 `"爱情" in "爱情废柴"` → 大量误杀

---

### 迭代 9.2 — 精确歌名匹配（第二版）
**方案**: 去括号后精确相等判断

```python
clean = title.split('(')[0].strip()
if clean in ORIGINAL and ORIGINAL[clean] != artist:
    标记为翻唱
```

**改进**: 不再误杀 `"爱情废柴"` 等

**仍然的问题**: 手写字典不可靠，谁才是原唱无法验证

---

### 迭代 9.3 — 专辑归属+时序（第三版）
**方案**: 数据驱动，不依赖手写字典

**规则A — 专辑归属**: 
同一专辑下哪个歌手的歌最多，专辑就属于谁

**规则B — 发行时序**:
同一首歌更早发行日期的版本为原版

```python
# 排除综艺类专辑（不可靠来源）
def is_variety(album): ...
# 只计算正式录音室专辑的归属
if not is_variety(album):
    album_owner[album] = max(artist_by_count)
```

---

### 迭代 9.4 — 综艺专辑排除（第四版）
**问题**: `"嗨，唱起来 第7期"` 被算成某个歌手"名下"

**修正**: 30+个综艺关键词排除列表
```
好声音, 歌谣季, 嗨唱起来, 蒙面, 金曲捞, 跨年, 演唱会, 巡演,
Live, 现场版, Demo, 音乐缘计划, 中国梦之声...
```

---

### 迭代 9.5 — 网络搜索双重校验（第五版）
**问题**: 原唱不在数据库中的情况无法检测（张震岳、陶喆）

**方案**: 对检测结果有疑问的，用 WebSearch 查证

**验证结果**:
| 歌名 | 算法判定 | 网络验证 |
|------|---------|---------|
| 爱我别走 | 周杰伦 | 张震岳1998 |
| 流沙 | 李荣浩 | 陶喆1997 |
| 美人鱼 | 林俊杰←周杰伦 | 同名不同歌，各自原创 |

---

### 迭代 9.6 — "不确定"分类
**方案**: 双方都在综艺节目中演唱 → 标注"不确定"，不强行判定

---

## 十、数据库Schema演进

### 初始Schema
```sql
songs(id, songmid UNIQUE, title, artist, album, duration,
      quality, file_size, file_path, cover_url, lyric,
      download_time, status)
```

### 新增字段
```sql
ALTER TABLE songs ADD COLUMN release_date TEXT DEFAULT '';  -- 发行日期
ALTER TABLE songs ADD COLUMN play_count INTEGER DEFAULT 0;   -- 播放量
ALTER TABLE songs ADD COLUMN fav_count INTEGER DEFAULT 0;    -- 收藏量
ALTER TABLE songs ADD COLUMN cover_path TEXT DEFAULT '';      -- 本地封面路径
```

### 新增表
```sql
CREATE TABLE comments (id, songmid, nickname, content, like_count, comment_time);
```

---

## 十一、Python输出缓冲：4次尝试

### 迭代 11.1 — 默认print
**问题**: 后台运行时 `print()` 不即时显示

### 迭代 11.2 — `python -u` flag
**效果有限**: 重定向到文件时仍被缓冲

### 迭代 11.3 — `print(msg, flush=True)`
**方案**: 所有进度输出加 `flush=True`

### 迭代 11.4 — `sys.stdout.flush()`
**最终方案**: 关键进度点手动flush

---

## 十二、输出实时性：Monitor模式

### 迭代 12.1 — cat轮询
**问题**: `sleep N; cat file` 被工具阻止（"不要用sleep轮询"）

### 迭代 12.2 — Monitor工具
**方案**: `Monitor` 工具持久化追踪输出文件
```
while true; do cat output_file; sleep 15; done
```
**效果**: 自动推送进度更新到聊天

---

## 十三、数据库锁竞争

### 问题
多个脚本同时访问 `music.db` 导致 `database is locked`

### 解决方案
1. 每次只允许一个脚本运行
2. 脚本间通过 `TaskStop` 协调
3. 先停旧脚本再跑新脚本

---

## 十四、搜索API超时处理

### 迭代 14.1 — 默认超时
```python
requests.post(..., timeout=10)
```
**问题**: 限流时等待10秒太慢

### 迭代 14.2 — 缩短超时
```python
requests.post(..., timeout=8)
```
**效果**: 加速失败重试

### 迭代 14.3 — try/except 降级
```python
try:
    mid, an = search_one(...)
except:
    pass  # 跳过，不中断整体流程
```

---

## 十五、Cookie有效性快速验证

### 方案
用搜索API返回结果数判断cookie是否有效：
```python
r = search("李荣浩 反方向的钟")  # 测试搜索
# HTTP 200 + 有结果 → cookie有效
# HTTP 200 + 空结果 → 可能限流
# HTTP 403 / 104009 → cookie过期
```

---

## 总结：技术栈最终形态

| 组件 | 技术 | 作用 |
|------|------|------|
| 数据获取 | SSR (playsong.html) | 主力：日期+专辑+封面 |
| 数据获取 | 搜索API (musicu.fcg) | 备用：songmid列表+专辑名 |
| 封面 | CDN直取 (y.gtimg.cn) | albummid→封面jpg |
| 补漏 | 同专辑SQL兜底 | 批量填充日期/封面 |
| 存储 | SQLite (music.db) | 1,382首歌曲+评论 |
| 展示 | Flask + Jinja2 | 时间线+数据仪表盘 |
| 认证 | Raw Cookie header | cookies.txt 明文存储 |
| 去重 | 同名+数据质量排序 | GROUP BY + ORDER BY score |
| 翻唱检测 | 专辑归属+时序+搜索验证 | 三重校验 |

---

*最后更新: 2026-06-14*
*项目路径: D:\qqmusic-spider*

---

## 十六、MP3 时长提取 (2026-06-14)

### 迭代 16.1 — mutagen MP3 第一轮
**方案**: `from mutagen.mp3 import MP3` → 读文件 → `audio.info.length`
**结果**: 1,142/1,289 成功，147 首失败

### 迭代 16.2 — MP4 fallback 第二轮
**发现**: 147 首文件为 M4A/AAC 格式但扩展名 .mp3
**修正**: `try: audio = MP3(fp) except: audio = MP4(fp)`
**结果**: 1,289/1,289，**100%覆盖**

---

## 十七、数据仪表盘重设计 (2026-06-14)

### 迭代 17.1 — 技能驱动设计流程
- 使用 `superpowers:brainstorming` 技能完成完整设计
- 视觉预览服务器 mockup 对比
- Spec → Plan → Implement 完整链路

### 迭代 17.2 — 三版 UI 迭代
- v1: 布局设计 → 用户反馈太大
- v2: 紧凑布局 → 用户反馈太空
- v3: 精致填满 → KPI 四色顶边、悬停高亮表格、堆叠色条、环形图

### 迭代 17.3 — 搜索/翻页 Bug 修复
**Bug 1**: `let` 变量不是 `window` 属性，内联 onclick 无法访问 → 全部改为 `var`
**Bug 2**: `innerHTML` 替换搜索框 → 每次打字焦点丢失 → 搜索框改为独立 DOM + addEventListener

### 迭代 17.4 — 深度审查 + 用户驱动清假歌
- 用户手动审查发现遗漏假歌
- 补齐关键词：`微电影`、`VCR`、`表白密码`、`组曲`、`拉黑`
- 用 songmid 精确删除（避免引号转义问题）
- 清理 15 首，1,289 → 1,274

---

*最后更新: 2026-06-14*
