
import os
import time
import sqlite3
import requests
from datetime import datetime

import importlib.util
spec = importlib.util.spec_from_file_location("config_musique", "robot-publier-config-musique.py")
config_musique = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config_musique)
ancien = config_musique.ancien


DB_PATH = "bm.db"
VERSION = "v27.0"
PAUSE_ENTRE_POSTS = 45        # Secondes de pause entre chaque artiste
VERIFIER_CRENEAU_06H_14H = False # Mets True pour bloquer en dehors de 06h00 - 14h00
PAGE_A_PUBLIER = "bmcg"   # None = toutes les pages
RAFALE_NOUVEAUX = 30    # nombre maximum de nouveaux publiés par jour


def check_response(response, etape):
    try:
        result = response.json()
    except ValueError:
        raise Exception(f"{etape} : réponse non JSON : {response.text[:500]}")
    if not response.ok or "error" in result:
        raise Exception(f"{etape} : {result}")
    return result

def publier_video(session, page_id, token, video_path, description):
    url = f"https://graph-video.facebook.com/{VERSION}/{page_id}/videos"   # CORRIGÉ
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
    url = f"https://graph.facebook.com/{VERSION}/{page_id}/photos"   # CORRIGÉ
    with open(image_path, "rb") as img:
        res = session.post(
            url,
            data={"caption": description, "published": "true", "access_token": token},
            files={"source": img},
            timeout=120
        )
    data = check_response(res, "PHOTO")
    return data.get("post_id") or data.get("id")

def lancer_robot():
    maintenant = datetime.now()
    aujourdhui = maintenant.strftime("%d-%m-%Y")

    if VERIFIER_CRENEAU_06H_14H and not (6 <= maintenant.hour < 14):
        print(f"⏸️ Hors créneau 06h00 - 14h00 (il est {maintenant.hour}h). Arrêt.")
        return

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    session = requests.Session()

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
            print(f"\n================ PAGE : {page['nom_page']} ({page_code}) ================")

            # Sécurité anti-token invalide ou modèle
            if not token or token.startswith("COLLE_") or len(token) < 50:
                print(f"⚠️ Token invalide ou manquant pour {page['nom_page']} — page ignorée.")
                continue
                
                
                
            if ancien == 0:
                filtre_mode = "AND ancien = 0 AND COALESCE(revenu, 0) = 0"
            elif ancien == 1:
                filtre_mode = "AND ancien = 1"
            elif ancien == 2:
                filtre_mode = ""
            elif ancien == 3:
                filtre_mode = "AND ancien = 0 AND revenu = 1"
            else:
                print(f"❌ Valeur invalide dans robot-publier-config-musique.py : ancien = {ancien} (mets 0, 1, 2 ou 3).")
                return


            total = cur.execute(
                f"SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 {filtre_mode}",
                (page_code,)
            ).fetchone()[0]

            fait = cur.execute(
                f"SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 {filtre_mode} AND mois = ?",
                (page_code, aujourdhui)
            ).fetchone()[0]

            # 1) La requête qui crée "artistes" vient EN PREMIER
            artistes = cur.execute(f"""
                SELECT * FROM artistes
                WHERE page_code = ?
                  AND serieux = 1
                  {filtre_mode}
                  AND (mois IS NULL OR mois != ?)
                ORDER BY ancien DESC, rowid ASC
            """, (page_code, aujourdhui)).fetchall()

            # 2) Fidèles : tous. Revenus : tous. Nouveaux : limités à RAFALE_NOUVEAUX par jour.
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
         
         
         

            for art in artistes:
                art_id = art["id"]
                art_nom = art["nom"]

                # 1. Contenu le moins publié
                contenu = cur.execute("""
                    SELECT * FROM contenus
                    WHERE artiste_id = ?
                    ORDER BY nb_fois_publie ASC, rowid ASC LIMIT 1
                """, (art_id,)).fetchone()

                if not contenu:
                    print(f"⚠️ {art_nom} ({art_id}) : aucun contenu trouvé.")
                    continue

                fichier = contenu["fichier"]
                if not os.path.isfile(fichier):
                    print(f"❌ Fichier introuvable : {fichier}")
                    continue

                # 2. Phrase correspondante
                phrase = cur.execute("""
                    SELECT * FROM phrases
                    WHERE id LIKE ?
                    ORDER BY nb_fois_utilisee ASC, rowid ASC LIMIT 1
                """, (f"{contenu['id']}-ph%",)).fetchone()

                if not phrase:
                    print(f"⚠️ {art_nom} ({contenu['id']}) : aucune phrase trouvée.")
                    continue

                texte_final = phrase["texte"].replace("@", f"@{art_nom}")
                print(f"\n🚀 [{fait + 1}/{total}] Publication pour {art_nom} ({contenu['id']} / {phrase['id']})...")

                try:
                    ext = os.path.splitext(fichier)[1].lower()   # CORRIGÉ
                    if ext in [".mp4", ".mov", ".avi", ".mkv"]:
                        post_id = publier_video(session, page_id, token, fichier, texte_final)
                    else:
                        post_id = publier_photo(session, page_id, token, fichier, texte_final)

                    cur.execute("UPDATE artistes SET mois = ?, revenu = 0 WHERE id = ?", (aujourdhui, art_id))
                    cur.execute("UPDATE contenus SET nb_fois_publie = nb_fois_publie + 1 WHERE id = ?", (contenu["id"],))
                    cur.execute("UPDATE phrases SET nb_fois_utilisee = nb_fois_utilisee + 1 WHERE id = ?", (phrase["id"],))
                    conn.commit()
                    fait += 1
                    
                    #print(f"[{fait}/{total}] SUCCÈS ! {art_nom} publié (ID : {post_id})")
                    print(f"[{fait}/{total}]") # deja publié
                    print(f"✅ SUCCÈS ! Publié sur Facebook (ID : {post_id}) — marqué fait pour le {aujourdhui}")
                    print(f"⏳ Pause de {PAUSE_ENTRE_POSTS}s avant le prochain artiste...")
                    time.sleep(PAUSE_ENTRE_POSTS)

                except Exception as e:
                    print(f"❌ [{fait + 1}/{total}] Erreur lors de la publication de {art_nom} : {e}")
                    
                    if "'code': 368" in str(e) or "1390008" in str(e):
                        print("🛑 Facebook a bloqué temporairement la page (spam). Arrêt du robot. Réessaie plus tard.")
                        raise SystemExit

    finally:
        session.close()
        conn.close()
        print("\n🏁 Cycle de publication terminé !")

if __name__ == "__main__":
    lancer_robot()