import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

# Sauvegarder les pages existantes s'il y en a
anciennes = cur.execute("SELECT nom_page, page_id, access_token FROM pages").fetchall()

cur.execute("DROP TABLE IF EXISTS pages")
cur.execute("""
CREATE TABLE pages (
    page_code INTEGER PRIMARY KEY AUTOINCREMENT,
    nom_page TEXT NOT NULL,
    page_id TEXT NOT NULL,
    access_token TEXT NOT NULL,
    dernier_post_stars TEXT DEFAULT '2000-01-01'
)
""")

for nom, pid, tok in anciennes:
    cur.execute("INSERT INTO pages (nom_page, page_id, access_token) VALUES (?, ?, ?)", (nom, pid, tok))

conn.commit()
conn.close()
print("✅ Table pages mise à jour : page_code est maintenant automatique (1, 2, 3...) !")
