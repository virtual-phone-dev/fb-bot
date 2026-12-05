import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

# 1. Créer la colonne surnom si elle n'existe pas encore (c[1] est le nom de la colonne)
cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
if "surnom" not in cols:
    cur.execute("ALTER TABLE artistes ADD COLUMN surnom TEXT DEFAULT ''")

# 2. Mettre le nom comme surnom par défaut pour ceux qui n'en ont pas encore
cur.execute("UPDATE artistes SET surnom = nom WHERE surnom IS NULL OR surnom = ''")

# 3. Mettre à jour tes surnoms personnalisés (cherche par id OU par nom)
surnoms_connus = {
    "mc christmas": "christmas",
    "mg darwin": "darwin",
}
for cle, sur in surnoms_connus.items():
    cle_id = cle.lower().strip().replace(" ", "-")
    cur.execute("""
        UPDATE artistes
        SET surnom = ?
        WHERE LOWER(id) = ? OR LOWER(nom) = ?
    """, (sur, cle_id, cle.lower().strip()))
    if cur.rowcount == 0:
        print(f"⚠️ Artiste '{cle}' introuvable dans artistes.")
    else:
        print(f"✅ Surnom mis à jour : {cle} -> '{sur}'")

conn.commit()
conn.close()
