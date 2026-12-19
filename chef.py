import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime

DB_PATH = "bm.db"
FICHIER_PAGES = "chef-liste-pages.txt"
FICHIER_RAPPORT_CHEF = "chef.txt"
FICHIER_AJOUT_ECRITURE = "ajouter-ecriture.txt"
FICHIER_REVENU = "revenu.txt"
DOSSIER_SORTIES = "sorties_chef"
MODELE_RAPPORT_ENTREE = "rapport {page}.txt"

# ======================= CONFIG CHEF =======================
OUVRIR_CHEF_TXT = 1         # 1 = ouvre chef.txt dans le Bloc-notes | 0 = non
OUVRIR_FICHIERS_PAGES = 1   # 1 = ouvre les fichiers indépendants de chaque page | 0 = non
MIN_PHOTOS_FIDELE = 4       # alerte si un fidèle a moins de X photos

# Tu peux ajouter ici autant de scripts .py que tu veux (même 500) !
# Variables disponibles dans args/sortie :
# {page}, {rapport}, {nettoye}, {nettoye_anciens}, {nettoye_nouveaux}, {exclus}, {revenu}, {sortie}, {dossier}
ETAPES_PAR_PAGE = [
    {
        "nom": "Passer tous en pas sérieux (ancien=2)",
        "script": "mettre-pas-serieux-auto.py",
        "args": ["--page", "{page}", "--ancien", "2"],
        "sortie": None,
        "ouvrir": False,
        "actif": True,
    },
    {
        "nom": "Remettre les fidèles (likes >= 2) en sérieux (ancien=1)",
        "script": "mettre-serieux.py",
        "args": ["--page", "{page}", "--liste", "{nettoye_anciens}"],
        "sortie": None,
        "ouvrir": False,
        "actif": True,
    },
    {
        "nom": "Remettre les exclus qui ont liké en nouveau (serieux=1, ancien=0, likes=0)",
        "script": "mettre-nouveau.py",
        "args": ["--liste", "{exclus}", "--page", "0", "--marquer-like-aujourdhui", "--simulation", "0"],
        "sortie": None,
        "ouvrir": False,
        "si_existe": "{exclus}",
        "actif": True,
    },
    {
        "nom": "Mettre les likes 0/1 en nouveau (+1 like) & réinitialiser absents à likes=0",
        "script": "mettre-nouveau.py",
        "args": ["--liste", "{nettoye_nouveaux}", "--page", "{page}", "--incrementer-likes", "1", "--reinit-absents", "1", "--simulation", "0"],
        "sortie": None,
        "ouvrir": False,
        "actif": True,
    },
    {
        "nom": "Mettre les vrais revenus en nouveau (revenu.txt, likes=0)",
        "script": "mettre-nouveau.py",
        "args": ["--liste", "{revenu}", "--page", "{page}", "--filtre-section", "{page}", "--simulation", "0"],
        "sortie": None,
        "ouvrir": False,
        "si_existe": FICHIER_REVENU,
        "actif": True,
    },
    {
        "nom": "Bilan anciens non publiés",
        "script": "bilan-contenus-artistes-non-publier.py",
        "args": ["--page", "{page}", "--ancien", "1", "--deja-publier", "0", "--sortie", "{sortie}", "--no-open"],
        "sortie": "{dossier}/bilan-anciens-{page}.txt",
        "ouvrir": True,
        "actif": True,
    },
    {
        "nom": "Bilan nouveaux non publiés",
        "script": "bilan-contenus-artistes-non-publier.py",
        "args": ["--page", "{page}", "--ancien", "0", "--deja-publier", "0", "--sortie", "{sortie}", "--no-open"],
        "sortie": "{dossier}/bilan-nouveaux-{page}.txt",
        "ouvrir": True,
        "actif": True,
    },
    {
        "nom": f"Vérifier photos (< {MIN_PHOTOS_FIDELE} photos)",
        "script": "verifier-photos-manquantes.py",
        "args": ["--page", "{page}", "--min-photos", str(MIN_PHOTOS_FIDELE), "--sortie", "{sortie}", "--no-open"],
        "sortie": "{dossier}/photos-manquantes-{page}.txt",
        "ouvrir": True,
        "ouvrir_si_vide": False,
        "actif": True,
    },
]

# Scripts optionnels à lancer UNE seule fois à la fin (ex: verifier-contenus-disque.py)
ETAPES_GLOBALES = [
    # {
    #     "nom": "Vérifier contenus disque",
    #     "script": "verifier-contenus-disque.py",
    #     "args": [],
    #     "sortie": None,
    #     "ouvrir": False,
    #     "actif": True,
    # },
]
# ===========================================================

ENV_UTF8 = os.environ.copy()
ENV_UTF8["PYTHONIOENCODING"] = "utf-8"
ENV_UTF8["PYTHONUTF8"] = "1"


def ouvrir_bloc_notes(chemin):
    if not os.path.isfile(chemin):
        return
    try:
        subprocess.Popen(["notepad.exe", chemin])
    except Exception:
        if hasattr(os, "startfile"):
            os.startfile(chemin)


def lancer_script(script, args):
    cmd = [sys.executable, script] + args
    t0 = time.time()
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=ENV_UTF8,
    )
    duree = time.time() - t0
    sortie = (res.stdout or "")
    if res.stderr:
        sortie += ("\n" if sortie else "") + "[ERREUR STDERR]\n" + res.stderr
    return res.returncode == 0, sortie.strip(), duree


def charger_ou_creer_liste_pages(cur):
    if not os.path.isfile(FICHIER_PAGES):
        pages_bd = [r[0] for r in cur.execute("SELECT page_code FROM pages ORDER BY page_code ASC").fetchall()]
        with open(FICHIER_PAGES, "w", encoding="utf-8") as f:
            f.write("# Mets = 1 pour traiter la page, = 0 pour l'ignorer\n")
            for p in pages_bd:
                f.write(f"{p} = 0\n")
        print(f"📝 '{FICHIER_PAGES}' créé ! Mets '= 1' sur les pages à traiter puis relance chef.py.")
        ouvrir_bloc_notes(FICHIER_PAGES)
        return []

    actives = []
    with open(FICHIER_PAGES, "r", encoding="utf-8-sig") as f:
        for ligne in f:
            ligne = ligne.split("#", 1)[0].strip()
            if not ligne or "=" not in ligne:
                continue
            code, val = [x.strip() for x in ligne.split("=", 1)]
            if val == "1" and code:
                actives.append(code)
    return actives


def stats_page_bd(cur, page_code, aujourdhui):
    fideles = cur.execute(
        "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1", (page_code,)
    ).fetchone()[0]
    nouveaux = cur.execute(
        "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 0", (page_code,)
    ).fetchone()[0]
    fideles_non_pub = cur.execute(
        "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1 AND (mois IS NULL OR mois != ?)",
        (page_code, aujourdhui),
    ).fetchone()[0]
    nouveaux_non_pub = cur.execute(
        "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 0 AND (mois IS NULL OR mois != ?)",
        (page_code, aujourdhui),
    ).fetchone()[0]
    fideles_photos_manq = cur.execute("""
        SELECT COUNT(*) FROM (
            SELECT a.id
            FROM artistes a
            LEFT JOIN photos_stars p ON p.artiste_id = a.id
            WHERE a.page_code = ? AND a.serieux = 1 AND a.ancien = 1
            GROUP BY a.id
            HAVING COUNT(p.id) < ?
        )
    """, (page_code, MIN_PHOTOS_FIDELE)).fetchone()[0]
    return fideles, nouveaux, fideles_non_pub, nouveaux_non_pub, fideles_photos_manq


def fichier_sortie_est_vide(chemin):
    if not os.path.isfile(chemin):
        return True
    with open(chemin, "r", encoding="utf-8-sig") as f:
        premiere = f.readline().strip()
    return premiere.startswith("🔍 0 ")


def main():
    t_debut = time.time()
    aujourdhui = datetime.now().strftime("%d-%m-%Y")
    heure_debut = datetime.now().strftime("%d-%m-%Y %H:%M:%S")

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    pages_bd = {r[0] for r in cur.execute("SELECT page_code FROM pages").fetchall()}
    pages_actives = charger_ou_creer_liste_pages(cur)

    if not pages_actives:
        conn.close()
        return

    os.makedirs(DOSSIER_SORTIES, exist_ok=True)

    pages_valides = []
    erreurs_initiales = []
    for p in pages_actives:
        if p not in pages_bd:
            erreurs_initiales.append(f"❌ Page '{p}' absente de la table 'pages' (ignorée).")
            print(f"❌ '{p}' absente de la BD -> ignorée")
            continue
        rapport_entree = MODELE_RAPPORT_ENTREE.format(page=p)
        if not os.path.isfile(rapport_entree):
            erreurs_initiales.append(f"❌ Fichier manquant pour '{p}' : '{rapport_entree}' (ignorée).")
            print(f"❌ '{rapport_entree}' introuvable -> ignorée")
            continue
        pages_valides.append(p)

    if not pages_valides:
        conn.close()
        raise SystemExit("❌ Aucune page valide à traiter.")

    print(f"🎩 CHEF : {len(pages_valides)} page(s) à traiter ({', '.join(pages_valides)})\n")

    journaux_pages = {p: [] for p in pages_valides}
    non_trouves_par_page = {}
    fichiers_a_ouvrir = []
    stats_etapes = {"ok": 0, "err": 0}

    # ==================== PHASE 1 : NETTOYAGE INITIAL ====================
    print("🧹 Phase 1 : Nettoyage des rapports...")
    for p in pages_valides:
        rapport_entree = MODELE_RAPPORT_ENTREE.format(page=p)
        sortie_anciens = os.path.join(DOSSIER_SORTIES, f"nettoyer-rapport-anciens-{p}.txt")
        sortie_nouveaux = os.path.join(DOSSIER_SORTIES, f"nettoyer-rapport-nouveaux-{p}.txt")
        sortie_exclus = os.path.join(DOSSIER_SORTIES, f"exclus-a-remettre-nouveau-{p}.txt")
        tmp_nt = os.path.join(DOSSIER_SORTIES, f".tmp_nt_{p}.json")

        ok, out, dt = lancer_script(
            "nettoyer-rapport.py",
            [
                "--entree", rapport_entree,
                "--sortie", sortie_anciens,
                "--nouveaux-out", sortie_nouveaux,
                "--no-open",
                "--non-trouves-out", tmp_nt,
                "--exclus-out", sortie_exclus,
            ],
        )
        stats_etapes["ok" if ok else "err"] += 1
        journaux_pages[p].append(("Nettoyage rapport (passe 1)", ok, dt, out))
        print(f"   [{p}] {'✅' if ok else '❌'} nettoyage ({dt:.1f}s)")

        if os.path.isfile(tmp_nt):
            with open(tmp_nt, "r", encoding="utf-8") as f:
                nt = json.load(f)
            if nt:
                non_trouves_par_page[p] = nt
            try:
                os.remove(tmp_nt)
            except OSError:
                pass

    # ==================== PHASE 2 : AJOUTER ECRITURE (OPTION A) ====================
    journal_ecriture = None
    if non_trouves_par_page:
        lignes_ec = [
            "# Complète avec '= nom_bd' pour les artistes (ex: Joab Kindalossi = Joab = joab).",
            "# Laisse sans '=' pour les fans (ils seront ignorés). Enregistre puis appuie sur ENTRÉE.\n",
        ]
        total_nt = 0
        for p, dico_nt in non_trouves_par_page.items():
            lignes_ec.append(f"# --- Page {p} ({len(dico_nt)}) ---")
            for nom_nt, nb in sorted(dico_nt.items(), key=lambda x: x[0].lower()):
                suffixe = f" ({nb}x)" if nb > 1 else ""
                lignes_ec.append(f"   - {nom_nt}{suffixe}")
                total_nt += 1
            lignes_ec.append("")

        with open(FICHIER_AJOUT_ECRITURE, "w", encoding="utf-8") as f:
            f.write("\n".join(lignes_ec))

        print(f"\n⚠️ {total_nt} nom(s) NON TROUVÉ(S) mis dans '{FICHIER_AJOUT_ECRITURE}'.")
        ouvrir_bloc_notes(FICHIER_AJOUT_ECRITURE)
        rep = input("👉 Complète les '= nom_bd', ENREGISTRE le fichier, puis appuie sur ENTRÉE (ou 's' pour sauter) : ").strip().lower()

        if rep != "s":
            with open(FICHIER_AJOUT_ECRITURE, "r", encoding="utf-8-sig") as f:
                a_des_egal = any("=" in l and not l.strip().startswith("#") for l in f)
            if a_des_egal:
                print("✍️ Mise à jour des écritures (ajouter-ecriture.py)...")
                ok, out, dt = lancer_script("ajouter-ecriture.py", ["--liste", FICHIER_AJOUT_ECRITURE])
                stats_etapes["ok" if ok else "err"] += 1
                journal_ecriture = (ok, dt, out)
                print(f"   {'✅' if ok else '❌'} ajouter-ecriture ({dt:.1f}s)")

                print("🧹 Re-nettoyage des rapports après ajout des écritures...")
                for p in pages_valides:
                    rapport_entree = MODELE_RAPPORT_ENTREE.format(page=p)
                    sortie_anciens = os.path.join(DOSSIER_SORTIES, f"nettoyer-rapport-anciens-{p}.txt")
                    sortie_nouveaux = os.path.join(DOSSIER_SORTIES, f"nettoyer-rapport-nouveaux-{p}.txt")
                    sortie_exclus = os.path.join(DOSSIER_SORTIES, f"exclus-a-remettre-nouveau-{p}.txt")
                    ok2, out2, dt2 = lancer_script(
                        "nettoyer-rapport.py",
                        [
                            "--entree", rapport_entree,
                            "--sortie", sortie_anciens,
                            "--nouveaux-out", sortie_nouveaux,
                            "--no-open",
                            "--exclus-out", sortie_exclus,
                        ],
                    )
                    stats_etapes["ok" if ok2 else "err"] += 1
                    journaux_pages[p].append(("Re-nettoyage rapport (passe 2)", ok2, dt2, out2))
                    print(f"   [{p}] {'✅' if ok2 else '❌'} re-nettoyage ({dt2:.1f}s)")
            else:
                print("ℹ️ Aucun '=' ajouté dans ajouter-ecriture.txt : on continue.")

    # ==================== PHASE 3 : ÉTAPES MODULAIRES PAR PAGE ====================
    print("\n⚙️ Phase 3 : Exécution des scripts par page...")
    resume_pages = {}

    for p in pages_valides:
        rapport_entree = MODELE_RAPPORT_ENTREE.format(page=p)
        sortie_anciens = os.path.join(DOSSIER_SORTIES, f"nettoyer-rapport-anciens-{p}.txt")
        sortie_nouveaux = os.path.join(DOSSIER_SORTIES, f"nettoyer-rapport-nouveaux-{p}.txt")
        sortie_exclus = os.path.join(DOSSIER_SORTIES, f"exclus-a-remettre-nouveau-{p}.txt")
        fichiers_a_ouvrir.append(sortie_anciens)
        fichiers_a_ouvrir.append(sortie_nouveaux)

        for etape in ETAPES_PAR_PAGE:
            if not etape.get("actif", True):
                continue

            req_fichier = etape.get("si_existe")
            if req_fichier:
                req_resolu = req_fichier.format(
                    page=p,
                    rapport=rapport_entree,
                    nettoye=sortie_anciens,
                    nettoye_anciens=sortie_anciens,
                    nettoye_nouveaux=sortie_nouveaux,
                    exclus=sortie_exclus,
                    revenu=FICHIER_REVENU,
                    dossier=DOSSIER_SORTIES,
                )
                if not os.path.isfile(req_resolu):
                    continue

            sortie_fichier = None
            if etape.get("sortie"):
                sortie_fichier = etape["sortie"].format(page=p, dossier=DOSSIER_SORTIES)

            args_prets = [
                a.format(
                    page=p,
                    rapport=rapport_entree,
                    nettoye=sortie_anciens,
                    nettoye_anciens=sortie_anciens,
                    nettoye_nouveaux=sortie_nouveaux,
                    exclus=sortie_exclus,
                    revenu=FICHIER_REVENU,
                    sortie=sortie_fichier or "",
                    dossier=DOSSIER_SORTIES,
                )
                for a in etape["args"]
            ]

            ok, out, dt = lancer_script(etape["script"], args_prets)
            stats_etapes["ok" if ok else "err"] += 1
            journaux_pages[p].append((etape["nom"], ok, dt, out))
            print(f"   [{p}] {'✅' if ok else '❌'} {etape['nom']} ({dt:.1f}s)")

            if ok and sortie_fichier and etape.get("ouvrir"):
                if etape.get("ouvrir_si_vide", True) or not fichier_sortie_est_vide(sortie_fichier):
                    fichiers_a_ouvrir.append(sortie_fichier)

        resume_pages[p] = stats_page_bd(cur, p, aujourdhui)
        if resume_pages[p][4] > 0:
            print(f"   ⚠️ [{p}] {resume_pages[p][4]} fidèle(s) avec moins de {MIN_PHOTOS_FIDELE} photos !")

    # ==================== PHASE 4 : ÉTAPES GLOBALES ====================
    journaux_globaux = []
    for etape in ETAPES_GLOBALES:
        if not etape.get("actif", True):
            continue
        sortie_fichier = etape.get("sortie")
        ok, out, dt = lancer_script(etape["script"], etape.get("args", []))
        stats_etapes["ok" if ok else "err"] += 1
        journaux_globaux.append((etape["nom"], ok, dt, out))
        print(f"   [GLOBAL] {'✅' if ok else '❌'} {etape['nom']} ({dt:.1f}s)")
        if ok and sortie_fichier and etape.get("ouvrir"):
            fichiers_a_ouvrir.append(sortie_fichier)

    conn.close()

    # ==================== ÉCRITURE DE chef.txt ====================
    duree_totale = time.time() - t_debut
    lignes_chef = [
        "========================================================================",
        f"🎩 RAPPORT CHEF — {heure_debut} (durée : {duree_totale:.1f}s)",
        f"Pages traitées ({len(pages_valides)}) : {', '.join(pages_valides)}",
        f"Étapes exécutées : {stats_etapes['ok']} réussie(s), {stats_etapes['err']} erreur(s)",
        "========================================================================\n",
        "📊 STATISTIQUES APRÈS TRAITEMENT :",
    ]

    pages_alerte_photos = []
    for p in pages_valides:
        fid, nouv, fid_np, nouv_np, fid_ph = resume_pages[p]
        tag_ph = f"⚠️ <{MIN_PHOTOS_FIDELE} photos : {fid_ph}" if fid_ph > 0 else "Photos OK"
        if fid_ph > 0:
            pages_alerte_photos.append((p, fid_ph))
        lignes_chef.append(
            f"   - {p:<8} | Fidèles : {fid:>3} (non publiés auj. : {fid_np:>2}) | "
            f"Nouveaux : {nouv:>3} (non publiés auj. : {nouv_np:>2}) | {tag_ph}"
        )

    if pages_alerte_photos:
        lignes_chef.append(f"\n📸 ALERTE PHOTOS (< {MIN_PHOTOS_FIDELE} photos chez les fidèles) :")
        for p, nb in pages_alerte_photos:
            lignes_chef.append(
                f"   - {p} : {nb} fidèle(s) -> voir '{DOSSIER_SORTIES}/photos-manquantes-{p}.txt'"
            )

    if erreurs_initiales:
        lignes_chef.append("\n⚠️ PAGES IGNORÉES :")
        lignes_chef.extend(f"   {e}" for e in erreurs_initiales)

    if journal_ecriture:
        ok, dt, out = journal_ecriture
        lignes_chef.append("\n------------------------------------------------------------------------")
        lignes_chef.append(f"✍️ AJOUTER-ECRITURE ({'✅' if ok else '❌'} | {dt:.1f}s)")
        lignes_chef.append("------------------------------------------------------------------------")
        lignes_chef.append(out or "(aucune sortie)")

    for p in pages_valides:
        lignes_chef.append("\n========================================================================")
        lignes_chef.append(f"📄 DÉTAILS PAGE : {p}")
        lignes_chef.append("========================================================================")
        for nom_etape, ok, dt, out in journaux_pages[p]:
            lignes_chef.append(f"\n--- {nom_etape} ({'✅ OK' if ok else '❌ ERREUR'} | {dt:.1f}s) ---")
            lignes_chef.append(out or "(aucune sortie)")

    for nom_etape, ok, dt, out in journaux_globaux:
        lignes_chef.append("\n========================================================================")
        lignes_chef.append(f"🌐 ÉTAPE GLOBALE : {nom_etape} ({'✅ OK' if ok else '❌ ERREUR'} | {dt:.1f}s)")
        lignes_chef.append("========================================================================")
        lignes_chef.append(out or "(aucune sortie)")

    with open(FICHIER_RAPPORT_CHEF, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes_chef) + "\n")

    print(f"\n🏁 Terminé en {duree_totale:.1f}s ! Tout est dans '{FICHIER_RAPPORT_CHEF}'.")

    if OUVRIR_CHEF_TXT == 1:
        ouvrir_bloc_notes(FICHIER_RAPPORT_CHEF)

    if OUVRIR_FICHIERS_PAGES == 1:
        for chemin in dict.fromkeys(fichiers_a_ouvrir):
            ouvrir_bloc_notes(chemin)


if __name__ == "__main__":
    main()