"""
数据库模块 — SQLite 存储
==========================
管理已下载歌曲元数据、下载日志、歌单记录。
"""

import sqlite3
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "music.db")


def get_conn():
    """获取数据库连接"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """初始化数据库表"""
    conn = get_conn()
    cur = conn.cursor()

    # 歌曲表
    cur.execute("""
        CREATE TABLE IF NOT EXISTS songs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            songmid TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            artist TEXT NOT NULL,
            album TEXT DEFAULT '',
            duration INTEGER DEFAULT 0,
            quality TEXT DEFAULT '320',
            file_size INTEGER DEFAULT 0,
            file_path TEXT DEFAULT '',
            cover_url TEXT DEFAULT '',
            lyric TEXT DEFAULT '',
            download_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            status TEXT DEFAULT 'pending'
        )
    """)

    # 歌单表
    cur.execute("""
        CREATE TABLE IF NOT EXISTS playlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            playlist_id TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            song_count INTEGER DEFAULT 0,
            fetch_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 下载日志
    cur.execute("""
        CREATE TABLE IF NOT EXISTS download_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            songmid TEXT NOT NULL,
            title TEXT DEFAULT '',
            file_size INTEGER DEFAULT 0,
            status TEXT DEFAULT 'success',
            error_msg TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 评论表
    cur.execute("""
        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            songmid TEXT NOT NULL,
            nickname TEXT DEFAULT '',
            content TEXT DEFAULT '',
            like_count INTEGER DEFAULT 0,
            comment_time TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_comments_songmid
        ON comments(songmid)
    """)

    # 迁移: 新增字段 (忽略已存在的错误)
    for col, dtype in [
        ("release_date", "TEXT DEFAULT ''"),
        ("play_count", "INTEGER DEFAULT 0"),
        ("fav_count", "INTEGER DEFAULT 0"),
        ("cover_path", "TEXT DEFAULT ''"),
    ]:
        try:
            cur.execute(f"ALTER TABLE songs ADD COLUMN {col} {dtype}")
        except:
            pass  # 列已存在

    conn.commit()
    conn.close()
    print(f"[✓] 数据库初始化完成: {DB_PATH}")


def song_exists(songmid):
    """检查歌曲是否已下载"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT id FROM songs WHERE songmid=? AND status='downloaded'",
        (songmid,),
    )
    result = cur.fetchone()
    conn.close()
    return result is not None


def save_song(songmid, title, artist, album="", duration=0,
              quality="320", file_size=0, file_path="",
              cover_url="", lyric=""):
    """保存/更新歌曲记录"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO songs (songmid, title, artist, album, duration,
                           quality, file_size, file_path, cover_url,
                           lyric, status, download_time)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'downloaded', ?)
        ON CONFLICT(songmid) DO UPDATE SET
            file_path=excluded.file_path,
            file_size=excluded.file_size,
            status='downloaded',
            download_time=excluded.download_time
    """, (
        songmid, title, artist, album, duration,
        quality, file_size, file_path, cover_url,
        lyric, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    ))
    conn.commit()
    conn.close()


def log_download(songmid, title="", file_size=0,
                 status="success", error_msg=""):
    """记录下载日志"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO download_log (songmid, title, file_size,
                                  status, error_msg)
        VALUES (?, ?, ?, ?, ?)
    """, (songmid, title, file_size, status, error_msg))
    conn.commit()
    conn.close()


def save_playlist(playlist_id, name, song_count=0):
    """保存歌单信息"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO playlists (playlist_id, name, song_count, fetch_time)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(playlist_id) DO UPDATE SET
            name=excluded.name,
            song_count=excluded.song_count,
            fetch_time=excluded.fetch_time
    """, (playlist_id, name, song_count,
          datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    conn.close()


def get_stats():
    """获取下载统计"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT COUNT(*) as count, SUM(file_size) as total_size "
        "FROM songs WHERE status='downloaded'"
    )
    row = cur.fetchone()
    conn.close()
    total = row["count"] or 0
    total_mb = round((row["total_size"] or 0) / (1024 * 1024), 2)
    return total, total_mb


def get_all_songs():
    """获取所有已下载歌曲"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT * FROM songs WHERE status='downloaded' "
        "ORDER BY download_time DESC"
    )
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def save_comments_batch(comments):
    """批量保存评论，唯一索引自动去重"""
    if not comments:
        return
    conn = get_conn()
    cur = conn.cursor()
    cur.executemany("""
        INSERT OR IGNORE INTO comments (songmid, nickname, content, like_count, comment_time)
        VALUES (:songmid, :nickname, :content, :like_count, :comment_time)
    """, comments)
    conn.commit()
    conn.close()


def get_comment_count(songmid):
    """获取某首歌的评论数"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM comments WHERE songmid=?", (songmid,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else 0


def has_comments(songmid):
    """歌曲是否已爬过评论"""
    return get_comment_count(songmid) > 0


def get_comments(songmid, limit=50):
    """获取某首歌的评论"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT * FROM comments WHERE songmid=? ORDER BY like_count DESC LIMIT ?",
        (songmid, limit),
    )
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_song_meta(songmid, **kwargs):
    """更新歌曲元数据 (release_date, play_count, fav_count, cover_path)"""
    if not kwargs:
        return
    conn = get_conn()
    cur = conn.cursor()
    sets = ", ".join(f"{k}=?" for k in kwargs)
    vals = list(kwargs.values()) + [songmid]
    cur.execute(f"UPDATE songs SET {sets} WHERE songmid=?", vals)
    conn.commit()
    conn.close()


def get_songs_grouped(artist=""):
    """按年份分组获取歌曲，可选歌手过滤"""
    conn = get_conn()
    cur = conn.cursor()
    if artist:
        cur.execute("""
            SELECT * FROM songs WHERE status='downloaded'
            AND (artist=? OR (artist IN ('Jay Chou','周杰伦微博台') AND ?='周杰伦'))
            ORDER BY release_date, title
        """, (artist, artist))
    else:
        cur.execute("SELECT * FROM songs WHERE status='downloaded' ORDER BY release_date, title")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    grouped = {}
    for s in rows:
        year = (s.get("release_date") or "未知")[:4]
        if not year.isdigit():
            year = "未知"
        grouped.setdefault(year, []).append(s)
    return grouped
