import sqlite3


def exporter_tous_les_liens():
    db_path = "pages_collecter_artistes2.db"
    fichier_sortie = "liens-general2.txt"

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    cur = conn.execute("""
        SELECT nom, url
        FROM pages
        WHERE url IS NOT NULL AND TRIM(url) != ''
    """)

    lignes_sortie = []
    count = 0
    urls_vues = set()

    for item in cur:
        nom = (item["nom"] or "").strip()
        url = (item["url"] or "").strip()

        if url in urls_vues:
            print(f"⚠️ DOUBLON détecté : {nom} ({url})")
            continue
        urls_vues.add(url)

        # Format : nom, lien, ligne vide
        lignes_sortie.append(nom)
        lignes_sortie.append(url)
        lignes_sortie.append("")

        count += 1

    conn.close()

    if not lignes_sortie:
        print("Aucun lien trouvé dans la base de données")
        return

    with open(fichier_sortie, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes_sortie))

    print(f"✅ {count} liens exportés dans {fichier_sortie}")


if __name__ == "__main__":
    exporter_tous_les_liens()