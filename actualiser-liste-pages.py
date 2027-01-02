import os
import sqlite3

# ======================= CONFIG =======================
DB_PATH = "bm.db"
FICHIER_LISTE = "liste-pages-mode-parallele.txt"

simulation = 0                   # 1 = aperçu console sans modifier le fichier | 0 = écrit vraiment le fichier

# --- Remise à 0 rapide de TOUT le fichier ---
tout_mettre_a_zero = 0           # 1 = met TOUTES les pages du fichier à 0 (lentes + absentes de bm.db incluses) | 0 = mode normal

# Pages lentes (toujours placées TOUT EN HAUT du fichier, dans cet ordre)
PAGES_LENTES = ["bmfr"]          # tu peux en ajouter plusieurs, ex: ["bmfr", "bmcd", "tmfr"]

# Ordre d'affichage des marques et des langues (table_phrases)
ORDRE_MARQUES = ["bm", "tm"]                # les autres marques (ex: hfr) iront après
ORDRE_TABLES = ["phrases", "p_pt", "p_mg"]  # les autres table_phrases iront après par ordre alpha
inclure_lentes = 1               # 1 = modifie aussi les pages de PAGES_LENTES si elles correspondent | 0 = ne touche pas aux lentes

VALEUR_NOUVELLES_PAGES = 0       # valeur par défaut (0 ou 1) pour une NOUVELLE page ajoutée depuis bm.db
garder_pages_absentes_bd = 1     # 1 = garde les pages présentes dans le txt mais absentes de bm.db | 0 = les retire
afficher_commentaires_groupes = 0  # 0 = style exactement comme ton fichier (sans #) | 1 = ajoute '# bm | phrases'

# --- Changer les valeurs (SIMPLE) ---
# changer_valeur = 0 : impossible de changer les valeurs existantes (ajoute seulement les nouvelles pages si absentes)
# changer_valeur = 1 : applique les règles ci-dessous
changer_valeur = 1

langue = "phrases"                  # ex: "phrases" (fr), "p_pt" (pt), "p_mg" (mg) | "TOUTES" = toutes les langues
marque = "tm"                    # ex: "bm", "tm", "autres" | "TOUTES" = toutes les marques
mettre = 1                       # 1 ou 0
# ======================================================


def lire_valeurs_existantes(chemin):
    """Lit les paires page_code -> 0/1 existantes dans liste-pages-mode-parallele.txt."""
    valeurs = {}
    if not os.path.isfile(chemin):
        return valeurs
    with open(chemin, "r", encoding="utf-8-sig") as f:
        for num_ligne, raw in enumerate(f, start=1):
            ligne = raw.split("#", 1)[0].strip()
            if not ligne:
                continue
            if "=" not in ligne:
                print(f"⚠️ Ligne ignorée dans '{chemin}' (#{num_ligne}) : '{ligne}'")
                continue
            gauche, droite = ligne.split("=", 1)
            code = gauche.strip().lower()
            val = droite.strip()
            if code and val in ("0", "1"):
                valeurs[code] = int(val)
            else:
                print(f"⚠️ Valeur ignorée dans '{chemin}' (#{num_ligne}) : '{ligne}'")
    return valeurs


def charger_pages_bd(db_path):
    """Retourne la liste des pages de bm.db : [(page_code, table_phrases), ...]."""
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        cur = conn.cursor()
        cols = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
        if "page_code" not in cols:
            raise RuntimeError("La table 'pages' ne contient pas la colonne 'page_code'.")
        if "table_phrases" in cols:
            rows = cur.execute(
                "SELECT page_code, COALESCE(NULLIF(TRIM(table_phrases), ''), 'phrases') "
                "FROM pages ORDER BY rowid ASC"
            ).fetchall()
        else:
            rows = [
                (r[0], "phrases")
                for r in cur.execute("SELECT page_code FROM pages ORDER BY rowid ASC").fetchall()
            ]
    finally:
        conn.close()

    pages = []
    vus = set()
    for code_raw, tbl_raw in rows:
        code = str(code_raw or "").strip()
        tbl = str(tbl_raw or "phrases").strip() or "phrases"
        cl = code.lower()
        if not code or cl in vus:
            continue
        vus.add(cl)
        pages.append((code, tbl))
    return pages


def detecter_marque(page_code):
    cl = page_code.lower()
    # Trie les préfixes les plus longs en premier pour éviter tout conflit (ex: "bmm" avant "bm")
    prefs = sorted((str(m).strip().lower() for m in ORDRE_MARQUES if str(m).strip()), key=len, reverse=True)
    for pref in prefs:
        if cl.startswith(pref):
            return pref
    return "autres"


def rang_marque(mrq):
    ordre = [str(m).strip().lower() for m in ORDRE_MARQUES if str(m).strip()]
    if mrq in ordre:
        return (0, ordre.index(mrq), mrq)
    return (1, 0, mrq)


def rang_table(table_phrases):
    tl = table_phrases.lower()
    ordre = [str(t).strip().lower() for t in ORDRE_TABLES if str(t).strip()]
    if tl in ordre:
        return (0, ordre.index(tl), tl)
    return (1, 0, tl)


def correspond_filtre(valeur, filtre):
    if filtre is None:
        return True
    f = str(filtre).strip().lower()
    if not f or f in ("toutes", "tous", "all", "*"):
        return True
    return valeur.strip().lower() == f


def ecrire_fichier_atomique(chemin, contenu):
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(contenu)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, chemin)


def afficher_bilan_changer_zero(nouvelles_pages):
    print("🔒 Impossible de changer les valeurs (changer_valeur = 0).")
    if nouvelles_pages:
        noms = ", ".join(code for code, _, _ in nouvelles_pages)
        print(f"🆕 {len(nouvelles_pages)} nouvelle(s) page(s) ajoutée(s) : {noms}")
    else:
        print("ℹ️ Aucune nouvelle page ajoutée.")


def main():
    for nom_var, val in (
        ("simulation", simulation),
        ("tout_mettre_a_zero", tout_mettre_a_zero),
        ("VALEUR_NOUVELLES_PAGES", VALEUR_NOUVELLES_PAGES),
        ("garder_pages_absentes_bd", garder_pages_absentes_bd),
        ("afficher_commentaires_groupes", afficher_commentaires_groupes),
        ("changer_valeur", changer_valeur),
        ("mettre", mettre),
        ("inclure_lentes", inclure_lentes),
    ):
        if val not in (0, 1):
            raise SystemExit(f"❌ '{nom_var}' doit valoir 0 ou 1.")

    if not os.path.isfile(DB_PATH):
        print(f"❌ Base de données introuvable : {DB_PATH}")
        return

    valeurs_existantes = lire_valeurs_existantes(FICHIER_LISTE)
    pages_bd = charger_pages_bd(DB_PATH)
    if not pages_bd:
        print(f"⚠️ Aucune page trouvée dans la table 'pages' de '{DB_PATH}'.")
        return

    # Prépare la liste ordonnée des pages lentes (sans doublons)
    lentes_ordre = []
    lentes_set = set()
    for p in PAGES_LENTES:
        pl = str(p or "").strip().lower()
        if pl and pl not in lentes_set:
            lentes_set.add(pl)
            lentes_ordre.append(pl)

    # Associe chaque page de la BD à sa valeur actuelle (ou VALEUR_NOUVELLES_PAGES si nouvelle)
    infos_par_code = {}
    nouvelles_pages = []
    for code, tbl in pages_bd:
        cl = code.lower()
        if cl in valeurs_existantes:
            val = valeurs_existantes[cl]
        else:
            val = 0 if tout_mettre_a_zero == 1 else VALEUR_NOUVELLES_PAGES
            nouvelles_pages.append((code, tbl, val))
        infos_par_code[cl] = {
            "code": code,
            "table": tbl,
            "marque": detecter_marque(code),
            "valeur": val,
            "lente": cl in lentes_set,
        }

    # Pages présentes dans le txt mais absentes de bm.db
    absentes_bd = []
    for cl, val in valeurs_existantes.items():
        if cl not in infos_par_code:
            absentes_bd.append((cl, val))

    # Applique la remise à 0 globale OU le changement ciblé
    modifiees = []
    alertes_filtre = []
    if tout_mettre_a_zero == 1:
        for cl, info in infos_par_code.items():
            ancienne = info["valeur"]
            if ancienne != 0:
                info["valeur"] = 0
                modifiees.append((info["code"], info["table"], ancienne, 0))
        if garder_pages_absentes_bd == 1:
            absentes_maj = []
            for cl, anc in absentes_bd:
                if anc != 0:
                    modifiees.append((cl, "absente_bd", anc, 0))
                absentes_maj.append((cl, 0))
                valeurs_existantes[cl] = 0
            absentes_bd = absentes_maj
    elif changer_valeur == 1:
        marques_dispo = {info["marque"].lower() for info in infos_par_code.values()}
        tables_dispo = {info["table"].lower() for info in infos_par_code.values()}
        mrq_low = (marque or "").strip().lower()
        lng_low = (langue or "").strip().lower()
        if mrq_low and mrq_low not in ("toutes", "tous", "all", "*") and mrq_low not in marques_dispo:
            if mrq_low in tables_dispo:
                alertes_filtre.append(f"⚠️ '{marque}' est une langue (table_phrases), pas une marque ! Vérifie 'marque' et 'langue'.")
            else:
                alertes_filtre.append(f"⚠️ Marque '{marque}' introuvable (dispo : {', '.join(sorted(marques_dispo))}).")
        if lng_low and lng_low not in ("toutes", "tous", "all", "*") and lng_low not in tables_dispo:
            if lng_low in marques_dispo:
                alertes_filtre.append(f"⚠️ '{langue}' est une marque, pas une langue ! Vérifie 'marque' et 'langue'.")
            else:
                alertes_filtre.append(f"⚠️ Langue '{langue}' introuvable (dispo : {', '.join(sorted(tables_dispo))}).")

        for cl, info in infos_par_code.items():
            if info["lente"] and inclure_lentes == 0:
                continue
            if correspond_filtre(info["marque"], marque) and correspond_filtre(info["table"], langue):
                ancienne = info["valeur"]
                if ancienne != mettre:
                    info["valeur"] = mettre
                    modifiees.append((info["code"], info["table"], ancienne, mettre))

    # 1. Bloc des pages lentes (tout en haut, dans l'ordre exact de PAGES_LENTES)
    blocs_lentes = []
    for pl in lentes_ordre:
        if pl in infos_par_code:
            info = infos_par_code[pl]
            blocs_lentes.append(f"{info['code']} = {info['valeur']}")
        elif garder_pages_absentes_bd == 1 and pl in valeurs_existantes:
            blocs_lentes.append(f"{pl} = {valeurs_existantes[pl]}")

    # 2. Groupement par (marque, table_phrases) pour toutes les autres pages
    groupes = {}
    for cl, info in infos_par_code.items():
        if info["lente"]:
            continue
        cle = (info["marque"], info["table"])
        groupes.setdefault(cle, []).append(info)

    cles_triees = sorted(groupes.keys(), key=lambda k: (rang_marque(k[0]), rang_table(k[1])))

    sections_normales = []
    for mrq, tbl in cles_triees:
        items = groupes[(mrq, tbl)]
        # La page racine de la marque (ex: "bm", "tm") en premier, puis ordre alphabétique
        items.sort(key=lambda x: (0 if x["code"].lower() == mrq else 1, x["code"].lower()))
        lignes_sec = []
        if afficher_commentaires_groupes == 1:
            lignes_sec.append(f"# {mrq} | {tbl}")
        for x in items:
            lignes_sec.append(f"{x['code']} = {x['valeur']}")
        sections_normales.append("\n".join(lignes_sec))

    # 3. Pages absentes de bm.db (gardées tout en bas si garder_pages_absentes_bd = 1)
    absentes_a_garder = [(cl, v) for cl, v in absentes_bd if cl not in lentes_set]
    if garder_pages_absentes_bd == 1 and absentes_a_garder:
        lignes_abs = []
        if afficher_commentaires_groupes == 1:
            lignes_abs.append("# absentes de bm.db")
        for cl, v in sorted(absentes_a_garder):
            lignes_abs.append(f"{cl} = {v}")
        sections_normales.append("\n".join(lignes_abs))

    # Assemblage final dans le même style que ton fichier actuel
    parties = []
    if blocs_lentes:
        parties.append("\n".join(blocs_lentes))
    corps = "\n\n".join(sections_normales)
    if parties and corps:
        # 2 lignes vides après les pages lentes (même style que bmfr = 1)
        contenu_final = parties[0] + "\n\n\n" + corps + "\n"
    elif parties:
        contenu_final = parties[0] + "\n"
    else:
        contenu_final = corps + "\n"

    # Résumé console
    print("========================================================================")
    print(f"📋 ACTUALISATION : {FICHIER_LISTE} (depuis {DB_PATH})")
    print(f"🧪 Simulation : {'OUI' if simulation == 1 else 'NON'}")
    print("========================================================================")

    if nouvelles_pages:
        print(f"🆕 Nouvelles pages ajoutées ({len(nouvelles_pages)}) :")
        for code, tbl, val in nouvelles_pages:
            print(f"   + {code} = {val}  [{tbl}]")
    else:
        print("✅ Aucune nouvelle page à ajouter.")

    if tout_mettre_a_zero == 1:
        print("🧹 Remise à 0 globale : TOUTES les pages du fichier mises à 0 (lentes + absentes de bm.db incluses).")
        if modifiees:
            print(f"   {len(modifiees)} page(s) modifiée(s) :")
            for code, tbl, anc, nvl in modifiees:
                print(f"   • {code} [{tbl}] : {anc} → {nvl}")
        else:
            print("   ℹ️ Toutes les pages étaient déjà à 0.")
    elif changer_valeur == 1:
        print(
            f"⚡ Changement : marque={marque} | langue={langue} "
            f"→ mettre={mettre} (lentes incluses : {'OUI' if inclure_lentes == 1 else 'NON'})"
        )
        for alerte in alertes_filtre:
            print(f"   {alerte}")
        if modifiees:
            print(f"   {len(modifiees)} page(s) modifiée(s) :")
            for code, tbl, anc, nvl in modifiees:
                print(f"   • {code} [{tbl}] : {anc} → {nvl}")
        else:
            print("   ℹ️ Aucune page n'a eu besoin de changer de valeur.")

    if absentes_bd:
        action_abs = "gardées en bas" if garder_pages_absentes_bd == 1 else "retirées"
        print(f"⚠️ Pages présentes dans le txt mais absentes de bm.db ({len(absentes_bd)}, {action_abs}) :")
        for cl, val in absentes_bd:
            print(f"   - {cl} = {val}")

    print("\n--- Aperçu du fichier généré ---")
    print(contenu_final.rstrip("\n"))
    print("--------------------------------")
    print(f"{len(pages_bd)} pages dans la bd")

    if simulation == 1:
        print("🧪 [SIMULATION] Fichier non modifié. Mets simulation = 0 pour appliquer.")
        if tout_mettre_a_zero == 0 and changer_valeur == 0:
            afficher_bilan_changer_zero(nouvelles_pages)
        return

    ecrire_fichier_atomique(FICHIER_LISTE, contenu_final)
    print(f"✅ '{FICHIER_LISTE}' mis à jour avec succès !")
    if tout_mettre_a_zero == 0 and changer_valeur == 0:
        afficher_bilan_changer_zero(nouvelles_pages)


if __name__ == "__main__":
    main()