import os
import time
import random
import sqlite3
import requests
from datetime import datetime

# Enregistrement de l'historique dans histo.db
try:
    from histo import enregistrer_aime_ta_star
except ImportError:
    enregistrer_aime_ta_star = None

DB_PATH = "bm.db"
VERSION = "v27.0"
PAGE_CODE = "bmfr"           # Code de la page cible (ex: "bm", "hfr", "bmcg"...)
PAUSE_ENTRE_POSTS = 15       # Pause de sécurité entre deux posts Aime ta star


def check_response(response, etape):
    try:
        result = response.json()
    except ValueError:
        raise Exception(f"{etape} : réponse non JSON : {response.text[:500]}")
    if not response.ok or "error" in result:
        raise Exception(f"{etape} : {result}")
    return result


def publier_multi_photos(session, page_id, token, liste_photos, legende):
    """
    1. Upload chaque photo avec published='false' pour obtenir son ID.
    2. Publie le post unique contenant toutes les photos attachées + la légende.
    """
    attached_media = []
    url_photos = f"https://graph.facebook.com/{VERSION}/{page_id}/photos"

    for i, chemin in enumerate(liste_photos, start=1):
        with open(chemin, "rb") as img:
            res = session.post(
                url_photos,
                data={"published": "false", "access_token": token},
                files={"source": img},
                timeout=120
            )
        data = check_response(res, f"UPLOAD PHOTO {i}")
        media_id = data["id"]
        attached_media.append((f"attached_media[{i-1}]", f'{{"media_fbid":"{media_id}"}}'))

    url_feed = f"https://graph.facebook.com/{VERSION}/{page_id}/feed"
    payload = [
        ("message", legende),
        ("access_token", token)
    ] + attached_media

    res_feed = session.post(url_feed, data=payload, timeout=120)
    data_feed = check_response(res_feed, "PUBLICATION CARROUSEL")
    return data_feed.get("id")


def calculer_tailles_groupes(n, max_taille=10, min_taille=5):
    """
    Calcule les tailles exactes de chaque post :
    - 29 -> [10, 10, 9]
    - 22 -> [10, 7, 5]
    """
    if n <= max_taille:
        return [n]
    nb_blocs = (n + max_taille - 1) // max_taille
    reste = n % max_taille
    if 0 < reste < min_taille and nb_blocs >= 2:
        tailles = [max_taille] * (nb_blocs - 2)
        deux_derniers_total = n - sum(tailles)
        tailles.append(deux_derniers_total - min_taille)
        tailles.append(min_taille)
        return tailles
    return [min(max_taille, n - i) for i in range(0, n, max_taille)]


def construire_groupes_hommes_puis_femmes(hommes, femmes):
    """
    Place les hommes en premier, et regroupe toutes les femmes dans les derniers posts.
    Ex (22 artistes =) :
    - 2 femmes -> [10H] | [7H] | [3H + 2F]
    - 7 femmes -> [10H] | [5H + 2F] | [5F]
    """
    total = len(hommes) + len(femmes)
    tailles = calculer_tailles_groupes(total, max_taille=10, min_taille=5)

    # Liste ordonnée : tous les hommes d'abord, puis toutes les femmes à la fin
    ordre_global = list(hommes) + list(femmes)

    groupes = []
    index = 0
    for t in tailles:
        groupes.append(ordre_global[index:index + t])
        index += t
    return groupes


def lancer_aime_ta_star():
    maintenant = datetime.now()
    aujourdhui = maintenant.strftime("%d-%m-%Y")

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Ajoute la colonne derniere_photo_id dans artistes si elle n'existe pas encore
    cols_artistes = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
    if "derniere_photo_id" not in cols_artistes:
        cur.execute("ALTER TABLE artistes ADD COLUMN derniere_photo_id TEXT DEFAULT ''")
        conn.commit()

    session = requests.Session()

    try:
        page = cur.execute("SELECT * FROM pages WHERE page_code = ?", (PAGE_CODE,)).fetchone()
        if not page:
            print(f"❌ Page '{PAGE_CODE}' introuvable dans la table 'pages'.")
            return

        page_id = page["page_id"]
        token = page["access_token"]
        if not token or token.startswith("COLLE_") or len(token) < 50:
            print(f"⚠️ Token invalide pour {page['nom_page']}.")
            return

        # 1. Récupérer les anciens fidèles (serieux = 1 et ancien = 1) dans un ordre varié
        artistes = cur.execute("""
            SELECT * FROM artistes
            WHERE page_code = ? AND serieux = 1 AND ancien = 1
            ORDER BY RANDOM()
        """, (PAGE_CODE,)).fetchall()

        hommes = []
        femmes = []

        for art in artistes:
            photos = cur.execute("""
                SELECT * FROM photos_stars
                WHERE artiste_id = ?
            """, (art["id"],)).fetchall()

            photos_valides = [p for p in photos if p["fichier"] and os.path.isfile(p["fichier"])]

            if photos_valides:
                derniere_photo = str(art["derniere_photo_id"] or "")

                # 🚫 Exclut formellement la photo d'hier si l'artiste en a au moins 2 valides
                if derniere_photo and len(photos_valides) > 1:
                    autres = [p for p in photos_valides if str(p["id"]) != derniere_photo]
                    if autres:
                        photos_valides = autres

                # 🎲 Sélection très aléatoire parmi les photos les moins utilisées restantes
                min_use = min(p["nb_fois_utilisee"] for p in photos_valides)
                candidats = [p for p in photos_valides if p["nb_fois_utilisee"] == min_use]
                photo = random.choice(candidats)

                item = {
                    "artiste_id": art["id"],
                    "artiste_nom": art["nom"],
                    "photo_id": photo["id"],
                    "fichier": photo["fichier"],
                    "femme": art["femme"] or 0
                }
                if item["femme"] == 1:
                    femmes.append(item)
                else:
                    hommes.append(item)

        total_selection = len(hommes) + len(femmes)
        if total_selection < 2:
            print(f"⚠️ Pas assez de photos dans 'photos_stars' ({total_selection} trouvée(s)).")
            return

        # 2. Construire les groupes (hommes d'abord, femmes regroupées à la fin)
        groupes = construire_groupes_hommes_puis_femmes(hommes, femmes)
        tailles = [len(g) for g in groupes]
        print(f"🏆 {total_selection} artistes ({len(hommes)}H, {len(femmes)}F) -> {len(groupes)} post(s) {tailles} sur {page['nom_page']} !")

        for idx, groupe in enumerate(groupes, start=1):
            # Mettre les femmes en premier dans le post (photos 1, 2... + noms en haut de la légende)
            groupe = sorted(groupe, key=lambda item: item["femme"], reverse=True)

            tags = [f"@{item['artiste_nom']}" for item in groupe]
            lignes_tags = [
                " 🎶 ".join(tags[i:i + 5]) + " 🎶"
                for i in range(0, len(tags), 5)
            ]
            legende = "Aime ta star ❤️❤️❤️\n\n" + "\n".join(lignes_tags)

            fichiers = [item["fichier"] for item in groupe]
            nb_f = sum(1 for item in groupe if item["femme"] == 1)
            nb_h = len(groupe) - nb_f
            print(f"\n🚀 [{idx}/{len(groupes)}] Publication Aime ta star ({nb_h}H, {nb_f}F)...")
            print(legende)

            try:
                post_id = publier_multi_photos(session, page_id, token, fichiers, legende)

                for item in groupe:
                    cur.execute(
                        "UPDATE photos_stars SET nb_fois_utilisee = nb_fois_utilisee + 1 WHERE id = ?",
                        (item["photo_id"],)
                    )
                    # Enregistre l'ID de la photo pour ne JAMAIS la republier demain
                    cur.execute(
                        "UPDATE artistes SET derniere_photo_id = ? WHERE id = ?",
                        (str(item["photo_id"]), item["artiste_id"])
                    )
                conn.commit()

                # Enregistrement dans histo.db (1 post carrousel + la liste de ses participants)
                if enregistrer_aime_ta_star:
                    participants = [(it["artiste_id"], it["artiste_nom"]) for it in groupe]
                    enregistrer_aime_ta_star(PAGE_CODE, aujourdhui, 1, participants)

                print(f"✅ SUCCÈS ! Post Aime ta star publié (ID : {post_id})")
                if idx < len(groupes):
                    print(f"⏳ Pause de {PAUSE_ENTRE_POSTS}s avant le groupe suivant...")
                    time.sleep(PAUSE_ENTRE_POSTS)

            except Exception as e:
                print(f"❌ Erreur sur le groupe {idx} : {e}")
                if "'code': 368" in str(e) or "1390008" in str(e):
                    print("🛑 Limite temporaire Facebook (code 368). Arrêt.")
                    break

    finally:
        session.close()
        conn.close()
        print(f"\n🏁 Cycle Aime ta star terminé sur {PAGE_CODE} !")


if __name__ == "__main__":
    lancer_aime_ta_star()