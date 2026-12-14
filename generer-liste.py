import os
import re
import json
import sqlite3

DB_PATH = "bm.db"
DOSSIER_NOUVEAUX = r"C:\autres logiciels\blue music\nouveaux"
FICHIER_NOTES = "liste.txt"
FICHIER_SORTIE = "liste_artistes.py"
PAGE_CODE = "bmfr"
EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png")
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}


def get_table_phrases_page(cur, page_code):
    cols_pages = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
    if "table_phrases" not in cols_pages:
        return "phrases"
    row = cur.execute("SELECT table_phrases FROM pages WHERE page_code = ?", (page_code,)).fetchone()
    if row and row[0] and row[0].strip():
        return row[0].strip()
    return "phrases"


def get_infos_artiste_bd(cur, nom):
    nom_clean = nom.strip()
    art_id = re.sub(r"\s+", "-", nom_clean.lower())
    row = cur.execute("""
        SELECT a.id, COUNT(c.id)
        FROM artistes a
        LEFT JOIN contenus c ON c.artiste_id = a.id
        WHERE a.page_code = ?
          AND (LOWER(a.id) = ? OR LOWER(a.nom) = ? OR LOWER(a.surnom) = ?)
        GROUP BY a.id
    """, (PAGE_CODE, art_id, nom_clean.lower(), nom_clean.lower())).fetchone()
    if row:
        return row[0], row[1]
    return None, 0


def verifier_deja_enregistre(cur, artiste_id_bd, chemin_fichier, phrases, lien_contenu, table_phrases):
    if artiste_id_bd:
        ct = cur.execute("""
            SELECT id, COALESCE(lien_contenu, '') FROM contenus
            WHERE artiste_id = ? AND LOWER(fichier) = LOWER(?)
        """, (artiste_id_bd, chemin_fichier)).fetchone()
    else:
        ct = cur.execute("""
            SELECT id, COALESCE(lien_contenu, '') FROM contenus
            WHERE LOWER(fichier) = LOWER(?)
        """, (chemin_fichier,)).fetchone()

    if not ct:
        return False, False, False

    contenu_id, lien_bd = ct
    lien_ajoute = False
    if lien_contenu and not lien_bd.strip():
        cur.execute("UPDATE contenus SET lien_contenu = ? WHERE id = ?", (lien_contenu, contenu_id))
        lien_ajoute = True

    phrases_bd = {
        r[0].strip() for r in cur.execute(f"""
            SELECT texte FROM "{table_phrases}" WHERE id LIKE ?
        """, (f"{contenu_id}-ph%",)).fetchall()
    }
    nouvelles_ph = [p for p in phrases if p.strip() not in phrases_bd]
    return True, (len(nouvelles_ph) > 0), lien_ajoute


def est_lien_contenu(url):
    u = url.lower()
    return any(x in u for x in ("/reel/", "/videos/", "/watch", "/photo", "/share/", "/posts/", "permalink.php", "story.php"))


def est_ligne_media_ou_lien_ou_phrase(ligne):
    l_low = ligne.lower()
    if l_low.startswith("http"):
        return True
    if l_low.endswith(EXTENSIONS_OK):
        return True
    if ligne.startswith("-"):
        return True
    return False


with open(FICHIER_NOTES, "r", encoding="utf-8-sig") as f:
    texte_brut = f.read()

# Ignore les lignes modèles (1.mp4, 2.mp4, 3.mp4...)
ignores_set = {m.lower() for m in MODELES_A_IGNORER}
texte_brut = "\n".join(
    l for l in texte_brut.splitlines()
    if l.strip().lower() not in ignores_set
)

# Ignore les résumés en haut du fichier (📊, 🔍, 📋, - Artistes avec...)
texte_brut = re.sub(r"(?m)^[ \t]*(?:📊|🔍|📋).*$", "", texte_brut)
texte_brut = re.sub(r"(?m)^[ \t]*-[ \t]*Artistes avec .*:[ \t]*\d+[ \t]*$", "", texte_brut)

# Accepte le format du bilan : [1 contenu(s)]  nom (ancien | id: x | surnom: y)
MOTIF_ENTETE_BILAN = re.compile(
    r"(?m)^[ \t]*\[\d+\s*contenu\(s\)\][ \t]*(.+?)[ \t]*\((?:ancien|nouveau)[ \t]*\|.*\)[ \t]*$"
)
texte_brut = MOTIF_ENTETE_BILAN.sub(r"**\n\1", texte_brut)

# Accepte le format sans photo : - bs officiel (id: bs-officiel | surnom: bs officiel)
MOTIF_ENTETE_ID_SURNOM = re.compile(
    r"(?m)^[ \t]*-?[ \t]*(.+?)[ \t]*\([ \t]*(?:(?:ancien|nouveau)[ \t]*\|[ \t]*)?id[ \t]*:[^|\n]+\|[ \t]*surnom[ \t]*:[^\n)]*\)[ \t]*$"
)
texte_brut = MOTIF_ENTETE_ID_SURNOM.sub(r"**\n\1", texte_brut)


conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

table_phrases = get_table_phrases_page(cur, PAGE_CODE)
if not cur.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table_phrases,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La table '{table_phrases}' (pour '{PAGE_CODE}') n'existe pas dans bm.db. Lance d'abord creer-tables-langues.py.")

print(f"📄 Page : {PAGE_CODE} | Table des phrases : {table_phrases}\n")

# Crée la colonne lien_contenu dans contenus si absente
cols_contenus = [c[1] for c in cur.execute("PRAGMA table_info(contenus)").fetchall()]
if "lien_contenu" not in cols_contenus:
    cur.execute("ALTER TABLE contenus ADD COLUMN lien_contenu TEXT DEFAULT ''")
    conn.commit()
    print("🧱 Colonne 'lien_contenu' ajoutée à la table contenus.\n")

entrees_finales = []
bilans_artistes = []

alertes_incoherences = []
alertes_absents = []
alertes_sans_phrase = []
alertes_sans_video = []
alertes_deja_enregistres = []

premiere_ligne = next((l.strip() for l in texte_brut.splitlines() if l.strip()), "")
debut_sans_etoiles = (premiere_ligne != "**")

sections = re.split(r"(?m)^\s*\*\*\s*$", texte_brut)

for idx, sec in enumerate(sections):
    lignes = [l.strip() for l in sec.splitlines() if l.strip()]
    if not lignes:
        continue

    if idx == 0 and debut_sans_etoiles:
        nom_suspect = re.sub(r"\s*--+\s*$", "", lignes[0]).strip()
        a_des_phrases = any(l.startswith("-") and l[1:].strip() for l in lignes[1:])
        statut_ph = "a des phrases (-)" if a_des_phrases else "n'a AUCUNE phrase (-)"
        _, nb_deja = get_infos_artiste_bd(cur, nom_suspect)
        alertes_incoherences.append((
            nb_deja, nom_suspect,
            f"[{nb_deja} contenu(s)] '{nom_suspect}' : '**' manquant au début -> il {statut_ph}, rien enregistré."
        ))
        continue

    if est_ligne_media_ou_lien_ou_phrase(lignes[0]):
        a_des_phrases = any(l.startswith("-") and l[1:].strip() for l in lignes)
        statut_ph = "contient des phrases (-)" if a_des_phrases else "ne contient AUCUNE phrase (-)"
        alertes_incoherences.append((
            -1, "",
            f"SECTION #{idx} : nom d'artiste manquant après '**' (trouvé '{lignes[0]}', {statut_ph})."
        ))
        continue

    # Détection de la ligne 'ecriture' juste au-dessus du nom
    if len(lignes) >= 2 and not est_ligne_media_ou_lien_ou_phrase(lignes[1]):
        ecriture = re.sub(r"\s*--+\s*$", "", lignes[0]).strip()
        nom = re.sub(r"\s*--+\s*$", "", lignes[1]).strip()
        index_debut_contenu = 2
    else:
        ecriture = "0"
        nom = re.sub(r"\s*--+\s*$", "", lignes[0]).strip()
        index_debut_contenu = 1

    artiste_id_bd, nb_deja = get_infos_artiste_bd(cur, nom)

    lien_fb = ""
    contenu_courant = None
    phrase_courante = None
    contenus_artiste = []
    incoherence_detectee = None
    phrases_orphelines = False

    def fermer_phrase():
        nonlocal phrase_courante
        if phrase_courante is not None and contenu_courant is not None:
            texte_complet = "\n".join(x for x in phrase_courante if x).strip()
            if texte_complet:
                contenu_courant["phrases"].append(texte_complet)
        phrase_courante = None

    reste_lignes = lignes[index_debut_contenu:]
    for i_rel, l in enumerate(reste_lignes):
        l_low = l.lower()
        suite = reste_lignes[i_rel + 1] if (i_rel + 1) < len(reste_lignes) else ""

        if l_low.startswith("http"):
            fermer_phrase()
            if contenu_courant is None:
                if not lien_fb:
                    lien_fb = l
            else:
                if est_lien_contenu(l):
                    if not contenu_courant["lien_contenu"]:
                        contenu_courant["lien_contenu"] = l
                else:
                    incoherence_detectee = (
                        f"nouveau lien de profil '{l}' trouvé après une vidéo (oubli probable de '**' avant un nouvel artiste)"
                    )
                    break

        elif l_low.endswith(EXTENSIONS_OK):
            fermer_phrase()
            if contenu_courant is not None:
                contenus_artiste.append(contenu_courant)
            contenu_courant = {
                "nom_fichier": l,
                "fichier": os.path.join(DOSSIER_NOUVEAUX, l),
                "phrases": [],
                "lien_contenu": "",
            }

        elif l.startswith("-"):
            if contenu_courant is None:
                phrases_orphelines = True
                incoherence_detectee = f"phrase '{l}' trouvée AVANT toute vidéo .mp4"
                break
            fermer_phrase()
            phrase_courante = [l[1:].strip()]

        else:
            # Suite d'une phrase multi-lignes (ex: "🎶 mg", "Mba omeo j'aime...")
            if phrase_courante is not None:
                suite_low = suite.lower()
                est_suite_profil = suite_low.startswith("http") and not est_lien_contenu(suite)
                est_suite_media_suspect = suite_low.endswith(EXTENSIONS_OK) and ("@" not in l) and (not l.startswith("🎶"))
                if est_suite_profil or est_suite_media_suspect:
                    a_des_phrases_apres = any(x.startswith("-") and x[1:].strip() for x in reste_lignes[i_rel:])
                    statut_ph = "a des phrases (-)" if a_des_phrases_apres else "n'a AUCUNE phrase (-)"
                    incoherence_detectee = (
                        f"ligne suspecte '{l}' suivie de '{suite}' (oubli probable de '**' avant un nouvel artiste, qui {statut_ph})"
                    )
                    break
                phrase_courante.append(l)
            else:
                a_des_phrases_apres = any(x.startswith("-") and x[1:].strip() for x in reste_lignes[i_rel:])
                statut_ph = "a des phrases (-)" if a_des_phrases_apres else "n'a AUCUNE phrase (-)"
                incoherence_detectee = (
                    f"ligne non reconnue '{l}' (oubli probable de '**' avant un nouvel artiste, qui {statut_ph})"
                )
                break

    if incoherence_detectee:
        a_des_phrases_bloc = any(l.startswith("-") and l[1:].strip() for l in reste_lignes) or phrases_orphelines
        statut_global = "a des phrases (-)" if a_des_phrases_bloc else "n'a AUCUNE phrase (-)"
        alertes_incoherences.append((
            nb_deja, nom,
            f"[{nb_deja} contenu(s)] '{nom}' : {incoherence_detectee} -> ce bloc {statut_global}, rien enregistré."
        ))
        continue

    fermer_phrase()
    if contenu_courant is not None:
        contenus_artiste.append(contenu_courant)

    if not contenus_artiste:
        a_des_phrases_bloc = any(l.startswith("-") and l[1:].strip() for l in reste_lignes)
        statut_global = "a des phrases (-)" if a_des_phrases_bloc else "n'a AUCUNE phrase (-)"
        alertes_sans_video.append((
            nb_deja, nom,
            f"[{nb_deja} contenu(s)] '{nom}' : aucune vidéo (.mp4/.jpg) trouvée ({statut_global})."
        ))
        continue

    videos_valides = 0
    for ct in contenus_artiste:
        if not os.path.isfile(ct["fichier"]):
            alertes_absents.append((
                nb_deja, nom,
                f"[{nb_deja} contenu(s)] '{nom}' : fichier '{ct['nom_fichier']}' absent dans le dossier 'nouveaux'."
            ))

        if not ct["phrases"]:
            alertes_sans_phrase.append((
                nb_deja, nom,
                f"[{nb_deja} contenu(s)] '{nom}' : vidéo '{ct['nom_fichier']}' ignorée (AUCUNE phrase '-' sous elle)."
            ))
            continue

        deja_en_bd, a_nouvelles_phrases, lien_ajoute = verifier_deja_enregistre(
            cur, artiste_id_bd, ct["fichier"], ct["phrases"], ct["lien_contenu"], table_phrases
        )

        if deja_en_bd:
            details = []
            if a_nouvelles_phrases:
                details.append("nouvelles phrases détectées")
            if lien_ajoute:
                details.append("lien_contenu ajouté en BD")
            suffixe = f" ({', '.join(details)})" if details else ""
            alertes_deja_enregistres.append((
                nb_deja, nom,
                f"[{nb_deja} contenu(s) au total en BD] '{nom}' : '{ct['nom_fichier']}' existe déjà en BD{suffixe}."
            ))

        entrees_finales.append({
            "nom": nom,
            "ecriture": ecriture,
            "lien_fb": lien_fb,
            "fichier": ct["fichier"],
            "lien_contenu": ct["lien_contenu"],
            "phrases": ct["phrases"],
        })
        videos_valides += 1

    tag_ecriture = f" [écriture: {ecriture}]" if ecriture != "0" else ""
    bilans_artistes.append((
        nb_deja, nom,
        f"👤 [{nb_deja} contenu(s) en BD] {nom}{tag_ecriture} -> +{videos_valides} vidéo(s) prête(s) à ajouter"
    ))

conn.commit()
conn.close()

bilans_artistes.sort(key=lambda x: (x[0], x[1].lower()))
for _, _, ligne_bilan in bilans_artistes:
    print(ligne_bilan)

lignes_py = [
    f'PAGE_CODE = "{PAGE_CODE}"',
    f'TABLE_PHRASES = "{table_phrases}"\n',
    "nouveaux_artistes = ["
]

for item in entrees_finales:
    lignes_py.append("    {")
    lignes_py.append(f'        "nom": {json.dumps(item["nom"], ensure_ascii=False)},')
    lignes_py.append(f'        "ecriture": {json.dumps(item["ecriture"], ensure_ascii=False)},')
    lignes_py.append(f'        "lien_fb": {json.dumps(item["lien_fb"], ensure_ascii=False)},')
    lignes_py.append(f'        "fichier": r"{item["fichier"]}",')
    lignes_py.append(f'        "lien_contenu": {json.dumps(item["lien_contenu"], ensure_ascii=False)},')
    lignes_py.append(f'        "phrases": {json.dumps(item["phrases"], ensure_ascii=False)}')
    lignes_py.append("    },")

lignes_py.append("]\n")

with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
    f.write("\n".join(lignes_py))


def afficher_categorie(titre, liste):
    if liste:
        liste.sort(key=lambda x: (x[0], x[1].lower()))
        print(f"\n=== {titre} ({len(liste)}) ===")
        for _, _, msg in liste:
            print(f"  - {msg}")


afficher_categorie("⏭️ DÉJÀ ENREGISTRÉS EN BD", alertes_deja_enregistres)
afficher_categorie("🎬 ARTISTES SANS AUCUNE VIDÉO", alertes_sans_video)
afficher_categorie("⚠️ VIDÉOS IGNORÉES (SANS PHRASE '-')", alertes_sans_phrase)
afficher_categorie("🚫 BLOCS IGNORÉS / INCOHÉRENCES (**)", alertes_incoherences)
afficher_categorie("📁 FICHIERS ABSENTS SUR LE DISQUE", alertes_absents)

print(f"\n✅ Terminé : {len(entrees_finales)} nouvelle(s) vidéo(s) pour '{PAGE_CODE}' (table '{table_phrases}')")