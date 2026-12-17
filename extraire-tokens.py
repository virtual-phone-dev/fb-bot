import os
import re
import json

FICHIER_SOURCE = "extraire-tokens.txt"
FICHIER_SORTIE = "ajouter-page.txt"


def numero_ligne(texte, pos):
    return texte.count("\n", 0, pos) + 1


def extraire_par_regex(bloc_texte):
    m_nom = re.search(r'"(?:name|nom)"\s*:\s*"([^"]*)"', bloc_texte, re.IGNORECASE)
    nom = m_nom.group(1).strip() if m_nom else ""

    m_id = re.search(r'"(?:id|page_id)"\s*:\s*"([^"]*)"', bloc_texte, re.IGNORECASE)
    page_id = m_id.group(1).strip() if m_id else ""

    m_token = re.search(r'"(?:access_token|token)"\s*:\s*"([^"]*)"', bloc_texte, re.IGNORECASE)
    token = m_token.group(1).strip() if m_token else ""
    return nom, page_id, token


def analyser_zone_hors_bloc(zone, pos_debut_zone, contenu_complet, corrections, sauvetages_regex, incoherences, est_entre_blocs):
    if not zone:
        return []

    recuperes = []
    # Vérifie s'il y a une accolade '{' non fermée dans cette zone
    if "{" in zone:
        pos_acc = zone.index("{")
        avant_acc = zone[:pos_acc]
        zone_acc = zone[pos_acc:]
        l_deb = numero_ligne(contenu_complet, pos_debut_zone + pos_acc)
        l_fin = numero_ligne(contenu_complet, pos_debut_zone + len(zone))
        nom, page_id, token = extraire_par_regex(zone_acc)
        if nom or page_id:
            sauvetages_regex.append(
                f"Lignes {l_deb}-{l_fin} : accolade '}}' manquante -> bloc récupéré par Regex "
                f"(name='{nom}', id='{page_id}', token={'oui' if token else 'vide'})"
            )
            recuperes.append((nom, page_id, token, l_deb, l_fin))
        else:
            incoherences.append(f"Lignes {l_deb}-{l_fin} : accolade '{{' non fermée sans données exploitables.")
        zone_a_verifier = avant_acc
    else:
        zone_a_verifier = zone

    # Retire commentaires '#', crochets de liste '[', ']', espaces
    sans_comm = re.sub(r"(?m)#.*$", "", zone_a_verifier).strip()
    if est_entre_blocs:
        if sans_comm == "":
            l_virg = numero_ligne(contenu_complet, pos_debut_zone + len(zone))
            corrections.append(f"Ligne {l_virg} : virgule ',' manquante entre '}}' et '{{' -> ajoutée automatiquement.")
        elif sans_comm != ",":
            reste = sans_comm.strip(",").strip()
            if reste:
                l_deb = numero_ligne(contenu_complet, pos_debut_zone)
                l_fin = numero_ligne(contenu_complet, pos_debut_zone + len(zone_a_verifier))
                incoherences.append(f"Lignes {l_deb}-{l_fin} : texte inattendu hors bloc ignoré : {reste!r}")
    else:
        reste = sans_comm.strip("[] ,\n\r\t")
        if reste:
            l_deb = numero_ligne(contenu_complet, pos_debut_zone)
            l_fin = numero_ligne(contenu_complet, pos_debut_zone + len(zone_a_verifier))
            incoherences.append(f"Lignes {l_deb}-{l_fin} : texte inattendu hors bloc ignoré : {reste!r}")

    return recuperes


def extraire_tokens():
    if not os.path.isfile(FICHIER_SOURCE):
        exemple = (
            "# Colle tes blocs de pages au format JSON ici :\n"
            "{\n"
            '    "name": "Blue Music Moçambique",\n'
            '    "id": "1305751552613796",\n'
            '    "access_token": ""\n'
            "},\n"
        )
        with open(FICHIER_SOURCE, "w", encoding="utf-8") as f:
            f.write(exemple)
        print(f"📝 '{FICHIER_SOURCE}' créé ! Colle tes tokens à l'intérieur et relance le script.\n")
        return

    with open(FICHIER_SOURCE, "r", encoding="utf-8-sig") as f:
        contenu = f.read()

    if not contenu.strip():
        print(f"⚠️ Le fichier '{FICHIER_SOURCE}' est vide.")
        return

    pages_extraites = []   # (nom, page_id, token, l_deb, l_fin)
    corrections = []       # petites corrections auto (virgules...)
    sauvetages_regex = []  # endroits où le JSON était cassé et deviné par Regex
    incoherences = []

    matches = list(re.finditer(r"\{([^{}]*)\}", contenu))
    prev_end = 0

    for idx_m, m in enumerate(matches):
        zone_avant = contenu[prev_end:m.start()]
        recs = analyser_zone_hors_bloc(
            zone_avant, prev_end, contenu,
            corrections, sauvetages_regex, incoherences,
            est_entre_blocs=(idx_m > 0)
        )
        pages_extraites.extend(recs)

        l_deb = numero_ligne(contenu, m.start())
        l_fin = numero_ligne(contenu, m.end())
        bloc_brut = m.group(0)
        bloc_sans_virg_fin = re.sub(r",\s*\}", "\n}", bloc_brut)

        try:
            obj = json.loads(bloc_brut)
            nom = str(obj.get("name") or obj.get("nom") or "").strip()
            page_id = str(obj.get("id") or obj.get("page_id") or "").strip()
            token = str(obj.get("access_token") or obj.get("token") or "").strip()
            pages_extraites.append((nom, page_id, token, l_deb, l_fin))
        except json.JSONDecodeError:
            try:
                obj = json.loads(bloc_sans_virg_fin)
                nom = str(obj.get("name") or obj.get("nom") or "").strip()
                page_id = str(obj.get("id") or obj.get("page_id") or "").strip()
                token = str(obj.get("access_token") or obj.get("token") or "").strip()
                corrections.append(
                    f"Lignes {l_deb}-{l_fin} ('{nom or page_id}') : virgule en trop avant '}}' -> nettoyée."
                )
                pages_extraites.append((nom, page_id, token, l_deb, l_fin))
            except json.JSONDecodeError as e:
                ligne_err = l_deb + e.lineno - 1
                nom, page_id, token = extraire_par_regex(bloc_brut)
                sauvetages_regex.append(
                    f"Lignes {l_deb}-{l_fin} (erreur JSON ligne {ligne_err} : {e.msg}) -> "
                    f"deviné par Regex : name='{nom}', id='{page_id}', token={'oui' if token else 'vide'}"
                )
                if nom or page_id:
                    pages_extraites.append((nom, page_id, token, l_deb, l_fin))

        prev_end = m.end()

    # Vérifie ce qu'il reste après le dernier '}'
    zone_fin = contenu[prev_end:]
    recs_fin = analyser_zone_hors_bloc(
        zone_fin, prev_end, contenu,
        corrections, sauvetages_regex, incoherences,
        est_entre_blocs=False
    )
    pages_extraites.extend(recs_fin)

    lignes_sortie = [
        "# Format généré automatiquement par extraire-tokens.py",
        "# Renseigne le 'page_code' (ex: bmcg, bmbj...) pour les pages que tu veux créer/mettre à jour.",
        "# Laisse le 'page_code' vide (ou non renseigné) si tu ne veux pas encore créer la page.\n",
        "PAGES_A_AJOUTER = ["
    ]

    ids_vus = {}
    noms_vus = {}
    nb_extraits = 0

    for idx, (nom, page_id, token, l_deb, l_fin) in enumerate(pages_extraites, start=1):
        if not nom or not page_id:
            incoherences.append(
                f"Bloc #{idx} (lignes {l_deb}-{l_fin}) : 'name' ou 'id' manquant (Nom: '{nom}', ID: '{page_id}')."
            )
            continue

        if page_id in ids_vus:
            incoherences.append(
                f"Doublon d'ID '{page_id}' aux lignes {l_deb}-{l_fin} ('{nom}') — déjà vu aux lignes {ids_vus[page_id]}."
            )
        else:
            ids_vus[page_id] = f"{l_deb}-{l_fin}"

        cle_nom = nom.lower()
        if cle_nom in noms_vus:
            incoherences.append(
                f"Doublon de nom '{nom}' aux lignes {l_deb}-{l_fin} — déjà vu aux lignes {noms_vus[cle_nom]}."
            )
        else:
            noms_vus[cle_nom] = f"{l_deb}-{l_fin}"

        lignes_sortie.append("    {")
        lignes_sortie.append(f'        "page_code": "",  # {nom}')
        lignes_sortie.append(f'        "nom_page": {json.dumps(nom, ensure_ascii=False)},')
        lignes_sortie.append(f'        "page_id": {json.dumps(page_id, ensure_ascii=False)},')
        lignes_sortie.append(f'        "access_token": {json.dumps(token, ensure_ascii=False)}')
        lignes_sortie.append("    },")
        nb_extraits += 1

    lignes_sortie.append("]\n")

    with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes_sortie))

    # ============================ AFFICHAGE ============================
    if sauvetages_regex:
        print(f"🧠 SAUVETAGES PAR INTELLIGENCE / REGEX ({len(sauvetages_regex)}) — À VÉRIFIER :")
        for s in sauvetages_regex:
            print(f"  - {s}")
        print()

    if corrections:
        print(f"🔧 PETITES CORRECTIONS AUTOMATIQUES ({len(corrections)}) :")
        for c in corrections:
            print(f"  - {c}")
        print()

    if incoherences:
        print(f"⚠️ INCOHÉRENCES DÉTECTÉES ({len(incoherences)}) :")
        for inc in incoherences:
            print(f"  - {inc}")
        print()

    print(f"✅ {nb_extraits} page(s) extraite(s) dans '{FICHIER_SORTIE}' !")


if __name__ == "__main__":
    extraire_tokens()