import sqlite3
import unicodedata

DB_PATH = "bm.db"
FICHIER_EXCLUS = "pas_serieux.txt"
PAGE_CODE = "bm"  # Mets None si tu veux chercher sur toutes les pages à la fois

def nettoyer_texte(texte):
    # Convertit les polices stylisées (ex: 𝐇𝐄𝐑𝐌𝐀𝐍𝐃𝐎 -> hermando) en texte normal
    normal = unicodedata.normalize("NFKC", texte).lower().strip()
    return normal

with open(FICHIER_EXCLUS, "r", encoding="utf-8") as f:
    lignes = [l.strip() for l in f.readlines() if l.strip()]

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

total_exclus = 0
deja_faits = set()

for ligne in lignes:
    if ligne.startswith("http"):
        # Cherche aussi par lien_fb au cas où le nom aurait changé
        if PAGE_CODE:
            cur.execute("SELECT id, nom, serieux FROM artistes WHERE page_code = ? AND lien_fb = ?", (PAGE_CODE, ligne))
        else:
            cur.execute("SELECT id, nom, serieux FROM artistes WHERE lien_fb = ?", (ligne,))
    else:
        propre = nettoyer_texte(ligne)
        slug = propre.replace(" ", "-")
        if PAGE_CODE:
            cur.execute("""
                SELECT id, nom, serieux FROM artistes
                WHERE page_code = ? AND (LOWER(id) = ? OR LOWER(nom) = ? OR LOWER(id) LIKE ?)
            """, (PAGE_CODE, slug, propre, f"{slug}%"))
        else:
            cur.execute("""
                SELECT id, nom, serieux FROM artistes
                WHERE LOWER(id) = ? OR LOWER(nom) = ? OR LOWER(id) LIKE ?
            """, (slug, propre, f"{slug}%"))

    resultats = cur.fetchall()

    if not resultats:
        if not ligne.startswith("http"):
            print(f"⚠️ Introuvable dans la base : '{ligne}'")
        continue

    for art_id, art_nom, statut_actuel in resultats:
        if art_id in deja_faits:
            continue
        deja_faits.add(art_id)

        if statut_actuel == 0:
            print(f"ℹ️ {art_nom} ({art_id}) était déjà à serieux = 0.")
        else:
            cur.execute("UPDATE artistes SET serieux = 0 WHERE id = ?", (art_id,))
            total_exclus += 1
            print(f"🚫 Exclu : {art_nom} ({art_id}) -> serieux = 0")

conn.commit()
conn.close()
print(f"\n🎉 Terminé : {total_exclus} artiste(s) passé(s) à serieux = 0 dans bm.db !")
