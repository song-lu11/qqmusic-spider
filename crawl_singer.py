"""
多歌手爬虫 [SSR版] — 搜索 → 下载MP3 → SSR补元数据+封面
"""
import os, sys, time, re, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import database as db, downloader
from qqmusic_api import load_cookies, search_with_keyword, get_song_detail, download_cover

ALIASES = {"林俊杰": ["林俊杰", "JJ Lin"], "陈奕迅": ["陈奕迅", "Eason Chan"],
           "薛之谦": ["薛之谦", "Joker Xue"], "王力宏": ["王力宏", "Leehom Wang"],
           "李荣浩": ["李荣浩"], "周杰伦": ["周杰伦", "Jay Chou", "Jay"]}


def search_all(artist_name):
    keywords = ALIASES.get(artist_name, [artist_name])
    mids, songs = set(), []
    for kw in keywords:
        for page in range(1, 30):
            r = search_with_keyword(kw, result_num=50, page_num=page)
            slist = r.get("list", [])
            if not slist: break
            added = 0
            for s in slist:
                mid = s.get("mid")
                name = s.get("name") or s.get("songname", "")
                singers = [sg.get("name", "") for sg in s.get("singer", [])]
                if artist_name not in " ".join(singers): continue
                if "+" in name: continue
                if mid and mid not in mids:
                    mids.add(mid)
                    alb = s.get("album", {})
                    songs.append({"songmid": mid, "title": name, "artist": artist_name,
                                  "album": alb.get("name", "") if isinstance(alb, dict) else ""})
                    added += 1
            if added == 0: break
            time.sleep(0.5)
    return songs


def fix_metadata(artist_name):
    """SSR快速补日期+封面"""
    songs = db.get_all_songs()
    fd = fc = 0
    for s in songs:
        if s["artist"] != artist_name: continue
        if s.get("release_date") and s.get("cover_path"): continue
        detail = get_song_detail(s["songmid"])
        if detail.get("release_date"):
            db.update_song_meta(s["songmid"], release_date=detail["release_date"]); fd += 1
        am, an = detail.get("albummid", ""), detail.get("album_name", "") or s.get("album", "")
        if am and an:
            path = download_cover(am, an)
            if path:
                db.update_song_meta(s["songmid"], cover_path=path); fc += 1
        time.sleep(0.2)
    return fd, fc


def crawl_one(artist_name):
    print(f"\n{'='*50}\n  {artist_name}\n{'='*50}")
    print("[1/3] 搜索...")
    songs = search_all(artist_name)
    print(f"  找到 {len(songs)} 首")
    conn = db.get_conn(); cur = conn.cursor()
    cur.execute("SELECT songmid FROM songs WHERE status='downloaded'")
    existing = {r["songmid"] for r in cur.fetchall()}
    conn.close()
    new_songs = [s for s in songs if s["songmid"] not in existing]
    print(f"  新歌: {len(new_songs)} 首")
    if new_songs:
        print("[2/3] 下载...")
        downloader.download_batch(new_songs, quality="320", max_workers=3)
    else:
        print("[2/3] 跳过(无新歌)")
    print("[3/3] 元数据+封面...")
    fd, fc = fix_metadata(artist_name)
    print(f"  日期+{fd} 封面+{fc}")
    conn = db.get_conn(); cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM songs WHERE artist=? AND status='downloaded'", (artist_name,))
    total = cur.fetchone()[0]
    conn.close()
    print(f"  {artist_name}: {total} 首完成")


if __name__ == "__main__":
    db.init_db(); load_cookies(cookie_file="cookies.txt")
    for singer in ["李荣浩", "薛之谦"]:
        crawl_one(singer)
        time.sleep(3)
    print("\n[ALL DONE]")
