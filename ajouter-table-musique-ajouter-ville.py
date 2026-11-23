import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

cur.execute("""
CREATE TABLE IF NOT EXISTS villes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    page_code TEXT NOT NULL,
    nom_ville TEXT NOT NULL,
    dossier_photos TEXT NOT NULL,
    nb_fois_publie INTEGER DEFAULT 0,
    dernier_post TEXT DEFAULT '2000-01-01',
    FOREIGN KEY (page_code) REFERENCES pages(page_code)
)
""")
