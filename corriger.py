import os
import sqlite3

# ======================= CONFIG =======================
DB_PATH = "bm.db"
TABLE_NAME = "artistes"
COLUMN_NAME = "nom_mention"
# ======================================================


def main():
    if not os.path.isfile(DB_PATH):
        print(f"❌ Base '{DB_PATH}' introuvable dans le dossier courant.")
        return

    try:
        conn = sqlite3.connect(DB_PATH, timeout=5.0)
        cur = conn.cursor()

        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if TABLE_NAME not in tables:
            print(f"❌ Table '{TABLE_NAME}' introuvable dans '{DB_PATH}'.")
            conn.close()
            return

        cols = [c[1] for c in cur.execute(f"PRAGMA table_info({TABLE_NAME})").fetchall()]
        if COLUMN_NAME in cols:
            print(f"ℹ️ La colonne '{COLUMN_NAME}' existe déjà dans '{TABLE_NAME}'. Rien à faire.")
        else:
            cur.execute(f"ALTER TABLE {TABLE_NAME} ADD COLUMN {COLUMN_NAME} TEXT DEFAULT ''")
            conn.commit()
            print(f"✓ Colonne '{COLUMN_NAME}' ajoutée avec succès dans '{TABLE_NAME}' ({DB_PATH}) !")

        nb_total = cur.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}").fetchone()[0]
        nb_renseignes = cur.execute(
            f"SELECT COUNT(*) FROM {TABLE_NAME} WHERE TRIM(COALESCE({COLUMN_NAME}, '')) != ''"
        ).fetchone()[0]
        print(f"📊 Total artistes : {nb_total} | Avec '{COLUMN_NAME}' rempli : {nb_renseignes}")

        conn.close()
    except Exception as e:
        print(f"❌ Erreur SQLite : {e}")


if __name__ == "__main__":
    main()