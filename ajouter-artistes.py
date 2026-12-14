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

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols
a_ecriture = "ecriture" in cols

cols_contenus = [c[1] for c in cur.execute("PRAGMA table_info(contenus)").fetchall()]
if "lien_contenu" not in cols_contenus:
    cur.execute("ALTER TABLE contenus ADD COLUMN lien_contenu TEXT DEFAULT ''")
    cols_contenus.append("lien_contenu")
    print("🧱 Colonne 'lien_contenu' ajoutée à la table contenus.\n")

if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (PAGE_CODE,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{PAGE_CODE}' n'existe pas. Lance d'abord ajouter-page.py.")


nb_enregistres = 0


for art in nouveaux_artistes:
    nom = art["nom"].strip()
    ecriture = art.get("ecriture", "0").strip() or "0"
    lien_fb = art.get("lien_fb", "").strip()
    fichier = art["fichier"].strip()
    lien_contenu = art.get("lien_contenu", "").strip()
    nom_fichier = os.path.basename(fichier)
    artiste_id = nettoyer_id(nom)

    if a_surnom:
        existant = cur.execute("""
            SELECT id, page_code, COALESCE(lien_fb, '') FROM artistes
            WHERE LOWER(id) = ? OR LOWER(nom) = ? OR LOWER(surnom) = ?
        """, (artiste_id, nom.lower(), nom.lower())).fetchone()
    else:
        existant = cur.execute("""
            SELECT id, page_code, COALESCE(lien_fb, '') FROM artistes
            WHERE LOWER(id) = ? OR LOWER(nom) = ?
        """, (artiste_id, nom.lower())).fetchone()

    if existant:
        artiste_id = existant[0]
        if existant[1] != PAGE_CODE:
            print(f"⚠️ {nom} est déjà sur la page '{existant[1]}' (pas '{PAGE_CODE}') : contenu ajouté à cet artiste, il reste sur '{existant[1]}'.")
        if a_ecriture and ecriture != "0":
            cur.execute("UPDATE artistes SET ecriture = ? WHERE id = ?", (ecriture, artiste_id))
        if lien_fb and not existant[2].strip():
            cur.execute("UPDATE artistes SET lien_fb = ? WHERE id = ?", (lien_fb, artiste_id))
    else:
        if a_surnom and a_ecriture:
            cur.execute("""
                INSERT INTO artistes (id, page_code, nom, lien_fb, serieux, ancien, surnom, ecriture)
                VALUES (?, ?, ?, ?, 1, 0, ?, ?)
            """, (artiste_id, PAGE_CODE, nom, lien_fb, nom, ecriture))
        elif a_ecriture:
            cur.execute("""
                INSERT INTO artistes (id, page_code, nom, lien_fb, serieux, ancien, ecriture)
                VALUES (?, ?, ?, ?, 1, 0, ?)
            """, (artiste_id, PAGE_CODE, nom, lien_fb, ecriture))
        elif a_surnom:
            cur.execute("""
                INSERT INTO artistes (id, page_code, nom, lien_fb, serieux, ancien, surnom)
                VALUES (?, ?, ?, ?, 1, 0, ?)
            """, (artiste_id, PAGE_CODE, nom, lien_fb, nom))
        else:
            cur.execute("""
                INSERT INTO artistes (id, page_code, nom, lien_fb, serieux, ancien)
                VALUES (?, ?, ?, ?, 1, 0)
            """, (artiste_id, PAGE_CODE, nom, lien_fb))

    video_deja = cur.execute("""
        SELECT id, COALESCE(lien_contenu, '') FROM contenus
        WHERE artiste_id = ? AND fichier = ?
    """, (artiste_id, fichier)).fetchone()

    lien_mis_a_jour = False
    if video_deja:
        contenu_id, lien_bd = video_deja
        nouvelle_video = False
        if lien_contenu and not lien_bd.strip():
            cur.execute("UPDATE contenus SET lien_contenu = ? WHERE id = ?", (lien_contenu, contenu_id))
            lien_mis_a_jour = True
    else:
        nb_ct = cur.execute("SELECT COUNT(*) FROM contenus WHERE artiste_id = ?", (artiste_id,)).fetchone()[0]

        n = nb_ct + 1
        while cur.execute("SELECT 1 FROM contenus WHERE id = ?", (f"{artiste_id}-ct{n}",)).fetchone():
            n += 1
        contenu_id = f"{artiste_id}-ct{n}"

        cur.execute("""
            INSERT INTO contenus (id, artiste_id, fichier, nb_fois_publie, lien_contenu)
            VALUES (?, ?, ?, 0, ?)
        """, (contenu_id, artiste_id, fichier, lien_contenu))
        nouvelle_video = True

    liste_phrases = art.get("phrases") or ([art["phrase"]] if art.get("phrase") else [])
    nb_ph_existantes = cur.execute("SELECT COUNT(*) FROM phrases WHERE id LIKE ?", (f"{contenu_id}-ph%",)).fetchone()[0]

    ajoutees_ph = 0
    for texte_ph in liste_phrases:
        ph_deja = cur.execute("""
            SELECT 1 FROM phrases WHERE id LIKE ? AND texte = ?
        """, (f"{contenu_id}-ph%", texte_ph)).fetchone()

        if ph_deja:
            continue

        n = nb_ph_existantes + 1
        while cur.execute("SELECT 1 FROM phrases WHERE id = ?", (f"{contenu_id}-ph{n}",)).fetchone():
            n += 1
        phrase_id = f"{contenu_id}-ph{n}"
        nb_ph_existantes += 1

        cur.execute("""
            INSERT INTO phrases (id, texte, nb_fois_utilisee)
            VALUES (?, ?, 0)
        """, (phrase_id, texte_ph))
        ajoutees_ph += 1

    total_contenus = cur.execute("""
        SELECT COUNT(*) FROM contenus WHERE artiste_id = ?
    """, (artiste_id,)).fetchone()[0]

    tag_lien = " | 🔗 lien_contenu ok" if lien_contenu else ""

    if nouvelle_video:
        nb_enregistres += 1
        print(f"✅ {nom} (écriture: {ecriture}) -> Contenu: {contenu_id} ({nom_fichier}{tag_lien}) | {ajoutees_ph} phrase(s) ajoutée(s) | Total en BD : {total_contenus} contenu(s)")
    elif ajoutees_ph > 0 or lien_mis_a_jour:
        nb_enregistres += 1
        details = []
        if ajoutees_ph > 0:
            details.append(f"{ajoutees_ph} nouvelle(s) phrase(s)")
        if lien_mis_a_jour:
            details.append("lien_contenu ajouté")
        print(f"➕ {nom} ({contenu_id} / {nom_fichier}) : {', '.join(details)} | Total en BD : {total_contenus} contenu(s)")
    else:
        print(f"⏭️ {nom} ({contenu_id} / {nom_fichier}) : déjà enregistré | Total en BD : {total_contenus} contenu(s)")


conn.commit()
conn.close()
print(f"\n🎉 {nb_enregistres} artiste(s) enregistré(s) pour {PAGE_CODE} !")
