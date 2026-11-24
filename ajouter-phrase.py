import sqlite3

DB_PATH = "bm.db"

phrases_a_ajouter = [
    {
        "fichier": r"C:\autres logiciels\blue music\nouveaux\nica.mp4",
        "texte": "L'artiste @ tres jolie avec des jolies seins. Donnez la ses j'aimes"
    },
    {
        "fichier": r"C:\autres logiciels\blue music\nouveaux\loshaf.mp4",
        "texte": "Une femme attirante bouge ses jolies fesses devant l'artiste @. Mettez les j'aimes pour elle"
    }
]

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

for item in phrases_a_ajouter:
    # 1. Trouver le contenu qui correspond à ce fichier vidéo
    contenu = cur.execute(
        "SELECT id FROM contenus WHERE fichier = ?",
        (item["fichier"],)
    ).fetchone()

    if not contenu:
        print(f"⚠️ Contenu introuvable dans la base pour : {item['fichier']}")
        continue

    contenu_id = contenu[0]

    # 2. Calculer le numéro suivant (ex: nica-ct1-ph1, nica-ct1-ph2...)
    nb_ph = cur.execute(
        "SELECT COUNT(*) FROM phrases WHERE contenu_id = ?",
        (contenu_id,)
    ).fetchone()[0]

    phrase_id = f"{contenu_id}-ph{nb_ph + 1}"

    # 3. Insérer la phrase exacte
    cur.execute(
        "INSERT INTO phrases (id, contenu_id, texte, nb_fois_utilisee) VALUES (?, ?, ?, 0)",
        (phrase_id, contenu_id, item["texte"])
    )
    print(f"✅ Phrase ajoutée : {phrase_id} -> {item['texte']}")

conn.commit()
conn.close()
