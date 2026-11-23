import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

cur.execute("""
CREATE TABLE IF NOT EXISTS photos_stars (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artiste_id INTEGER NOT NULL,
    fichier TEXT NOT NULL,
    nb_fois_utilisee INTEGER DEFAULT 0,
    FOREIGN KEY (artiste_id) REFERENCES artistes(id)
)
""")

conn.commit()
conn.close()
print("✅ Table photos_stars créée dans bm.db !")
