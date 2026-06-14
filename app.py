"""
Flask 后端 — 多歌手音乐时间线网站
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import Flask, render_template, jsonify, send_file, request
import database as db

app = Flask(__name__, template_folder="templates")
db.init_db()
BASE = os.path.dirname(os.path.abspath(__file__))
DOWNLOADS = os.path.join(BASE, "downloads")
COVERS = os.path.join(BASE, "covers")
SONG_COVERS = os.path.join(BASE, "song_covers")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/stats")
def stats():
    return render_template("stats.html")


@app.route("/api/artists")
def api_artists():
    conn = db.get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT artist, COUNT(*) as total,
               COUNT(CASE WHEN release_date != '' THEN 1 END) as with_date,
               COUNT(CASE WHEN cover_path != '' THEN 1 END) as with_cover
        FROM songs WHERE status='downloaded'
        GROUP BY artist ORDER BY total DESC
    """)
    artists = [dict(r) for r in cur.fetchall()]
    # 合并 Jay Chou 到 周杰伦
    merged = []
    seen = set()
    for a in artists:
        name = a["artist"]
        if name in ("Jay Chou", "周杰伦微博台"):
            name = "周杰伦"
        if name in seen:
            continue
        seen.add(name)
        merged.append({"name": name, "total": a["total"],
                       "with_date": a["with_date"], "with_cover": a["with_cover"]})
    conn.close()
    return jsonify(merged)


@app.route("/api/songs")
def api_songs():
    artist = request.args.get("artist", "")
    grouped = db.get_songs_grouped(artist)
    return jsonify(grouped)


@app.route("/api/song/<songmid>")
def api_song(songmid):
    conn = db.get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM songs WHERE songmid=? AND status='downloaded'", (songmid,))
    row = cur.fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "not found"}), 404
    song = dict(row)
    song["comments"] = db.get_comments(songmid, 50)
    song["comment_count"] = db.get_comment_count(songmid)
    return jsonify(song)


@app.route("/audio/<songmid>")
def serve_audio(songmid):
    conn = db.get_conn()
    cur = conn.cursor()
    cur.execute("SELECT file_path FROM songs WHERE songmid=?", (songmid,))
    row = cur.fetchone()
    conn.close()
    if row and os.path.exists(row["file_path"]):
        return send_file(row["file_path"], mimetype="audio/mpeg")
    return "not found", 404


@app.route("/cover/<path:name>")
def serve_cover(name):
    for d in [SONG_COVERS, COVERS]:
        fp = os.path.join(d, name)
        if os.path.exists(fp):
            return send_file(fp, mimetype="image/jpeg")
    return "", 404


if __name__ == "__main__":
    app.run(port=5000, debug=True)
