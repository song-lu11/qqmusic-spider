"""
QQ音乐 API — SSR + 搜索 双通道 (2026.06 稳定版)
"""
import json, requests, re, os

_raw_cookie = ""
BASE = os.path.dirname(os.path.abspath(__file__))
UA_MOBILE = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36"


def load_cookies(cookie_string=None, cookie_file=None):
    global _raw_cookie
    if cookie_file:
        with open(cookie_file, "r", encoding="utf-8") as f:
            _raw_cookie = f.read().strip()
    elif cookie_string:
        _raw_cookie = cookie_string
    print(f"[OK] Cookie ({len(_raw_cookie)} chars)")


def _headers(extra=None):
    h = {"User-Agent": UA_MOBILE, "Referer": "https://y.qq.com/"}
    if _raw_cookie:
        h["Cookie"] = _raw_cookie
    if extra:
        h.update(extra)
    return h


# ====== SSR 通道 (主要) ======

def get_music_url(songmid, quality="320", origin=False):
    """SSR页面提取播放链接"""
    try:
        r = requests.get(f"https://i.y.qq.com/v8/playsong.html?songmid={songmid}&_qmp=0",
                         headers=_headers(), timeout=10)
        txt = r.text
        si = txt.find("{", txt.find("__ssrFirstPageData__="))
        ei = txt.rfind("}", si, txt.find("</script>", si))
        if si < 0 or ei < 0: return ""
        b = chr(92)
        raw = txt[si:ei + 1].replace(b + chr(34), chr(34)).replace(b + chr(47), chr(47))
        song = json.loads(raw).get("song", {})
        if origin: return song
        return song.get("playUrl", "").replace(b + "u002F", "/")
    except:
        return ""


def get_song_detail(songmid):
    """SSR获取: id, time_public, albummid, album_name, playUrl"""
    try:
        r = requests.get(f"https://i.y.qq.com/v8/playsong.html?songmid={songmid}&_qmp=0",
                         headers=_headers(), timeout=10)
        txt = r.text
        si = txt.find("{", txt.find("__ssrFirstPageData__="))
        ei = txt.rfind("}", si, txt.find("</script>", si))
        if si < 0 or ei < 0: return {}
        b = chr(92)
        raw = txt[si:ei + 1].replace(b + chr(34), chr(34)).replace(b + chr(47), chr(47))
        song = json.loads(raw).get("song", {})
        album = song.get("album", {}) if isinstance(song.get("album"), dict) else {}
        return {
            "song_id": str(song.get("id", "")),
            "release_date": song.get("time_public", ""),
            "albummid": album.get("mid", ""),
            "album_name": album.get("name", ""),
            "play_url": song.get("playUrl", "").replace(b + "u002F", "/"),
        }
    except:
        return {}


def download_cover(albummid, album_name):
    """QQ音乐CDN下载封面"""
    fn = re.sub(r'[\\/:*?"<>|]', '-', album_name) + ".jpg"
    fp = os.path.join(BASE, "covers", fn)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    if os.path.exists(fp) and os.path.getsize(fp) > 2000:
        return fp
    for size in ["500x500", "300x300"]:
        url = f"https://y.gtimg.cn/music/photo_new/T002R{size}M000{albummid}.jpg"
        try:
            r = requests.get(url, stream=True, timeout=10)
            if r.status_code == 200 and len(r.content) > 2000:
                with open(fp, "wb") as f:
                    for c in r.iter_content(8192): f.write(c)
                return os.path.abspath(fp)
        except:
            continue
    return ""


# ====== 搜索通道 (备用) ======

def search_with_keyword(keyword, search_type=0, result_num=50, page_num=1, origin=False):
    """搜索API — 仅在需要songmid列表时使用"""
    body = json.dumps({
        "comm": {"ct": "19", "cv": "1859", "uin": "0"},
        "req": {"method": "DoSearchForQQMusicDesktop", "module": "music.search.SearchCgiService",
                "param": {"grp": 1, "num_per_page": result_num, "page_num": page_num,
                          "query": keyword, "search_type": search_type}}
    })
    resp = requests.post("https://u.y.qq.com/cgi-bin/musicu.fcg",
                         data=body.encode("utf-8"), headers=_headers({"Content-Type": "application/json;charset=utf-8"}))
    data = resp.json()
    if origin: return data
    body_data = data["req"]["data"]["body"]
    keys = {0: "song", 7: "song", 2: "album", 3: "songlist", 4: "mv", 8: "user"}
    return body_data.get(keys.get(search_type, ""), body_data)
