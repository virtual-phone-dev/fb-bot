import os
import re
import sqlite3

DB_PATH = "bm.db"
DOSSIER_STARS = r"C:\autres logiciels\blue music\photo stars"
PAGE_CODE = "bm"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

artistes = cur.execute(
    "SELECT id, nom, surnom FROM artistes WHERE page_code = ?",
    (PAGE_CODE,)
).fetchall()

if not os.path.isdir(DOSSIER_STARS):
    print(f"❌ Dossier introuvable : {DOSSIER_STARS}")
else:
    ajoutees = 0
    for nom_fichier in os.listdir(DOSSIER_STARS):
        if not nom_fichier.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            continue

        chemin_complet = os.path.join(DOSSIER_STARS, nom_fichier)

        # Vérifier si ce fichier précis est déjà dans photos_stars
        deja = cur.execute("SELECT 1 FROM photos_stars WHERE fichier = ?", (chemin_complet,)).fetchone()
        if deja:
            continue

        # Retrouver l'artiste (ex: "adriano1.jpg" -> "adriano")
        base_nom, _ = os.path.splitext(nom_fichier)
        base_nom = base_nom.lower().strip()
        base_sans_chiffre = re.sub(r"[\s_-]*\d+$", "", base_nom).replace("_", "-").replace(" ", "-")

        artiste_trouver = None
        for art_id, art_nom, art_surnom in artistes:
            surnom_clean = (art_surnom or "").lower().strip().replace("_", "-").replace(" ", "-")
            nom_clean = (art_nom or "").lower().strip().replace("_", "-").replace(" ", "-")
            if (
                art_id.lower() == base_sans_chiffre
                or nom_clean == base_sans_chiffre
                or (surnom_clean and surnom_clean == base_sans_chiffre)
            ):
                artiste_trouver = (art_id, art_nom)
                break

        if not artiste_trouver:
            print(f"⚠️ Aucun artiste trouvé dans bm.db pour : '{nom_fichier}' (cherché : '{base_sans_chiffre}')")
            continue

        art_id_trouver, art_nom_trouver = artiste_trouver
        cur.execute(
            "INSERT INTO photos_stars (artiste_id, fichier, nb_fois_utilisee) VALUES (?, ?, 0)",
            (art_id_trouver, chemin_complet)
        )
        ajoutees += 1
        print(f"✅ Photo ajoutée : {nom_fichier} -> {art_nom_trouver} ({art_id_trouver})")

    conn.commit()
    print(f"\n🎉 {ajoutees} nouvelle(s) photo(s) enregistrée(s) dans 'photos_stars' !")

    # Bilan : signaler uniquement les anciens fidèles (serieux = 1 ET ancien = 1) sans photo
    sans_photo = cur.execute("""
        SELECT id, nom, surnom
        FROM artistes
        WHERE page_code = ?
          AND serieux = 1
          AND ancien = 1
          AND id NOT IN (SELECT DISTINCT artiste_id FROM photos_stars)
        ORDER BY nom ASC
    """, (PAGE_CODE,)).fetchall()

    if sans_photo:
        print(f"\n📋 {len(sans_photo)} ancien(s) artiste(s) fidèle(s) n'ont pas encore de photo :")
        for art_id, nom, surnom in sans_photo:
            print(f"   - {nom} (id: {art_id} | surnom: {surnom})")
    else:
        print("\n🏆 Tous les anciens artistes fidèles ont au moins une photo enregistrée !")


conn.close()
