import os
import shutil
import sqlite3
from datetime import datetime
import requests

# ======================= CONFIG =======================
DB_PATH = "bm.db"
VERSION = "v27.0"

simulation = 0          # 1 = vérifie et affiche sans modifier bm.db | 0 = sauvegarde bm.db et met à jour
PAGE_CIBLE = "hfr"      # ex: "hfr" pour ne mettre à jour QUE hfr | None = toutes les pages trouvées dans bm.db
FAIRE_BACKUP_DB = 1     # 1 = crée une copie bm_backup_AAAAMMJJ_HHMMSS.db avant modification

# Laisse vide "" pour les saisir directement dans la console (plus propre et sûr)
APP_ID = ""
APP_SECRET = ""
SHORT_USER_TOKEN = ""
# ======================================================

PERMISSIONS_UTILES = (
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
    "pages_manage_metadata",
)


def check_response(response, etape):
    try:
        result = response.json()
    except ValueError:
        raise RuntimeError(f"{etape} : réponse non JSON (HTTP {response.status_code}) : {response.text[:500]}")
    if not response.ok or (isinstance(result, dict) and "error" in result):
        err = result.get("error", result) if isinstance(result, dict) else result
        raise RuntimeError(f"{etape} (HTTP {response.status_code}) : {err}")
    return result


def demander_si_vide(valeur, label):
    v = (valeur or "").strip()
    if v and not v.startswith("COLLE_"):
        return v
    return input(f"{label} : ").strip()


def echanger_user_token_long(session, app_id, app_secret, short_token):
    url = f"https://graph.facebook.com/{VERSION}/oauth/access_token"
    res = session.get(
        url,
        params={
            "grant_type": "fb_exchange_token",
            "client_id": app_id,
            "client_secret": app_secret,
            "fb_exchange_token": short_token,
        },
        timeout=30,
    )
    data = check_response(res, "ECHANGE USER TOKEN LONG")
    token_long = data.get("access_token")
    if not token_long:
        raise RuntimeError(f"Aucun access_token retourné : {data}")
    return token_long, data.get("expires_in")


def lire_permissions_granted(session, user_token):
    url = f"https://graph.facebook.com/{VERSION}/me/permissions"
    res = session.get(url, params={"access_token": user_token}, timeout=30)
    data = check_response(res, "VERIF PERMISSIONS")
    granted = set()
    for item in data.get("data") or []:
        if item.get("status") == "granted" and item.get("permission"):
            granted.add(item["permission"])
    return granted


def recuperer_pages_avec_tokens(session, long_user_token):
    url = f"https://graph.facebook.com/{VERSION}/me/accounts"
    params = {
        "fields": "id,name,access_token",
        "limit": 100,
        "access_token": long_user_token,
    }
    pages = []
    while url:
        res = session.get(url, params=params, timeout=30)
        data = check_response(res, "RECUPERATION PAGES (/me/accounts)")
        pages.extend(data.get("data") or [])
        url = (data.get("paging") or {}).get("next")
        params = None
    return pages


def verifier_expiration_token(session, token_a_tester, app_id, app_secret):
    url = f"https://graph.facebook.com/{VERSION}/debug_token"
    res = session.get(
        url,
        params={
            "input_token": token_a_tester,
            "access_token": f"{app_id}|{app_secret}",
        },
        timeout=30,
    )
    data = check_response(res, "DEBUG TOKEN").get("data") or {}
    expires_at = data.get("expires_at")
    is_valid = bool(data.get("is_valid"))
    scopes = set(data.get("scopes") or [])
    if expires_at == 0:
        texte_exp = "JAMAIS (permanent)"
    elif expires_at:
        texte_exp = datetime.fromtimestamp(expires_at).strftime("%d-%m-%Y à %H:%M:%S")
    else:
        texte_exp = "inconnue"
    return is_valid, texte_exp, scopes


def backup_bd(db_path):
    horodatage = datetime.now().strftime("%Y%m%d_%H%M%S")
    base, ext = os.path.splitext(db_path)
    chemin_backup = f"{base}_backup_{horodatage}{ext}"
    shutil.copy2(db_path, chemin_backup)
    return chemin_backup


def main():
    if simulation not in (0, 1):
        raise SystemExit("❌ 'simulation' doit valoir 0 ou 1.")
    if not os.path.isfile(DB_PATH):
        print(f"❌ Base de données introuvable : {DB_PATH}")
        return

    print("========================================================================")
    print("🔐 CONVERTISSEUR DE TOKEN FACEBOOK → PAGE ACCESS TOKEN PERMANENT")
    print(f"🌐 API Graph : {VERSION} | Simulation : {'OUI' if simulation == 1 else 'NON'}")
    print(f"🎯 Cible : {PAGE_CIBLE if PAGE_CIBLE else 'TOUTES les pages correspondantes dans bm.db'}")
    print("========================================================================\n")

    app_id = demander_si_vide(APP_ID, "Colle ton APP_ID")
    app_secret = demander_si_vide(APP_SECRET, "Colle ton APP_SECRET")
    short_token = demander_si_vide(SHORT_USER_TOKEN, "Colle ton SHORT_USER_TOKEN (Graph API Explorer)")

    if not app_id or not app_secret or not short_token:
        print("❌ APP_ID, APP_SECRET et SHORT_USER_TOKEN sont obligatoires.")
        return

    session = requests.Session()
    conn = None

    try:
        # 1. Conversion en User Access Token longue durée (~60 jours)
        print("\n⏳ 1/4 Échange du token court en User Token longue durée...")
        long_user_token, expires_in = echanger_user_token_long(session, app_id, app_secret, short_token)
        if expires_in:
            jours = int(expires_in) // 86400
            print(f"✅ User Token longue durée obtenu (~{jours} jours).")
        else:
            print("✅ User Token longue durée obtenu.")

        # 2. Vérification des permissions accordées
        print("\n⏳ 2/4 Vérification des permissions...")
        granted = lire_permissions_granted(session, long_user_token)
        for perm in PERMISSIONS_UTILES:
            icone = "✅" if perm in granted else "❌"
            print(f"   {icone} {perm}")
        if "pages_manage_metadata" not in granted:
            print("\n⚠️ ATTENTION : 'pages_manage_metadata' n'est PAS encore accordée sur ce token !")
            print("   Tu peux quand même voir tes pages, mais le changement de photo de profil échouera (erreur 283).")
            rep = input("   Continuer quand même ? (o/n) : ").strip().lower()
            if rep != "o":
                print("🛑 Annulé. Ajoute 'pages_manage_metadata' dans Graph API Explorer et relance.")
                return

        # 3. Récupération des Page Access Tokens permanents via /me/accounts
        print("\n⏳ 3/4 Récupération des Page Access Tokens permanents...")
        pages_fb = recuperer_pages_avec_tokens(session, long_user_token)
        if not pages_fb:
            print("❌ Aucune page retournée par /me/accounts. Vérifie que tu as bien coché tes pages.")
            return
        print(f"✅ {len(pages_fb)} page(s) trouvée(s) sur ton compte Facebook.")

        par_page_id = {}
        for p in pages_fb:
            pid = str(p.get("id") or "").strip()
            tok = str(p.get("access_token") or "").strip()
            if pid and tok:
                par_page_id[pid] = {
                    "id": pid,
                    "name": p.get("name") or "",
                    "token": tok,
                }

        # 4. Correspondance avec bm.db
        print("\n⏳ 4/4 Correspondance avec bm.db...")
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        if PAGE_CIBLE:
            rows_db = cur.execute(
                "SELECT page_code, nom_page, page_id FROM pages WHERE LOWER(page_code) = LOWER(?)",
                (PAGE_CIBLE.strip(),),
            ).fetchall()
            if not rows_db:
                print(f"❌ Page '{PAGE_CIBLE}' introuvable dans la table 'pages' de '{DB_PATH}'.")
                return
        else:
            rows_db = cur.execute(
                "SELECT page_code, nom_page, page_id FROM pages ORDER BY rowid ASC"
            ).fetchall()

        a_maj = []
        absentes = []
        for r in rows_db:
            pid_db = str(r["page_id"] or "").strip()
            if pid_db in par_page_id:
                info_fb = par_page_id[pid_db]
                a_maj.append((r["page_code"], r["nom_page"], pid_db, info_fb["token"]))
            else:
                absentes.append((r["page_code"], r["nom_page"], pid_db))

        print(f"\n📋 Pages prêtes à mettre à jour : {len(a_maj)}")
        for pc, nom, pid, tok in a_maj:
            try:
                valide, exp_txt, scopes = verifier_expiration_token(session, tok, app_id, app_secret)
                etat = "VALIDE" if valide else "INVALIDE"
                meta_ok = "✅" if "pages_manage_metadata" in scopes else "❌"
                print(f"   - {pc} ({nom}) | ID: {pid} | {etat} | Expire: {exp_txt} | metadata: {meta_ok}")
            except Exception as e:
                print(f"   - {pc} ({nom}) | ID: {pid} | (debug_token impossible : {e})")

        if absentes:
            print(f"\n⚠️ Pages de bm.db non présentes dans /me/accounts ({len(absentes)}) :")
            for pc, nom, pid in absentes:
                print(f"   - {pc} ({nom}) | ID: {pid}")

        if not a_maj:
            print("\nℹ️ Aucune page correspondante à mettre à jour.")
            return

        if simulation == 1:
            print("\n🧪 [SIMULATION] Aucune modification écrite dans bm.db. Mets simulation = 0 pour appliquer.")
            return

        if FAIRE_BACKUP_DB == 1:
            chemin_bk = backup_bd(DB_PATH)
            print(f"\n💾 Sauvegarde créée : {chemin_bk}")

        for pc, nom, pid, tok in a_maj:
            cur.execute(
                "UPDATE pages SET access_token = ? WHERE page_code = ?",
                (tok, pc),
            )
            print(f"✅ Token mis à jour dans bm.db pour : {pc} ({nom})")
        conn.commit()

        print(f"\n🎉 TERMINÉ ! {len(a_maj)} token(s) permanent(s) enregistré(s) dans '{DB_PATH}'.")
        print("👉 Tu peux maintenant relancer : python publier-photo-profil.py")

    except Exception as e:
        print(f"\n❌ ERREUR : {e}")
    finally:
        if conn is not None:
            conn.close()
        session.close()


if __name__ == "__main__":
    main()