"""
数据清洗模块 — 整合去括号、去重、清假歌
===========================================
用法: python cleaner.py [--check] [--brackets] [--dedup] [--junk] [--all]
  --check    仅审查，不修改
  --all      执行全部清洗
"""

import sys, os, re, json, time, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import database as db

BASE = os.path.dirname(os.path.abspath(__file__))
COLORS = {'陈奕迅':'#1ed760','林俊杰':'#4a9eff','周杰伦':'#f5c518','薛之谦':'#e94560','李荣浩':'#9b59b6'}
ARTISTS = ['陈奕迅','林俊杰','周杰伦','薛之谦','李荣浩']

# ====== 工具函数 ======

def parens_pattern():
    return re.compile(r'[（(【][^）)】]*[）)】]')

def clean_brackets(title):
    """去括号: '不遗憾 (快手现场)' → '不遗憾'"""
    return re.sub(parens_pattern(), '', title).strip()

def fix_prefix(title):
    """去前缀: '歌曲：爸爸妈妈' → '爸爸妈妈'"""
    for p in ['歌曲：', '歌曲:']:
        if title.startswith(p):
            return title[len(p):]
    return title

# ====== 审查函数 ======

def check_brackets(conn):
    """查找带括号的歌名"""
    c = conn.cursor()
    pat = parens_pattern()
    c.execute("SELECT title,artist FROM songs WHERE status='downloaded'")
    found = [(r['artist'], r['title']) for r in c.fetchall() if pat.search(r['title'])]
    return found

def check_duplicates(conn):
    """查找同名重复"""
    c = conn.cursor()
    c.execute("""SELECT artist,title,COUNT(*) n FROM songs WHERE status='downloaded'
        GROUP BY artist,title HAVING n>1 ORDER BY n DESC""")
    return [dict(r) for r in c.fetchall()]

def check_junk(conn):
    """查找假歌"""
    c = conn.cursor()
    keywords = [
        '专访','访谈','采访','直播回看','MV拍摄','花絮','拍摄花絮','Making',
        '宣传ID','盛典ID','Dr.CiLabo','新闻频','助阵','串烧','热门精选','TOP500',
        '片头','开机屏','主持首秀','互问','伴奏','挂机','环绕',
        '表白密码','VCR','微电影','拉黑','组曲','＋','记者会','Dance',
    ]
    c.execute("SELECT title,artist FROM songs WHERE status='downloaded'")
    found = []
    for r in c.fetchall():
        t = r['title']
        for kw in keywords:
            if kw.lower() in t.lower():
                # 排除真歌误杀
                if r['artist'] == '陈奕迅' and t == '新闻女郎': continue
                if r['artist'] == '陈奕迅' and t == '现场直播': continue
                found.append((r['artist'], t, kw))
                break
    return found

def check_extensions(conn):
    """查找歌名含文件后缀"""
    c = conn.cursor()
    c.execute("SELECT title,artist FROM songs WHERE status='downloaded' AND (title LIKE '%.m4a' OR title LIKE '%.flac' OR title LIKE '%.mp3')")
    return [(r['artist'], r['title']) for r in c.fetchall()]

# ====== 清洗函数 ======

def clean_all_brackets(conn):
    """去括号 → 去重"""
    c = conn.cursor()
    c.execute("SELECT songmid,title,artist FROM songs WHERE status='downloaded'")
    songs = [(r['songmid'], r['title'], r['artist']) for r in c.fetchall()]
    renamed, deleted = 0, 0

    # 先修前缀
    for songmid, title, artist in songs:
        new = fix_prefix(title)
        if new != title:
            c.execute("SELECT songmid FROM songs WHERE title=? AND artist=? AND songmid!=? AND status='downloaded'",
                     (new, artist, songmid))
            if c.fetchone():
                c.execute("DELETE FROM songs WHERE songmid=?", (songmid,))
                deleted += 1
            else:
                c.execute("UPDATE songs SET title=? WHERE songmid=?", (new, songmid))
                renamed += 1

    # 再去括号
    c.execute("SELECT songmid,title,artist FROM songs WHERE status='downloaded'")
    songs = [(r['songmid'], r['title'], r['artist']) for r in c.fetchall()]
    for songmid, title, artist in songs:
        clean = clean_brackets(title)
        if clean != title:
            c.execute("SELECT songmid FROM songs WHERE title=? AND artist=? AND songmid!=? AND status='downloaded'",
                     (clean, artist, songmid))
            if c.fetchone():
                c.execute("DELETE FROM songs WHERE songmid=?", (songmid,))
                deleted += 1
            else:
                c.execute("UPDATE songs SET title=? WHERE songmid=?", (clean, songmid))
                renamed += 1

    conn.commit()
    return renamed, deleted

def dedup_by_title(conn):
    """同名去重：保留数据最全的"""
    c = conn.cursor()
    c.execute("""SELECT artist,title,COUNT(*) n FROM songs WHERE status='downloaded'
        GROUP BY artist,title HAVING n>1 ORDER BY n DESC""")
    dups = c.fetchall()
    deleted = 0
    for (artist, title, _) in dups:
        c.execute("""SELECT songmid,release_date,album,cover_path FROM songs
            WHERE artist=? AND title=? AND status='downloaded'
            ORDER BY CASE WHEN release_date!='' THEN 0 ELSE 1 END,
                     CASE WHEN album!='' AND album IS NOT NULL THEN 0 ELSE 1 END,
                     CASE WHEN cover_path!='' AND cover_path IS NOT NULL THEN 0 ELSE 1 END""",
                 (artist, title))
        rows = [dict(r) for r in c.fetchall()]
        for r in rows[1:]:
            c.execute("DELETE FROM songs WHERE songmid=?", (r['songmid'],))
            deleted += 1
    conn.commit()
    return deleted

def delete_junk(conn, dry_run=False):
    """删除假歌"""
    c = conn.cursor()
    # 已知假歌清单（来自多轮审查）
    junk_titles = [
        # 广告/商业
        '李荣浩 盛典ID','李荣浩新歌《海陆风》宣传ID',
        '李荣浩Dr.CiLabo 浸润保湿方案','李荣浩Dr.CiLabo曜白焕亮方案',
        '李荣浩Dr.CiLabo深度逆龄紧致方案','李荣浩Dr.CiLabo痘坑痘印解决方案',
        '李荣浩Dr.CiLabo肌肤屏障受损解决方案','李荣浩七夕表白密码377',
        # 专访/访谈
        '0202李荣浩专访直播回看','寻光集采访','李荣浩采访',
        '张靓颖×李荣浩 主持首秀互问犀利问题',
        '李荣浩：再找我写歌就"拉黑"',
        # MV/花絮/VCR
        '不搭 MV拍摄花絮','宛若新生微电影',
        '李荣浩最新专辑北京记者会群星祝贺VCR',
        # 新闻/报道
        '太坦白 - 台北演唱会 Etv新闻频 15/07/12',
        '惊喜庆生 - 台北演唱会 Etv新闻频 15/07/12',
        '李荣浩北京演唱会座无虚席 众多圈内好友现场助阵',
        # 伴奏/广告
        '扶花专属挂机 - 伴奏','任我去跑：和李荣浩跑进奇幻魔音',
        # 串烧
        '《酷狗TOP500热门精选》第六十四期','有理想全专辑串烧-',
        '歌曲串烧','经典动画主题曲串烧',
        '说好的幸福呢＋淘汰＋青花瓷','爸，我回来了＋心事谁人知',
        # 片头/组曲
        '开场舞','水晶鞋之恋 朱桢洪燕婚礼开场片头',
        '他...是JJ林俊杰...Dance 组曲',
        # 抖音标题
        '年度播放量最快破千万歌曲 只有四秒 不信你听#李荣浩 #贝贝 #热门音乐',
        # 薛之谦假歌
        '薛之谦创作的原声1','心动全城 现场版',
        '红楼梦 & 北京一夜 现场版','苏黎世的从前 现场版',
        '演员-dj小小子恒remix','铃声',
        # Live/现场
        '刚...好 3D环绕',
        '不搭 - KKBOX & 乐人 Live Session',
        '笑忘书 娱乐百分百 现场版',
        '突然好想你 live in the sky',
    ]

    deleted = 0
    for t in junk_titles:
        c.execute("SELECT songmid,artist FROM songs WHERE title=? AND status='downloaded'", (t,))
        for r in c.fetchall():
            if dry_run:
                print(f"  [预览] [{r['artist']}] {t}")
            else:
                c.execute("DELETE FROM songs WHERE songmid=?", (r['songmid'],))
                deleted += 1
                print(f"  DEL [{r['artist']}] {t}")

    if not dry_run:
        conn.commit()
    return deleted

def clean_extensions(conn):
    """删 .mp3/.flac/.m4a 后缀歌名"""
    c = conn.cursor()
    c.execute("SELECT songmid,title,artist FROM songs WHERE status='downloaded' AND (title LIKE '%.m4a' OR title LIKE '%.flac' OR title LIKE '%.mp3')")
    deleted = 0
    for r in c.fetchall():
        clean = re.sub(r'\.(m4a|flac|mp3|wav|wma|ogg)$', '', r['title'])
        c.execute("SELECT songmid FROM songs WHERE title=? AND artist=? AND songmid!=?", (clean, r['artist'], r['songmid']))
        if c.fetchone():
            c.execute("DELETE FROM songs WHERE songmid=?", (r['songmid'],))
            deleted += 1
            print(f"  DEL [{r['artist']}] {r['title']} (已有 {clean})")
    conn.commit()
    return deleted

# ====== 入口 ======

def stats(conn):
    c = conn.cursor()
    c.execute("""SELECT artist,COUNT(*) n,SUM(CASE WHEN release_date!='' THEN 1 ELSE 0 END) dt,
        SUM(CASE WHEN cover_path!='' THEN 1 ELSE 0 END) cv,SUM(CASE WHEN duration>0 THEN 1 ELSE 0 END) dur
        FROM songs WHERE status='downloaded' GROUP BY artist ORDER BY n DESC""")
    print(f"\n{'='*40}")
    for r in c.fetchall():
        d = dict(r)
        m = max(d['n']-d['dt'], d['n']-d['cv'], d['n']-d['dur'])
        ok = '✅' if d['n']==d['dt']==d['cv']==d['dur'] else '❌'+str(m)
        print(f"  {d['artist']:8s} {d['n']:4d}首  dt{d['dt']} cv{d['cv']} dur{d['dur']} {ok}")
    print(f"{'='*40}")

def main():
    db.init_db()
    conn = db.get_conn()
    args = set(sys.argv[1:])

    check_only = '--check' in args
    do_all = '--all' in args

    if check_only or do_all:
        print("=== 审查: 括号残留 ===")
        brackets = check_brackets(conn)
        if brackets:
            for a,t in brackets: print(f"  [{a}] {t}")
        else: print("  无 ✅")
        print(f"  共 {len(brackets)} 首\n")

        print("=== 审查: 同名重复 ===")
        dups = check_duplicates(conn)
        if dups:
            for d in dups: print(f"  [{d['artist']}] {d['title']} x{d['n']}")
        else: print("  无 ✅")
        print(f"  共 {len(dups)} 组\n")

        print("=== 审查: 假歌 ===")
        junk = check_junk(conn)
        for a,t,kw in junk: print(f"  [{a}] {t} ({kw})")
        print(f"  共 {len(junk)} 首\n")

        print("=== 审查: 后缀名 ===")
        exts = check_extensions(conn)
        for a,t in exts: print(f"  [{a}] {t}")
        print(f"  共 {len(exts)} 首\n")

    if do_all and not check_only:
        print("=== 执行: 去前缀 + 去括号 ===")
        rn, dl = clean_all_brackets(conn)
        print(f"  改名 {rn} / 删除 {dl}")

        print("\n=== 执行: 去重 ===")
        dl = dedup_by_title(conn)
        print(f"  删除 {dl} 首")

        print("\n=== 执行: 删假歌 ===")
        dl = delete_junk(conn)
        print(f"  删除 {dl} 首")

        print("\n=== 执行: 清后缀 ===")
        dl = clean_extensions(conn)
        print(f"  删除 {dl} 首")

    if '--brackets' in args:
        print("=== 去括号 ===")
        rn, dl = clean_all_brackets(conn)
        print(f"  改名 {rn} / 删除 {dl}")

    if '--dedup' in args:
        print("=== 去重 ===")
        dl = dedup_by_title(conn)
        print(f"  删除 {dl} 首")

    if '--junk' in args:
        print("=== 删假歌 ===")
        dl = delete_junk(conn, dry_run=check_only)
        print(f"  删除 {dl} 首")

    stats(conn)
    conn.close()

if __name__ == '__main__':
    main()
