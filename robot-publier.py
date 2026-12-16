import os
import time
import random
import sqlite3
import requests
from datetime import datetime
from histo import enregistrer_publication

# ======================= CONFIG MUSIQUE =======================
# 0 = Nouveaux uniquement (ancien = 0, hors revenus), limités à 30 par jour
# 1 = Anciens uniquement  (ancien = 1)
# 2 = Tout le monde       (anciens, puis revenus, puis nouveaux limités à 30)
# 3 = Revenus uniquement  (ancien = 0 et revenu = 1), sans limite
ancien = 1

DB_PATH = "bm.db"
VERSION = "v27.0"
VERIFIER_CRENEAU_06H_14H = False   # Mets True pour bloquer en dehors de 06h00 - 14h00
PAGE_A_PUBLIER = "bmbj"            # None = toutes les pages
RAFALE_NOUVEAUX = 30               # nombre maximum de nouveaux publiés par jour

# Pause aléatoire entre chaque artiste (en secondes)
PAUSE_ENTRE_POSTS_MIN = 7
PAUSE_ENTRE_POSTS_MAX = 15

# Règles pour les pages listées dans robot-publier-pages-lente.txt
FICHIER_PAGES_LENTES = "robot-publier-pages-lente.txt"
nombre_posts_lente = 10            # nombre de posts avant pause longue (tu pourras mettre 5 ou 7)
pause_lente_min = 5                # pause longue minimum (en minutes, ex: 10)
pause_lente_max = 10               # pause longue maximum (en minutes, ex: 20)
# ==============================================================


def charger_pages_lentes(chemin):
    if not os.path.isfile(chemin):
        return set()
    pages = set()
    with open(chemin, "r", encoding="utf-8-sig") as f:
        for ligne in f:
            ligne = ligne.split("#", 1)[0].strip()
            if not ligne:
                continue
            for morceau in ligne.split(","):
                code = morceau.strip().lower()
                if code:
                    pages.add(code)
    return pages


def check_response(response, etape):
    try:
        result = response.json()
    except ValueError:
        raise Exception(f"{etape} : réponse non JSON : {response.text[:500]}")
    if not response.ok or "error" in result:
        raise Exception(f"{etape} : {result}")
    return result


def publier_video(session, page_id, token, video_path, description):
    url = f"https://graph-video.facebook.com/{VERSION}/{page_id}/videos"
    file_size = os.path.getsize(video_path)

    # 1. START
    start_res = session.post(
        url,
        data={"upload_phase": "start", "file_size": file_size, "access_token": token},
        timeout=60
    )
    start_data = check_response(start_res, "START VIDEO")
    upload_session_id = start_data["upload_session_id"]
    video_id = start_data.get("video_id")
    start_offset = int(start_data["start_offset"])
    end_offset = int(start_data["end_offset"])

    # 2. TRANSFER
    with open(video_path, "rb") as video:
        while start_offset < end_offset:
            video.seek(start_offset)
            chunk = video.read(end_offset - start_offset)
            transfer_res = session.post(
                url,
                data={
                    "upload_phase": "transfer",
                    "upload_session_id": upload_session_id,
                    "start_offset": start_offset,
                    "access_token": token
                },
                files={"video_file_chunk": ("chunk.bin", chunk, "application/octet-stream")},
                timeout=600
            )
            transfer_data = check_response(transfer_res, "TRANSFER VIDEO")
            start_offset = int(transfer_data["start_offset"])
            end_offset = int(transfer_data["end_offset"])

    # 3. FINISH
    finish_res = session.post(
        url,
        data={
            "upload_phase": "finish",
            "upload_session_id": upload_session_id,
            "description": description,
            "published": "true",
            "access_token": token
        },
        timeout=120
    )
    check_response(finish_res, "FINISH VIDEO")
    return video_id


def publier_photo(session, page_id, token, image_path, description):
    url = f"https://graph.facebook.com/{VERSION}/{page_id}/photos"
    with open(image_path, "rb") as img:
        res = session.post(
            url,
            data={"caption": description, "published": "true", "access_token": token},
            files={"source": img},
            timeout=120
        )
    data = check_response(res, "PHOTO")
    return data.get("post_id") or data.get("id")


def choisir_contenu_et_phrase(cur, art_id, dernier_contenu_id, table_phrases):
    contenus = cur.execute("""
        SELECT * FROM contenus
        WHERE artiste_id = ?
    """, (art_id,)).fetchall()

    if not contenus:
        return None, None, ("aucun_contenu", None)

    valides = []
    fichier_manquant = None
    sans_phrase_id = None

    for ct in contenus:
        if not os.path.isfile(ct["fichier"]):
            fichier_manquant = ct["fichier"]
            continue
        phrases = cur.execute(f"""
            SELECT * FROM "{table_phrases}"
            WHERE id LIKE ?
            ORDER BY nb_fois_utilisee ASC
        """, (f"{ct['id']}-ph%",)).fetchall()
        if not phrases:
            sans_phrase_id = ct["id"]
            continue
        valides.append((ct, phrases))

    if not valides:
        if fichier_manquant:
            return None, None, ("fichier_introuvable", fichier_manquant)
        return None, None, ("aucune_phrase", sans_phrase_id)

    # Ne reprend JAMAIS la même vidéo que la dernière fois s'il y en a au moins une autre
    if dernier_contenu_id and len(valides) > 1:
        autres = [x for x in valides if x[0]["id"] != dernier_contenu_id]
        if autres:
            valides = autres

    # Prend aléatoirement une des vidéos les moins publiées
    min_pub = min(x[0]["nb_fois_publie"] for x in valides)
    candidats_ct = [x for x in valides if x[0]["nb_fois_publie"] == min_pub]
    ct_choisi, phrases_ct = random.choice(candidats_ct)

    # Prend aléatoirement une des phrases les moins utilisées de cette vidéo
    min_ph = min(p["nb_fois_utilisee"] for p in phrases_ct)
    candidats_ph = [p for p in phrases_ct if p["nb_fois_utilisee"] == min_ph]
    ph_choisie = random.choice(candidats_ph)

    return ct_choisi, ph_choisie, None


def lancer_robot():
    maintenant = datetime.now()
    aujourdhui = maintenant.strftime("%d-%m-%Y")

    if VERIFIER_CRENEAU_06H_14H and not (6 <= maintenant.hour < 14):
        print(f"⏸️ Hors créneau 06h00 - 14h00 (il est {maintenant.hour}h). Arrêt.")
        return

    pages_lentes = charger_pages_lentes(FICHIER_PAGES_LENTES)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Ajoute la colonne dernier_contenu_id si elle n'existe pas encore
    cols_artistes = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
    if "dernier_contenu_id" not in cols_artistes:
        cur.execute("ALTER TABLE artistes ADD COLUMN dernier_contenu_id TEXT DEFAULT ''")
        conn.commit()

    session = requests.Session()
    pages_traitees = []

    try:
        if PAGE_A_PUBLIER:
            pages = cur.execute("SELECT * FROM pages WHERE page_code = ?", (PAGE_A_PUBLIER,)).fetchall()
        else:
            pages = cur.execute("SELECT * FROM pages").fetchall()

        if not pages:
            print("⚠️ Aucune page trouvée dans la table 'pages'.")
            return

        for page in pages:
            page_code = page["page_code"]
            page_id = page["page_id"]
            token = page["access_token"]
            table_phrases = (
                page["table_phrases"].strip()
                if "table_phrases" in page.keys() and page["table_phrases"]
                else "phrases"
            )
            est_page_lente = page_code.lower() in pages_lentes

            tag_lente = " 🐢 [PAGE LENTE]" if est_page_lente else ""
            print(f"\n================ PAGE : {page['nom_page']} ({page_code}) [table: {table_phrases}]{tag_lente} ================")

            if not cur.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table_phrases,)).fetchone():
                print(f"⚠️ Table de phrases '{table_phrases}' introuvable pour '{page_code}' — page ignorée.")
                continue

            if est_page_lente:
                print(
                    f"⚙️ Règles page lente : {nombre_posts_lente} posts max par salve, "
                    f"puis pause de {pause_lente_min} à {pause_lente_max} min."
                )

            if not token or token.startswith("COLLE_") or len(token) < 50:
                print(f"⚠️ Token invalide ou manquant pour {page['nom_page']} — page ignorée.")
                continue

            pages_traitees.append(page_code)

            if ancien == 0:
                filtre_mode = "AND ancien = 0 AND COALESCE(revenu, 0) = 0"
            elif ancien == 1:
                filtre_mode = "AND ancien = 1"
            elif ancien == 2:
                filtre_mode = ""
            elif ancien == 3:
                filtre_mode = "AND ancien = 0 AND revenu = 1"
            else:
                print(f"❌ Valeur invalide : ancien = {ancien} (mets 0, 1, 2 ou 3).")
                return

            total = cur.execute(
                f"SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 {filtre_mode}",
                (page_code,)
            ).fetchone()[0]

            fait = cur.execute(
                f"SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 {filtre_mode} AND mois = ?",
                (page_code, aujourdhui)
            ).fetchone()[0]

            artistes = cur.execute(f"""
                SELECT * FROM artistes
                WHERE page_code = ?
                  AND serieux = 1
                  {filtre_mode}
                  AND (mois IS NULL OR mois != ?)
                ORDER BY ancien DESC, rowid ASC
            """, (page_code, aujourdhui)).fetchall()

            fideles_a_publier = [a for a in artistes if a["ancien"] == 1]
            revenus_a_publier = [a for a in artistes if a["ancien"] != 1 and a["revenu"] == 1]
            nouveaux_dispo = [a for a in artistes if a["ancien"] != 1 and not a["revenu"]]

            nouveaux_deja = cur.execute(
                "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 0 AND COALESCE(revenu, 0) = 0 AND mois = ?",
                (page_code, aujourdhui)
            ).fetchone()[0]
            reste = max(0, RAFALE_NOUVEAUX - nouveaux_deja)

            if len(nouveaux_dispo) > reste:
                print(f"{len(nouveaux_dispo)} nouveaux disponibles, limités à {reste} aujourd'hui (rafale de {RAFALE_NOUVEAUX}).")

            artistes = fideles_a_publier + revenus_a_publier + nouveaux_dispo[:reste]

            total = fait + len(artistes)
            print(f"📊 Progression de départ (ancien={ancien}) : [{fait}/{total}]")

            if not artistes:
                print(f"✅ Rien à publier sur cette page aujourd'hui ({aujourdhui}).")
                continue

            publies_salve = 0

            for idx, art in enumerate(artistes):
                art_id = art["id"]
                art_nom = art["nom"]
                dernier_ct = art["dernier_contenu_id"] or ""

                contenu, phrase, err = choisir_contenu_et_phrase(cur, art_id, dernier_ct, table_phrases)
                if err:
                    type_err, info = err
                    if type_err == "aucun_contenu":
                        print(f"⚠️ {art_nom} ({art_id}) : aucun contenu trouvé.")
                    elif type_err == "fichier_introuvable":
                        print(f"❌ Fichier introuvable : {info}")
                    else:
                        print(f"⚠️ {art_nom} ({info}) : aucune phrase trouvée dans '{table_phrases}'.")
                    continue

                fichier = contenu["fichier"]

                # Pause longue avant d'attaquer la salve suivante sur une page lente
                if est_page_lente and publies_salve >= nombre_posts_lente:
                    attente_sec = random.randint(pause_lente_min * 60, pause_lente_max * 60)
                    mins, secs = divmod(attente_sec, 60)
                    print(f"\n☕ Salve de {publies_salve} posts terminée sur '{page_code}'. Pause longue de {mins}m {secs:02d}s...")
                    time.sleep(attente_sec)
                    publies_salve = 0

                texte_final = phrase["texte"].replace("@", f"@{art_nom}")
                print(f"\n🚀 [{fait + 1}/{total}] Publication pour {art_nom} ({contenu['id']} / {phrase['id']})...")

                try:
                    ext = os.path.splitext(fichier)[1].lower()
                    if ext in [".mp4", ".mov", ".avi", ".mkv"]:
                        post_id = publier_video(session, page_id, token, fichier, texte_final)
                    else:
                        post_id = publier_photo(session, page_id, token, fichier, texte_final)

                    cur.execute(
                        "UPDATE artistes SET mois = ?, revenu = 0, dernier_contenu_id = ? WHERE id = ?",
                        (aujourdhui, contenu["id"], art_id),
                    )
                    cur.execute("UPDATE contenus SET nb_fois_publie = nb_fois_publie + 1 WHERE id = ?", (contenu["id"],))
                    cur.execute(
                        f'UPDATE "{table_phrases}" SET nb_fois_utilisee = nb_fois_utilisee + 1 WHERE id = ?',
                        (phrase["id"],),
                    )
                    conn.commit()

                    # 👉 C'est bien ICI qu'il doit être appelé (après chaque publication réussie) :
                    enregistrer_publication(art_id, art_nom, page_code, aujourdhui, contenu["id"])

                    fait += 1
                    publies_salve += 1

                    print(f"[{fait}/{total}]")
                    print(f"✅ SUCCÈS ! Publié sur Facebook (ID : {post_id}) — marqué fait pour le {aujourdhui}")

                    if idx < len(artistes) - 1 and not (est_page_lente and publies_salve >= nombre_posts_lente):
                        pause_sec = random.randint(PAUSE_ENTRE_POSTS_MIN, PAUSE_ENTRE_POSTS_MAX)
                        print(f"⏳ Pause aléatoire de {pause_sec}s avant le prochain artiste...")
                        time.sleep(pause_sec)

                except Exception as e:
                    print(f"❌ [{fait + 1}/{total}] Erreur lors de la publication de {art_nom} : {e}")

                    if "'code': 368" in str(e) or "1390008" in str(e):
                        print("🛑 Facebook a bloqué temporairement la page (spam). Arrêt du robot. Réessaie plus tard.")
                        raise SystemExit

    finally:
        session.close()
        conn.close()
        if PAGE_A_PUBLIER:
            cible_str = f" sur {PAGE_A_PUBLIER}"
        elif pages_traitees:
            cible_str = f" sur {', '.join(pages_traitees)}"
        else:
            cible_str = ""
        print(f"\n🏁 Cycle de publication terminé{cible_str} ")


if __name__ == "__main__":
    lancer_robot()