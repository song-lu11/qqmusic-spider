"""
数据修复模块 — SSR提取、搜索API、同专辑兜底、封面下载、时长提取
=================================================================
用法: python fixer.py [--ssr] [--search] [--album-fill] [--covers] [--duration] [--all]
"""

import sys, os, re, json, time, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import database as db
import qqmusic_api

BASE = os.path.dirname(os.path.abspath(__file__))
COV_DIR = os.path.join(BASE, "covers")
os.makedirs(COV_DIR, exist_ok=True)

qqmusic_api.load_cookies(cookie_file=os.path.join(BASE, "cookies.txt"))

# 从 qqmusic_api 导入: get_song_detail, download_cover (避免重复)
ssr_detail = qqmusic_api.get_song_detail
download_cover = qqmusic_api.download_cover

# ====== 搜索 API（fixer 专属，qqmusic_api 的 search_with_keyword 是列表搜索） ======

def search_one(artist, title):
    """搜索一首歌,返回 (songmid, album_name)"""
    body = json.dumps({
        "comm": {"ct": "19", "cv": "1859", "uin": "0"},
        "req": {"method": "DoSearchForQQMusicDesktop", "module": "music.search.SearchCgiService",
                "param": {"grp": 1, "num_per_page": 5, "page_num": 1,
                          "query": f"{artist} {title}", "search_type": 0}}
    })
    try:
        r = requests.post("https://u.y.qq.com/cgi-bin/musicu.fcg", data=body.encode(),
                         headers=qqmusic_api._headers({"Content-Type": "application/json"}), timeout=8)
        songs = r.json()["req"]["data"]["body"]["song"]["list"]
        for s in songs:
            singers = " ".join(sg.get("name", "") for sg in s.get("singer", []))
            if artist not in singers: continue
            alb = s.get("album", {})
            an = alb.get("name", "") if isinstance(alb, dict) else ""
            return s["mid"], an
    except: pass
    return None, None

# ====== 同专辑兜底 ======

def album_fill(conn):
    """用同专辑歌曲的日期/封面填充缺失"""
    c = conn.cursor()
    c.execute("SELECT DISTINCT album, release_date FROM songs WHERE release_date!='' AND album!=''")
    ad = {r["album"]: r["release_date"] for r in c.fetchall()}
    c.execute("SELECT DISTINCT album, cover_path FROM songs WHERE cover_path!='' AND album!=''")
    ac = {r["album"]: r["cover_path"] for r in c.fetchall()}

    fd = fc = 0
    for alb, dt in ad.items():
        c.execute("UPDATE songs SET release_date=? WHERE album=? AND release_date=''", (dt, alb))
        fd += c.rowcount
    for alb, cv in ac.items():
        c.execute("UPDATE songs SET cover_path=? WHERE album=? AND cover_path=''", (cv, alb))
        fc += c.rowcount
    conn.commit()
    return fd, fc

# ====== 跨歌手同名匹配 ======

def cross_singer_fill(conn):
    """用其他歌手同名歌曲的日期补翻唱版"""
    c = conn.cursor()
    c.execute("SELECT songmid,title,artist FROM songs WHERE release_date='' AND status='downloaded'")
    no_dt = [dict(r) for r in c.fetchall()]

    fd = 0
    for s in no_dt:
        c.execute("""SELECT artist,release_date FROM songs
            WHERE title=? AND release_date!='' AND artist!=? AND status='downloaded'
            ORDER BY release_date LIMIT 1""", (s['title'], s['artist']))
        match = c.fetchone()
        if match:
            c.execute("UPDATE songs SET release_date=? WHERE songmid=?", (match['release_date'], s['songmid']))
            fd += 1
            print(f"  [{s['artist']}] {s['title']} ← [{match['artist']}] {match['release_date']}", flush=True)
    conn.commit()
    return fd

# ====== SSR 批量修复 ======

def ssr_batch_fix(conn):
    """SSR批量修复无日期歌曲"""
    c = conn.cursor()
    c.execute("""SELECT songmid,title,album,artist FROM songs
        WHERE release_date='' AND status='downloaded' AND songmid NOT LIKE 'recover_%'""")
    todo = [dict(r) for r in c.fetchall()]
    if not todo: return 0, 0

    fd = fc = 0
    for i, s in enumerate(todo):
        d = ssr_detail(s['songmid'])
        if d.get("release_date"):
            c.execute("UPDATE songs SET release_date=? WHERE songmid=?", (d['release_date'], s['songmid']))
            fd += 1
            print(f"  [{i+1}/{len(todo)}] [{s['artist']}] {s['title']} → {d['release_date']}", flush=True)
        if d.get("album_name") and not s.get("album"):
            c.execute("UPDATE songs SET album=? WHERE songmid=?", (d['album_name'], s['songmid']))
        if d.get("albummid") and d.get("album_name"):
            an = d["album_name"] or s.get("album", "")
            if an:
                path = download_cover(d["albummid"], an)
                if path:
                    c.execute("UPDATE songs SET cover_path=? WHERE songmid=?", (path, s['songmid']))
                    fc += 1
        if (i+1) % 20 == 0: conn.commit()
        time.sleep(0.15)
    conn.commit()
    return fd, fc

# ====== 搜索补专辑名 ======

def search_albums_batch(conn, artist):
    """用搜索API补专辑名"""
    c = conn.cursor()
    c.execute("SELECT songmid,title FROM songs WHERE release_date='' AND status='downloaded' AND artist=? AND songmid NOT LIKE 'recover_%'", (artist,))
    todo = [dict(r) for r in c.fetchall()]
    if not todo: return 0

    fa = 0
    for i, s in enumerate(todo):
        _, an = search_one(artist, s['title'])
        if an:
            c.execute("UPDATE songs SET album=? WHERE songmid=?", (an, s['songmid']))
            fa += 1
            print(f"  [{i+1}/{len(todo)}] {s['title']} → {an}", flush=True)
        if (i+1) % 10 == 0: conn.commit()
        time.sleep(0.35)
    conn.commit()
    return fa

# ====== 时长提取 ======

def extract_durations(conn):
    """从MP3/M4A文件提取时长"""
    from mutagen.mp3 import MP3
    from mutagen.mp4 import MP4

    c = conn.cursor()
    c.execute("SELECT songmid,file_path FROM songs WHERE status='downloaded' AND duration=0 AND file_path!=''")
    todo = [dict(r) for r in c.fetchall()]
    if not todo: return 0

    done = 0
    for i, s in enumerate(todo):
        try:
            try: audio = MP3(s['file_path'])
            except: audio = MP4(s['file_path'])
            dur = int(audio.info.length)
            c.execute("UPDATE songs SET duration=? WHERE songmid=?", (dur, s['songmid']))
            done += 1
        except: pass
        if (i+1) % 200 == 0:
            conn.commit()
            print(f"  {i+1}/{len(todo)}: +{done}", flush=True)
    conn.commit()
    return done

# ====== 薛之谦 recover_ ID 修复 ======

def fix_recover_ids(conn):
    """用搜索API查真实songmid，替换recover_假ID"""
    c = conn.cursor()
    c.execute("SELECT songmid,title FROM songs WHERE release_date='' AND status='downloaded' AND artist='薛之谦'")
    todo = [dict(r) for r in c.fetchall()]
    if not todo: return 0

    fm = 0
    for i, s in enumerate(todo):
        mid, an = search_one("薛之谦", s['title'])
        if mid:
            c.execute("SELECT songmid FROM songs WHERE songmid=?", (mid,))
            if c.fetchone():
                c.execute("DELETE FROM songs WHERE songmid=?", (s['songmid'],))
            else:
                c.execute("UPDATE songs SET songmid=? WHERE songmid=?", (mid, s['songmid']))
            if an:
                c.execute("UPDATE songs SET album=? WHERE songmid=?", (an, mid))
            fm += 1
            print(f"  [{i+1}/{len(todo)}] {s['title']} → {mid}", flush=True)
        if (i+1) % 10 == 0: conn.commit()
        time.sleep(0.35)
    conn.commit()
    return fm

# ====== 完整修复流程 ======

def full_workflow(conn):
    """按顺序执行完整修复：搜索 → 同专辑兜底 → SSR → 跨歌手"""
    print("=== 1/5 李荣浩 搜索补专辑 ===")
    search_albums_batch(conn, "李荣浩")

    print("\n=== 2/5 薛之谦 recover_修复 ===")
    fix_recover_ids(conn)

    print("\n=== 3/5 同专辑兜底 ===")
    album_fill(conn)

    print("\n=== 4/5 SSR批量修复 ===")
    ssr_batch_fix(conn)

    print("\n=== 5/5 跨歌手匹配 ===")
    cross_singer_fill(conn)

# ====== 入口 ======

def stats(conn):
    c = conn.cursor()
    c.execute("""SELECT artist,COUNT(*) n,SUM(CASE WHEN release_date!='' THEN 1 ELSE 0 END) dt,
        SUM(CASE WHEN cover_path!='' THEN 1 ELSE 0 END) cv,SUM(CASE WHEN duration>0 THEN 1 ELSE 0 END) dur
        FROM songs WHERE status='downloaded' GROUP BY artist ORDER BY n DESC""")
    for r in c.fetchall():
        d = dict(r)
        ok = '✅' if d['n']==d['dt']==d['cv']==d['dur'] else f'❌'
        print(f"  {d['artist']:8s} {d['n']:4d} dt{d['dt']} cv{d['cv']} dur{d['dur']} {ok}")

def main():
    db.init_db()
    conn = db.get_conn()
    args = set(sys.argv[1:])

    if '--ssr' in args or '--all' in args:
        print("=== SSR批量修复 ===")
        fd, fc = ssr_batch_fix(conn)
        print(f"  +{fd}日期 +{fc}封面")

    if '--search' in args or '--all' in args:
        for artist in ['李荣浩', '薛之谦']:
            print(f"\n=== 搜索补专辑: {artist} ===")
            fa = search_albums_batch(conn, artist)
            print(f"  +{fa}专辑名")

    if '--album-fill' in args or '--all' in args:
        print("\n=== 同专辑兜底 ===")
        fd, fc = album_fill(conn)
        print(f"  +{fd}日期 +{fc}封面")

    if '--covers' in args or '--all' in args:
        print("\n=== 跨歌手匹配 ===")
        fd = cross_singer_fill(conn)
        print(f"  +{fd}日期")

    if '--full' in args:
        full_workflow(conn)

    if '--duration' in args:
        done = extract_durations(conn)
        print(f"  +{done}首")

    print()
    stats(conn)
    conn.close()
    print("\n[DONE]")

if __name__ == '__main__':
    main()
