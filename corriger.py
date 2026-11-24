import sqlite3
conn = sqlite3.connect("bm.db")
cur = conn.cursor()
cur.execute("DELETE FROM phrases WHERE id IN (SELECT id || '-ph1' FROM contenus WHERE fichier = '')")
cur.execute("DELETE FROM contenus WHERE fichier = ''")
conn.commit()
conn.close()
print("✅ Lignes vides nettoyées !")
