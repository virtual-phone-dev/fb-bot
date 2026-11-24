import sqlite3
from liste_artistes import PAGE_CODE, nouveaux_artistes

DB_PATH = "bm.db"

def prochain_id(cur, table, prefixe):
    """Retourne prefixe1, prefixe2... le premier ID libre."""
    n = 1
    while cur.execute(f"SELECT 1 FROM {table} WHERE id = ?", (f"{prefixe}{n}",)).fetchone():
        n += 1
    return f"{prefixe}{n}"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

try:
    with conn:
        for art in nouveaux_artistes:
            base = art["nom"].lower().strip().replace(" ", "-")

            # 1. Créer ou réutiliser l'artiste avec son ID parlant (ex: 'kmj')
            row = cur.execute(
                "SELECT id FROM artistes WHERE page_code = ? AND id = ?",
                (PAGE_CODE, base)
            ).fetchone()

            if row:
                artiste_id = row[0]
            else:
                artiste_id = base
                cur.execute("""
                    INSERT INTO artistes (id, page_code, nom, lien_fb, serieux)
                    VALUES (?, ?, ?, ?, 1)
                """, (artiste_id, PAGE_CODE, art["nom"], art["lien_fb"]))

            # 2. Ne pas ré-ajouter la même vidéo
            deja = cur.execute(
                "SELECT id FROM contenus WHERE artiste_id = ? AND fichier = ?",
                (artiste_id, art["fichier"])
            ).fetchone()
            if deja:
                print(f"⏭️ {art['nom']} : cette vidéo existe déjà ({deja[0]}), ignorée.")
                continue

            # 3. Créer kmj-ct1
            contenu_id = prochain_id(cur, "contenus", f"{artiste_id}-ct")
            cur.execute("""
                INSERT INTO contenus (id, artiste_id, fichier, nb_fois_publie)
                VALUES (?, ?, ?, 0)
            """, (contenu_id, artiste_id, art["fichier"]))

            # 4. Créer kmj-ct1-ph1 (table phrases à 3 colonnes : id, texte, nb_fois_utilisee)
            phrase_id = prochain_id(cur, "phrases", f"{contenu_id}-ph")
            cur.execute("""
                INSERT INTO phrases (id, texte, nb_fois_utilisee)
                VALUES (?, ?, 0)
            """, (phrase_id, art["phrase"]))

            print(f"✅ {art['nom']} -> ID: {artiste_id} | Contenu: {contenu_id} | Phrase: {phrase_id}")
finally:
    conn.close()

print("\n🎉 Enregistrement terminé dans bm.db !")
