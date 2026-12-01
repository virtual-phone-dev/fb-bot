import os
import re
import sqlite3
from liste_artistes import PAGE_CODE, nouveaux_artistes

DB_PATH = "bm.db"

def nettoyer_id(texte):
    texte = texte.lower().strip()
    texte = re.sub(r"\s+", "-", texte)
    return texte

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

# Vérifier si la colonne 'surnom' existe dans 'artistes'
cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols

for art in nouveaux_artistes:
    nom = art["nom"].strip()
    lien_fb = art.get("lien_fb", "").strip()
    fichier = art["fichier"].strip()
    artiste_id = nettoyer_id(nom)

    # 1. Vérifier si l'artiste existe déjà sur cette page (par id, nom ou surnom)
    if a_surnom:
        existant = cur.execute("""
            SELECT id FROM artistes
            WHERE page_code = ?
              AND (LOWER(id) = ? OR LOWER(nom) = ? OR LOWER(surnom) = ?)
        """, (PAGE_CODE, artiste_id, nom.lower(), nom.lower())).fetchone()
    else:
        existant = cur.execute("""
            SELECT id FROM artistes
            WHERE page_code = ?
              AND (LOWER(id) = ? OR LOWER(nom) = ?)
        """, (PAGE_CODE, artiste_id, nom.lower())).fetchone()

    if existant:
        artiste_id = existant[0]
    else:
        if a_surnom:
            cur.execute("""
                INSERT INTO artistes (id, page_code, nom, lien_fb, serieux, ancien, surnom)
                VALUES (?, ?, ?, ?, 1, 0, ?)
            """, (artiste_id, PAGE_CODE, nom, lien_fb, nom))
        else:
            cur.execute("""
                INSERT INTO artistes (id, page_code, nom, lien_fb, serieux, ancien)
                VALUES (?, ?, ?, ?, 1, 0)
            """, (artiste_id, PAGE_CODE, nom, lien_fb))

    # 2. Vérifier si cette vidéo précise est déjà enregistrée pour cet artiste
    video_deja = cur.execute("""
        SELECT id FROM contenus
        WHERE artiste_id = ? AND fichier = ?
    """, (artiste_id, fichier)).fetchone()

    if video_deja:
        contenu_id = video_deja[0]
        nouvelle_video = False
    else:
        nb_ct = cur.execute("""
            SELECT COUNT(*) FROM contenus WHERE artiste_id = ?
        """, (artiste_id,)).fetchone()[0]
        contenu_id = f"{artiste_id}-ct{nb_ct + 1}"

        cur.execute("""
            INSERT INTO contenus (id, artiste_id, fichier, nb_fois_publie)
            VALUES (?, ?, ?, 0)
        """, (contenu_id, artiste_id, fichier))
        nouvelle_video = True

    # 3. Ajouter les phrases associées qui n'existent pas encore pour ce contenu
    liste_phrases = art.get("phrases") or ([art["phrase"]] if art.get("phrase") else [])
    nb_ph_existantes = cur.execute("""
        SELECT COUNT(*) FROM phrases WHERE id LIKE ?
    """, (f"{contenu_id}-ph%",)).fetchone()[0]

    ajoutees_ph = 0
    for texte_ph in liste_phrases:
        ph_deja = cur.execute("""
            SELECT 1 FROM phrases WHERE id LIKE ? AND texte = ?
        """, (f"{contenu_id}-ph%", texte_ph)).fetchone()

        if ph_deja:
            continue

        nb_ph_existantes += 1
        phrase_id = f"{contenu_id}-ph{nb_ph_existantes}"
        cur.execute("""
            INSERT INTO phrases (id, texte, nb_fois_utilisee)
            VALUES (?, ?, 0)
        """, (phrase_id, texte_ph))
        ajoutees_ph += 1

    if nouvelle_video:
        print(f"✅ {nom} -> ID: {artiste_id} | Contenu: {contenu_id} | {ajoutees_ph} phrase(s) ajoutée(s)")
    elif ajoutees_ph > 0:
        print(f"➕ {nom} ({contenu_id}) : vidéo déjà présente, {ajoutees_ph} nouvelle(s) phrase(s) ajoutée(s) !")
    else:
        print(f"⏭️ {nom} ({contenu_id}) : vidéo et phrases déjà enregistrées, ignorée.")

conn.commit()
conn.close()
print("\n🎉 Enregistrement terminé dans bm.db !")
