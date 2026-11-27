import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
if "femme" not in cols:
    cur.execute("ALTER TABLE artistes ADD COLUMN femme INTEGER DEFAULT 0")
    print("✅ Colonne 'femme' ajoutée (0 par défaut) !")
else:
    print("ℹ️ La colonne 'femme' existe déjà.")

# Mets ici la liste des IDs ou noms de tes artistes femmes (ou modifie directement dans DB Browser)
femmes_connues = ["nica", "mirah", "sayra"]
for f in femmes_connues:
    cur.execute("UPDATE artistes SET femme = 1 WHERE LOWER(id) = ? OR LOWER(nom) = ?", (f.lower(), f.lower()))

conn.commit()
conn.close()
print("✅ Artistes femmes mises à jour (femme = 1) !")
