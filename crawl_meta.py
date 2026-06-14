"""
爬取歌曲元数据: 发行日期、播放量、收藏数、封面图
"""
import os, re, time, json, requests, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import database as db
from qqmusic_api import load_cookies, session

COVER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "covers")
os.makedirs(COVER_DIR, exist_ok=True)
UA = "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36"


def crawl_metadata(songmid):
    """爬取单首歌的发行日期、播放量、收藏数"""
    url = f"https://i.y.qq.com/v8/playsong.html?songmid={songmid}&_qmp=0"
    resp = requests.get(url, cookies=session.cookies.get_dict(),
                        headers={"User-Agent": UA, "Referer": "https://y.qq.com/"})
    if resp.status_code != 200:
        return {}
    try:
        match = re.findall(r'__ssrFirstPageData__\s*=(.*?)</script>', resp.text)
        data = json.loads(match[0]) if match else {}
        sl = data.get("songList", [{}])[0]
        return {
            "release_date": sl.get("publishDate", ""),
            "play_count": int(sl.get("playcnt", 0)),
            "fav_count": int(sl.get("favcnt", 0)),
        }
    except Exception:
        return {}


def download_cover(albummid):
    """下载专辑封面到本地"""
    for size in ["300x300", "500x500"]:
        url = f"https://y.gtimg.cn/music/photo_new/T002R{size}M000{albummid}.jpg"
        resp = requests.get(url, stream=True, timeout=10)
        if resp.status_code == 200:
            path = os.path.join(COVER_DIR, f"{albummid}.jpg")
            with open(path, "wb") as f:
                for chunk in resp.iter_content(8192):
                    f.write(chunk)
            return path
    return ""


def crawl_all():
    """批量爬取所有歌曲的元数据 + 封面"""
    load_cookies(cookie_file="cookies.txt")
    songs = db.get_all_songs()
    done = 0
    for s in songs:
        if s.get("release_date"):
            done += 1
            continue
        mid = s["songmid"]
        meta = crawl_metadata(mid)
        if meta:
            db.update_song_meta(mid, **meta)
        # 封面
        albummid = s.get("album", "")  # no mid available, try search
        if not s.get("cover_path") and albummid:
            # use songmid as fallback
            pass
        done += 1
        if done % 20 == 0:
            print(f"  元数据进度: {done}/{len(songs)}")
        time.sleep(0.3)

    # 下载所有封面
    conn = db.get_conn()
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT album FROM songs WHERE status='downloaded' AND album!=''")
    albums = [r["album"] for r in cur.fetchall()]
    conn.close()
    for alb in albums:
        # 从现有歌曲获取 albummid
        cur2 = db.get_conn().cursor()
        cur2.execute(
            "SELECT songmid FROM songs WHERE album=? AND status='downloaded' LIMIT 1",
            (alb,),
        )
        row = cur2.fetchone()
        if not row:
            continue
        # 通过 playsong 页面获取 albummid
        mid = row["songmid"]
        url = f"https://i.y.qq.com/v8/playsong.html?songmid={mid}&_qmp=0"
        try:
            r = requests.get(url, cookies=session.cookies.get_dict(),
                             headers={"User-Agent": UA}, timeout=10)
            m = re.findall(r'__ssrFirstPageData__\s*=(.*?)</script>', r.text)
            data = json.loads(m[0]) if m else {}
            album_info = data.get("songList", [{}])[0].get("album", {})
            albummid = album_info.get("mid", "")
            if albummid:
                path = download_cover(albummid)
                if path:
                    db.get_conn().cursor().execute(
                        "UPDATE songs SET cover_path=? WHERE album=?",
                        (path, alb),
                    )
                    db.get_conn().commit()
        except Exception:
            continue
        time.sleep(0.5)

    print(f"[✓] 元数据爬取完成")


if __name__ == "__main__":
    db.init_db()
    crawl_all()
