"""
下载器模块 — 批量下载 MP3 + 进度条
===================================
使用线程池并发下载，支持断点续传、重试、进度显示。
"""

import os
import time
import random
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from tqdm import tqdm

import database as db

# 下载目录
DOWNLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloads")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# 并发数 & 重试
MAX_WORKERS = 8
MAX_RETRIES = 3
RETRY_DELAY = 2  # 秒

# 下载进度锁
_lock = threading.Lock()
_stats = {"success": 0, "failed": 0, "skipped": 0}


def sanitize_filename(name):
    """清理文件名中的非法字符"""
    return (
        name.replace("/", "_")
        .replace("\\", "_")
        .replace(":", "_")
        .replace("*", "_")
        .replace("?", "_")
        .replace('"', "_")
        .replace("<", "_")
        .replace(">", "_")
        .replace("|", "_")
    )


def download_one(song, quality="320", skip_existing=True):
    """
    下载单首歌曲。

    参数:
        song: dict, 包含 songmid, title, artist, album 等字段
        quality: 音质，128/320/m4a
        skip_existing: 是否跳过已存在的

    返回:
        dict: 下载结果 {success, file_path, file_size, error}
    """
    from qqmusic_api import get_music_url

    songmid = song.get("songmid") or song.get("mid")
    title = song.get("title") or song.get("songname") or song.get("name", "未知")
    artist = (
        song.get("artist")
        or (song.get("singer") and song["singer"][0].get("name"))
        or "未知"
    )
    # album 可能是 dict（API返回）或 str，统一处理
    _album = song.get("album") or song.get("albumname") or ""
    if isinstance(_album, dict):
        album = _album.get("name") or _album.get("title") or ""
    else:
        album = str(_album) if _album else ""
    duration = song.get("duration") or song.get("interval") or 0

    # 随机延迟，防止风控（在锁外执行）
    delay = random.uniform(0.5, 1.5)
    time.sleep(delay)

    # 检查是否已存在
    if skip_existing and db.song_exists(songmid):
        with _lock:
            _stats["skipped"] += 1
        return {"success": False, "skipped": True, "songmid": songmid}

    # 构造文件名
    safe_title = sanitize_filename(title)
    safe_artist = sanitize_filename(artist)
    ext = "mp3" if quality in ("128", "320") else "m4a"
    filename = f"{safe_title} - {safe_artist}.{ext}"
    filepath = os.path.join(DOWNLOAD_DIR, filename)

    # 去重文件名
    counter = 1
    while os.path.exists(filepath):
        filename = f"{safe_title} - {safe_artist}_{counter}.{ext}"
        filepath = os.path.join(DOWNLOAD_DIR, filename)
        counter += 1

    # 获取下载链接（不可下载的歌直接跳过，不浪费重试）
    url = get_music_url(songmid, quality)
    if not url:
        with _lock:
            _stats["failed"] += 1
        return {"success": False, "error": "无法获取下载链接", "songmid": songmid}

    # 下载文件（含重试）
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(url, stream=True, timeout=120, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                              "AppleWebKit/537.36",
                "Referer": "https://y.qq.com/",
            })
            resp.raise_for_status()

            # --- 检测是否为加密文件 (QMC 魔数) ---
            # QMC 文件开头有特定标识，若检测到则跳过
            magic = resp.content[:4] if len(resp.content) > 4 else b""
            # ID3v2 MP3 以 b"ID3" 开头, MPEG MP3 以 b"\xff\xfb" 或 b"\xff\xf3" 开头
            # QMC 以 b"\x00\x00\x00" 或特定加密头开头
            if magic[:2] == b"\x00\x01" or magic == b"\x00\x00\x00\x00":
                resp.close()
                raise RuntimeError("检测到加密文件，vkey 可能已失效或该歌曲需客户端解密")

            total_size = int(resp.headers.get("content-length", 0))

            with open(filepath, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    f.write(chunk)

            actual_size = os.path.getsize(filepath)

            # 保存到数据库
            db.save_song(
                songmid=songmid,
                title=title,
                artist=artist,
                album=album,
                duration=duration,
                quality=quality,
                file_size=actual_size,
                file_path=filepath,
            )
            db.log_download(songmid, title, actual_size, "success")

            with _lock:
                _stats["success"] += 1

            return {
                "success": True,
                "file_path": filepath,
                "file_size": actual_size,
                "songmid": songmid,
            }

        except Exception as e:
            if attempt < MAX_RETRIES - 1:
                wait = RETRY_DELAY * (2 ** attempt) + random.uniform(0, 1)
                time.sleep(wait)
            else:
                # 清理失败文件
                if os.path.exists(filepath):
                    os.remove(filepath)
                with _lock:
                    _stats["failed"] += 1
                db.log_download(songmid, title, 0, "failed", str(e))
                return {"success": False, "error": str(e), "songmid": songmid}


def download_batch(songs, quality="320", max_workers=None,
                   skip_existing=True, show_progress=True):
    """
    批量下载歌曲。

    参数:
        songs:      歌曲列表 (list of dict), 每项需含 songmid/mid
        quality:    音质 (128/320/m4a)
        max_workers: 并发线程数，默认使用 MAX_WORKERS
        skip_existing: 是否跳过已下载的
        show_progress: 是否显示进度条

    返回:
        dict: {total, success, failed, skipped}
    """
    global _stats
    _stats = {"success": 0, "failed": 0, "skipped": 0}

    if max_workers is None:
        max_workers = MAX_WORKERS

    total = len(songs)
    print(f"\n{'='*50}")
    print(f"  准备下载 {total} 首歌曲")
    print(f"  音质: {quality}kbps MP3" if quality != "m4a"
          else "  音质: m4a")
    print(f"  并发数: {max_workers}")
    print(f"  下载目录: {DOWNLOAD_DIR}")
    print(f"{'='*50}\n")

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(download_one, song, quality, skip_existing): song
            for song in songs
        }

        if show_progress:
            pbar = tqdm(
                total=total,
                desc="下载进度",
                unit="首",
                ncols=100,
            )

        for future in as_completed(futures):
            result = future.result()
            if show_progress:
                pbar.update(1)
                status_char = (
                    "✓" if result.get("success")
                    else "→" if result.get("skipped")
                    else "✗"
                )
                pbar.set_postfix_str(
                    f"{status_char} | ✓{_stats['success']} "
                    f"→{_stats['skipped']} ✗{_stats['failed']}"
                )

        if show_progress:
            pbar.close()

    print(f"\n{'='*50}")
    print(f"  下载完成!")
    print(f"  成功: {_stats['success']}")
    print(f"  跳过: {_stats['skipped']}")
    print(f"  失败: {_stats['failed']}")
    print(f"{'='*50}\n")

    return {
        "total": total,
        "success": _stats["success"],
        "failed": _stats["failed"],
        "skipped": _stats["skipped"],
    }
