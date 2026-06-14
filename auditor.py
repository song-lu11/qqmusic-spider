"""
数据审查模块 — 状态检查、翻唱检测、健康诊断
============================================
用法: python auditor.py [--status] [--covers] [--health] [--all]
"""

import sys, os, re, json, time, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import database as db

BASE = os.path.dirname(os.path.abspath(__file__))
COLORS = {'陈奕迅':'#1ed760','林俊杰':'#4a9eff','周杰伦':'#f5c518','薛之谦':'#e94560','李荣浩':'#9b59b6'}
ARTISTS = ['陈奕迅','林俊杰','周杰伦','薛之谦','李荣浩']

# ====== 状态检查 ======

def full_status():
    """全量状态报告"""
    db.init_db()
    c = db.get_conn().cursor()
    c.execute("""SELECT artist,COUNT(*) n,SUM(CASE WHEN release_date!='' THEN 1 ELSE 0 END) dt,
        SUM(CASE WHEN cover_path!='' THEN 1 ELSE 0 END) cv,SUM(CASE WHEN file_path!='' THEN 1 ELSE 0 END) mp3,
        SUM(CASE WHEN duration>0 THEN 1 ELSE 0 END) dur
        FROM songs WHERE status='downloaded' GROUP BY artist ORDER BY n DESC""")
    print(f"{'歌手':10s} {'歌曲':>5s} {'日期':>5s} {'封面':>5s} {'MP3':>5s} {'时长':>5s}")
    print('-'*45)
    total = 0; td = tc = tm = tu = 0
    for r in c.fetchall():
        d = dict(r)
        total += d['n']; td += d['dt']; tc += d['cv']; tm += d['mp3']; tu += d['dur']
        ok = '✅' if d['n']==d['dt']==d['cv']==d['mp3']==d['dur'] else '⚠️'
        print(f"  {d['artist']:10s} {d['n']:5d} {d['dt']:5d} {d['cv']:5d} {d['mp3']:5d} {d['dur']:5d} {ok}")
    print('-'*45)
    print(f"  {'合计':10s} {total:5d} {td:5d} {tc:5d} {tm:5d} {tu:5d}")

    # 空字段
    c.execute("""SELECT
        SUM(CASE WHEN release_date='' THEN 1 ELSE 0 END) no_dt,
        SUM(CASE WHEN cover_path='' THEN 1 ELSE 0 END) no_cv,
        SUM(CASE WHEN file_path='' THEN 1 ELSE 0 END) no_mp3,
        SUM(CASE WHEN duration=0 THEN 1 ELSE 0 END) no_dur
        FROM songs WHERE status='downloaded'""")
    d = dict(c.fetchone())
    issues = []
    if d['no_dt']: issues.append(f"日期×{d['no_dt']}")
    if d['no_cv']: issues.append(f"封面×{d['no_cv']}")
    if d['no_mp3']: issues.append(f"MP3×{d['no_mp3']}")
    if d['no_dur']: issues.append(f"时长×{d['no_dur']}")
    print(f"\n空字段: {' | '.join(issues) if issues else '✅ 全部完整'}")

    # 残残留
    c.execute("SELECT COUNT(*) FROM songs WHERE songmid LIKE 'recover_%'")
    rec = c.fetchone()[0]
    if rec: print(f"recover_: {rec}首 ⚠️")

    # 评论
    c.execute("SELECT COUNT(*) total, COUNT(DISTINCT songmid) songs FROM comments")
    cmt = c.fetchone()
    print(f"评论: {cmt[0]}条 / {cmt[1]}首歌")

    # DB大小
    print(f"数据库: {os.path.getsize(os.path.join(BASE,'music.db'))/1024/1024:.1f}MB")
    db.get_conn().close()

# ====== 翻唱检测 ======

VARIETY_KW = [
    '好声音','歌谣季','嗨，唱起来','蒙面','跨界','梦想的声音','金曲捞',
    '音浪合伙人','中国新声代','中国新说唱','中国新歌声','乐队无限',
    '我是歌手','超强音浪','美好的时光','无限歌谣季','一起乐队吧',
    '作战吧偶像','谁是大歌神','重返十七','中国梦之声','我们的歌',
    '演唱会','巡演','音乐节','跨年','盛典','颁奖','典礼','Live','live',
    '现场版','现场','Demo','DEMO','音乐缘计划','天天向上','快乐大本营',
    '我想和你唱','中国梦想秀','青春有你','明日之子','王牌对王牌',
    '0.8x','环绕','Bar','RNB','酒吧','中秋','春节','元宵','新年',
    '中央电视台','江苏卫视','湖南卫视','东方卫视','抖音','快手',
]

def is_variety(album_name):
    if not album_name: return False
    for kw in VARIETY_KW:
        if kw.lower() in album_name.lower(): return True
    return False

def detect_covers():
    """双重验证翻唱检测"""
    db.init_db()
    c = db.get_conn().cursor()
    c.execute("SELECT artist,title,album,release_date,songmid FROM songs WHERE status='downloaded'")
    all_songs = [dict(r) for r in c.fetchall()]

    # 专辑归属
    album_owner = {}
    c.execute("""SELECT album,artist,COUNT(*) n FROM songs WHERE status='downloaded'
        AND album!='' AND album IS NOT NULL GROUP BY album,artist""")
    for r in c.fetchall():
        d = dict(r)
        if not is_variety(d['album']):
            if d['album'] not in album_owner or d['n'] > album_owner[d['album']]['n']:
                album_owner[d['album']] = {'artist': d['artist'], 'n': d['n']}

    # 按歌名分组
    by_title = {}
    for s in all_songs:
        by_title.setdefault(s['title'], []).append(s)

    certain, uncertain = [], []
    for title, entries in by_title.items():
        artists_set = set(e['artist'] for e in entries)
        if len(artists_set) <= 1: continue

        studio = [e for e in entries if e['album'] and not is_variety(e['album'])]
        if not studio:
            for e in entries: uncertain.append({'title':title,'artist':e['artist'],'album':e['album']})
            continue

        studio_dated = [e for e in studio if e['release_date']]
        studio.sort(key=lambda x: x['release_date'] or '9999')
        original = studio[0]
        for e in entries:
            if e['artist'] != original['artist']:
                certain.append({
                    'title':title,'cover_artist':e['artist'],'cover_album':e['album'],
                    'original_artist':original['artist'],'original_album':original['album'],
                    'original_date':original['release_date']
                })

    # 输出
    by_artist = {}
    for cv in certain:
        by_artist.setdefault(cv['cover_artist'], []).append(cv)

    for artist in ARTISTS:
        items = by_artist.get(artist, [])
        if not items: continue
        print(f"\n── {artist} 翻唱 {len(items)}首 ──")
        for cv in items:
            print(f"  {cv['title']} ← {cv['original_artist']} [{cv['original_album']} {cv['original_date']}]")

    by_artist2 = {}
    for u in uncertain: by_artist2.setdefault(u['artist'], []).append(u)
    print(f"\n── 不确定 {len(uncertain)}首 ──")
    for artist in ARTISTS:
        items = by_artist2.get(artist, [])
        for u in items:
            print(f"  ? [{u['artist']}] {u['title']}")

    print(f"\n确定翻唱: {len(certain)} | 不确定: {len(uncertain)}")
    db.get_conn().close()

# ====== 健康检查 ======

def health_check():
    """数据库完整性诊断"""
    db.init_db()
    c = db.get_conn().cursor()

    c.execute('SELECT COUNT(*), COUNT(DISTINCT songmid) FROM songs WHERE status="downloaded"')
    r = c.fetchone()
    print(f"歌曲: {r[0]}首, 唯一ID: {r[1]} {'✅' if r[0]==r[1] else '⚠️'}")

    c.execute("""SELECT SUM(CASE WHEN title='' THEN 1 ELSE 0 END) et,
        SUM(CASE WHEN release_date='' THEN 1 ELSE 0 END) ed,
        SUM(CASE WHEN cover_path='' THEN 1 ELSE 0 END) ec,
        SUM(CASE WHEN file_path='' THEN 1 ELSE 0 END) ef,
        SUM(CASE WHEN duration=0 THEN 1 ELSE 0 END) eu
        FROM songs WHERE status='downloaded'""")
    d = dict(c.fetchone())
    for k,v in [('歌名',d['et']),('日期',d['ed']),('封面',d['ec']),('MP3',d['ef']),('时长',d['eu'])]:
        print(f"  空{k}: {v} {'✅' if v==0 else '⚠️'}")

    c.execute('SELECT DISTINCT artist FROM songs WHERE status="downloaded"')
    artists = sorted([r['artist'] for r in c.fetchall()])
    print(f"  歌手: {artists} {'✅' if artists==ARTISTS else '⚠️'}")

    # 孤儿数据
    c.execute('SELECT COUNT(*) FROM comments WHERE songmid NOT IN (SELECT songmid FROM songs WHERE status="downloaded")')
    orphan_cmt = c.fetchone()[0]
    print(f"  孤儿评论: {orphan_cmt}")

    # MP3
    c.execute("SELECT file_path FROM songs WHERE status='downloaded' AND file_path!=''")
    missing = sum(1 for r in c.fetchall() if not os.path.exists(r['file_path']))
    print(f"  MP3缺失: {missing} {'✅' if missing==0 else '⚠️'}")

    db.get_conn().close()

# ====== 入口 ======

def main():
    args = set(sys.argv[1:])
    if '--status' in args or '--all' in args: full_status()
    if '--covers' in args or '--all' in args: detect_covers()
    if '--health' in args or '--all' in args: health_check()
    if not args:
        full_status()

if __name__ == '__main__':
    main()
