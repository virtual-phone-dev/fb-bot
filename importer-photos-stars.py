import os
import re
import sqlite3

DB_PATH = "bm.db"
DOSSIER_STARS = r"C:\autres logiciels\blue music\photo stars"

EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")


def normaliser(texte):
    return (texte or "").lower().strip().replace("_", "-").replace(" ", "-")


conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()


# Tous les artistes, quelle que soit leur page
artistes = []
for art_id, art_nom, art_surnom, art_page in cur.execute(
    "SELECT id, nom, surnom, page_code FROM artistes"
).fetchall():
    artistes.append({
        "id": art_id,
        "nom": art_nom,
        "page": art_page,
        "cles": {k for k in (normaliser(art_id), normaliser(art_nom), normaliser(art_surnom)) if k},
    })

if not os.path.isdir(DOSSIER_STARS):
    print(f"❌ Dossier introuvable : {DOSSIER_STARS}")
else:
    ajoutees = 0
    for nom_fichier in sorted(os.listdir(DOSSIER_STARS)):
        if not nom_fichier.lower().endswith(EXTENSIONS):
            continue

        chemin_complet = os.path.join(DOSSIER_STARS, nom_fichier)

        # Fichier déjà enregistré ?
        if cur.execute("SELECT 1 FROM photos_stars WHERE fichier = ?", (chemin_complet,)).fetchone():
            continue

        # "adriano1.jpg" -> "adriano"
        base_nom, _ = os.path.splitext(nom_fichier)
        base = normaliser(re.sub(r"[\s_-]*\d+$", "", base_nom.lower().strip()))

        # 1) Correspondance exacte (id, nom ou surnom)
        trouves = [a for a in artistes if base in a["cles"]]

      

        if not trouves:
            print(f"⚠️ Aucun artiste trouvé pour : '{nom_fichier}' (cherché : '{base}') -> ajoute son surnom dans ajouter-surnom.py : \"nom complet\": \"{base}\"")
            continue

        if len(trouves) > 1:
            noms = ", ".join(f"{a['nom']} [{a['page']}]" for a in trouves)
            print(f"⚠️ '{nom_fichier}' correspond à plusieurs artistes : {noms}. Non ajoutée.")
            continue

        art = trouves[0]
        cur.execute(
            "INSERT INTO photos_stars (artiste_id, fichier, nb_fois_utilisee) VALUES (?, ?, 0)",
            (art["id"], chemin_complet),
        )
        ajoutees += 1
        print(f"✅ Photo ajoutée : {nom_fichier} -> {art['nom']} ({art['id']}) [{art['page']}]")

    conn.commit()
    print(f"\n🎉 {ajoutees} nouvelle(s) photo(s) enregistrée(s) dans 'photos_stars' !")

    # Bilan : fidèles (serieux = 1 ET ancien = 1) sans photo, toutes pages confondues
    sans_photo = cur.execute("""
        SELECT page_code, id, nom, surnom
        FROM artistes
        WHERE serieux = 1
          AND ancien = 1
          AND id NOT IN (SELECT DISTINCT artiste_id FROM photos_stars)
        ORDER BY page_code ASC, nom ASC
    """).fetchall()

    if sans_photo:
        print(f"\n📋 {len(sans_photo)} fidèle(s) n'ont pas encore de photo :")
        for page, art_id, nom, surnom in sans_photo:
            print(f"   - [{page}] {nom} (id: {art_id} | surnom: {surnom})")
    else:
        print("\n🏆 Tous les fidèles ont au moins une photo enregistrée !")

conn.close()