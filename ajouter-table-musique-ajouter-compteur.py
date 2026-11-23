import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

cur.execute("""
CREATE TABLE IF NOT EXISTS compteurs_jour (
    date_jour TEXT NOT NULL,
    page_code TEXT NOT NULL,
    nb_posts INTEGER DEFAULT 0,
    PRIMARY KEY (date_jour, page_code)
)
""")
