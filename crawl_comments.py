"""
爬取 QQ音乐 歌曲评论 + 元数据 (每首200条)
"""
import os, sys, re, json, time, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import database as db
from qqmusic_api import load_cookies, session

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
COMMENT_URL = "https://c.y.qq.com/base/fcgi-bin/fcg_global_comment_h5.fcg"
COVER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "covers")
os.makedirs(COVER_DIR, exist_ok=True)


def get_song_detail(songmid):
    """SSR页面获取: song_id, release_date, play_count, albummid"""
    url = f"https://i.y.qq.com/v8/playsong.html?songmid={songmid}&_qmp=0"
    try:
        resp = session.get(url, headers={
            "User-Agent": "Mozilla/5.0 (Linux; Android 6.0) AppleWebKit/537.36",
            "Referer": "https://y.qq.com/",
        }, timeout=10)
        txt = resp.text
        si = txt.find("__ssrFirstPageData__=")
        si = txt.find("{", si)
        ei = txt.rfind("}", si, txt.find("</script>", si))
        if si < 0 or ei < 0:
            return {}
        raw = txt[si:ei + 1]
        b = chr(92)
        clean = raw.replace(b + chr(34), chr(34)).replace(b + chr(47), chr(47))
        data = json.loads(clean)
        song = data.get("song", {})
        album = song.get("album", {}) if isinstance(song.get("album"), dict) else {}
        return {
            "song_id": str(song.get("id", "")),
            "release_date": song.get("time_public", ""),
            "albummid": album.get("mid", ""),
        }
    except Exception:
        return {}


def download_cover(albummid, album_name):
    """下载封面"""
    filename = f"{album_name}.jpg" if album_name else f"{albummid}.jpg"
    path = os.path.join(COVER_DIR, filename)
    if os.path.exists(path):
        return path
    for size in ["500x500", "300x300"]:
        url = f"https://y.gtimg.cn/music/photo_new/T002R{size}M000{albummid}.jpg"
        try:
            resp = requests.get(url, stream=True, timeout=10)
            if resp.status_code == 200:
                with open(path, "wb") as f:
                    for chunk in resp.iter_content(8192):
                        f.write(chunk)
                return path
        except Exception:
            continue
    return ""


def crawl_comments(song_id, target=200):
    """爬取评论 - 分页+重试+去重, 目标200条"""
    all_comments = []
    seen = set()
    empty_cnt = 0
    for page in range(25):
        params = {
            "g_tk": "5381", "loginUin": "0", "hostUin": "0",
            "format": "json", "inCharset": "utf8", "outCharset": "GB2312",
            "notice": "0", "platform": "yqq.json", "needNewCode": "0",
            "cid": "205360772", "reqtype": "2", "biztype": "1",
            "topid": song_id, "cmd": "8", "needmusiccrit": "0",
            "pagenum": page, "pagesize": "25",
        }
        added = 0
        for retry in range(3):
            try:
                resp = session.get(COMMENT_URL, params=params,
                                   headers={"Referer": "https://y.qq.com/", "User-Agent": UA},
                                   timeout=10)
                data = resp.json()
                clist = data.get("comment", {}).get("commentlist")
                if not clist:
                    empty_cnt += 1
                    break
                empty_cnt = 0
                for c in clist:
                    content = c.get("rootcommentcontent", "")
                    if not content: continue
                    key = content[:80]
                    if key in seen: continue
                    seen.add(key)
                    all_comments.append({
                        "songmid": "",
                        "nickname": c.get("nick", ""),
                        "content": content,
                        "like_count": int(c.get("praisenum", 0)),
                        "comment_time": c.get("time", ""),
                    })
                    added += 1
                break
            except Exception:
                if retry < 2:
                    time.sleep(0.5)

        if empty_cnt >= 3 or len(all_comments) >= target:
            break
        time.sleep(0.1)
    return all_comments[:target]


def fix_all_metadata():
    """批量补全所有歌曲的日期和封面"""
    load_cookies(cookie_file="cookies.txt")
    songs = db.get_all_songs()
    fixed_dt = fixed_cv = 0
    for i, s in enumerate(songs):
        mid = s["songmid"]
        if s.get("release_date") and s.get("cover_path"):
            continue
        detail = get_song_detail(mid)
        if not s.get("release_date") and detail.get("release_date"):
            db.update_song_meta(mid, release_date=detail["release_date"])
            fixed_dt += 1
        if not s.get("cover_path"):
            am = detail.get("albummid", "")
            aname = s.get("album", "")
            if am and aname:
                path = download_cover(am, aname)
                if path:
                    db.update_song_meta(mid, cover_path=path)
                    fixed_cv += 1
        if (i + 1) % 30 == 0:
            print(f"  元数据: {i+1}/{len(songs)} (日期+{fixed_dt} 封面+{fixed_cv})")
        time.sleep(0.1)
    return fixed_dt, fixed_cv


def crawl_all_comments():
    """批量爬取所有歌曲的评论"""
    load_cookies(cookie_file="cookies.txt")
    songs = db.get_all_songs()
    total_new = 0
    for i, s in enumerate(songs):
        mid = s["songmid"]
        if db.has_comments(mid):
            continue
        detail = get_song_detail(mid)
        sid = detail.get("song_id", "")
        if not sid:
            continue
        comments = crawl_comments(sid, 200)
        for c in comments:
            c["songmid"] = mid
        db.save_comments_batch(comments)
        total_new += len(comments)
        if (i + 1) % 10 == 0:
            print(f"  评论: {i+1}/{len(songs)} (累计+{total_new}条)")
        time.sleep(0.1)
    return total_new


if __name__ == "__main__":
    db.init_db()
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"

    if cmd == "meta":
        print("[1/2] 补全元数据...")
        dt, cv = fix_all_metadata()
        print(f"完成: 日期+{dt} 封面+{cv}")
    elif cmd == "comments":
        print("[2/2] 爬取评论...")
        n = crawl_all_comments()
        print(f"完成: +{n} 条评论")
    else:
        print("[1/2] 补全元数据...")
        dt, cv = fix_all_metadata()
        print(f"日期+{dt} 封面+{cv}")
        print("\n[2/2] 爬取评论...")
        n = crawl_all_comments()
        print(f"评论+{n} 条")
