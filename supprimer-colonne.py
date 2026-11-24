import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

# 1. Sauvegarder les phrases déjà enregistrées
anciennes = cur.execute("SELECT id, texte, nb_fois_utilisee FROM phrases").fetchall()

# 2. Recréer la table phrases à 3 colonnes (sans contenu_id ni FOREIGN KEY)
cur.execute("DROP TABLE phrases")
cur.execute("""
CREATE TABLE phrases (
    id TEXT PRIMARY KEY,
    texte TEXT NOT NULL,
    nb_fois_utilisee INTEGER DEFAULT 0
)
""")

# 3. Réinsérer tes phrases intactes
cur.executemany(
    "INSERT INTO phrases (id, texte, nb_fois_utilisee) VALUES (?, ?, ?)",
    anciennes
)

conn.commit()
conn.close()
print("✅ Colonne contenu_id supprimée proprement (table phrases à 3 colonnes prête) !")
