import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()
cur.execute("UPDATE artistes SET dernier_jour_publier = '' WHERE page_code = 'bm'")
conn.commit()
print(f"✅ {cur.rowcount} artiste(s) réinitialisés pour le test sur la page 'bm' !")
conn.close()


