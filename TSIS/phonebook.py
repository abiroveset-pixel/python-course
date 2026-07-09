import csv
import json
from connect import get_connection


PAGE_SIZE = 5


def ensure_schema():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS groups (
            id SERIAL PRIMARY KEY,
            name VARCHAR(50) UNIQUE NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS phonebook (
            id SERIAL PRIMARY KEY,
            first_name VARCHAR(100) NOT NULL,
            email VARCHAR(100),
            birthday DATE,
            group_id INTEGER REFERENCES groups(id),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS phones (
            id SERIAL PRIMARY KEY,
            contact_id INTEGER REFERENCES phonebook(id) ON DELETE CASCADE,
            phone VARCHAR(20) UNIQUE NOT NULL,
            type VARCHAR(10) CHECK (type IN ('home','work','mobile'))
        )
        """
    )
    for name in ["Family", "Friend", "Work", "Other"]:
        cur.execute("INSERT INTO groups(name) VALUES (%s) ON CONFLICT (name) DO NOTHING", (name,))
    conn.commit()
    cur.close()
    conn.close()


def ensure_group(cur, group_name):
    if not group_name:
        return None
    cur.execute("SELECT id FROM groups WHERE name = %s", (group_name,))
    r = cur.fetchone()
    if r:
        return r[0]
    cur.execute("INSERT INTO groups(name) VALUES (%s) RETURNING id", (group_name,))
    return cur.fetchone()[0]


def insert_or_update_contact(conn, cur, contact, overwrite=False):
    first_name = contact.get("first_name")
    email = contact.get("email")
    birthday = contact.get("birthday")
    group = contact.get("group")
    phones = contact.get("phones", [])

    cur.execute("SELECT id FROM phonebook WHERE first_name = %s", (first_name,))
    row = cur.fetchone()
    if row and not overwrite:
        return row[0]

    gid = ensure_group(cur, group) if group else None

    if row and overwrite:
        cid = row[0]
        cur.execute(
            "UPDATE phonebook SET email = %s, birthday = %s, group_id = %s WHERE id = %s",
            (email, birthday, gid, cid),
        )
        cur.execute("DELETE FROM phones WHERE contact_id = %s", (cid,))
    else:
        cur.execute(
            "INSERT INTO phonebook(first_name, email, birthday, group_id) VALUES (%s, %s, %s, %s) RETURNING id",
            (first_name, email, birthday, gid),
        )
        cid = cur.fetchone()[0]

    for ph in phones:
        phone_value = ph.get("phone")
        if not phone_value:
            continue
        cur.execute(
            "INSERT INTO phones(contact_id, phone, type) VALUES (%s, %s, %s) ON CONFLICT (phone) DO NOTHING",
            (cid, phone_value, ph.get("type")),
        )

    return cid


def to_text(value):
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def export_json(path):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT p.id, p.first_name, p.email, p.birthday, p.created_at, g.name AS group_name,
               ph.phone, ph.type
        FROM phonebook p
        LEFT JOIN groups g ON p.group_id = g.id
        LEFT JOIN phones ph ON ph.contact_id = p.id
        ORDER BY p.first_name
        """
    )
    rows = cur.fetchall()
    data = {}
    for r in rows:
        cid = r[0]
        if cid not in data:
            data[cid] = {
                "first_name": r[1],
                "email": r[2],
                "birthday": to_text(r[3]),
                "created_at": to_text(r[4]),
                "group": r[5],
                "phones": [],
            }
        if r[6]:
            data[cid]["phones"].append({"phone": r[6], "type": r[7]})

    with open(path, "w", encoding="utf-8") as f:
        json.dump(list(data.values()), f, ensure_ascii=False, indent=2)

    cur.close()
    conn.close()
    print("Exported", len(data), "contacts to", path)


def import_json(path):
    with open(path, "r", encoding="utf-8") as f:
        items = json.load(f)

    conn = get_connection()
    cur = conn.cursor()
    inserted = 0
    for item in items:
        first_name = item.get("first_name")
        cur.execute("SELECT id FROM phonebook WHERE first_name = %s", (first_name,))
        exists = cur.fetchone()
        overwrite = False
        if exists:
            ans = input(f"Contact '{first_name}' exists — [s]kip/[o]verwrite? ").strip().lower()
            if ans.startswith("o"):
                overwrite = True
            else:
                print("Skipping", first_name)
                continue

        insert_or_update_contact(conn, cur, item, overwrite=overwrite)
        inserted += 1

    conn.commit()
    cur.close()
    conn.close()
    print("Imported", inserted, "contacts from", path)


def import_csv(path):
    conn = get_connection()
    cur = conn.cursor()
    inserted = 0
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            contact = {
                "first_name": row.get("first_name") or row.get("name"),
                "email": row.get("email"),
                "birthday": row.get("birthday") or None,
                "group": row.get("group") or row.get("category"),
                "phones": [],
            }
            phone = row.get("phone")
            ptype = row.get("phone_type") or row.get("type")
            if phone:
                contact["phones"].append({"phone": phone, "type": ptype})

            insert_or_update_contact(conn, cur, contact, overwrite=False)
            inserted += 1

    conn.commit()
    cur.close()
    conn.close()
    print("Imported", inserted, "rows from", path)


def list_contacts(filter_group=None, search_email=None, sort_by="name", page=0, page_size=PAGE_SIZE):
    conn = get_connection()
    cur = conn.cursor()

    order = "p.first_name"
    if sort_by == "birthday":
        order = "p.birthday NULLS LAST"
    elif sort_by == "date":
        order = "p.created_at"

    params = []
    where = []
    if filter_group:
        where.append("g.name = %s")
        params.append(filter_group)
    if search_email:
        where.append("p.email ILIKE %s")
        params.append("%" + search_email + "%")

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    sql = f"""
    SELECT p.id, p.first_name, p.email, p.birthday, p.created_at, g.name AS group_name,
           string_agg(ph.phone || ' (' || ph.type || ')', '; ') AS phones
    FROM phonebook p
    LEFT JOIN groups g ON p.group_id = g.id
    LEFT JOIN phones ph ON ph.contact_id = p.id
    {where_sql}
    GROUP BY p.id, g.name
    ORDER BY {order}
    LIMIT %s OFFSET %s
    """

    params.extend([page_size, page * page_size])
    cur.execute(sql, params)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


def search_contacts(query):
    if not query:
        return []
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT DISTINCT p.id, p.first_name, p.email, p.birthday, ph.phone
        FROM phonebook p
        LEFT JOIN phones ph ON ph.contact_id = p.id
        WHERE p.first_name ILIKE %s
           OR p.email ILIKE %s
           OR ph.phone ILIKE %s
        ORDER BY p.first_name
        """,
        (f"%{query}%", f"%{query}%", f"%{query}%"),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


def add_contact():
    name = input("Contact name: ").strip()
    email = input("Email: ").strip() or None
    birthday = input("Birthday (YYYY-MM-DD): ").strip() or None
    group = input("Group: ").strip() or None
    phone = input("Phone: ").strip() or None
    ptype = input("Phone type (home/work/mobile): ").strip() or "mobile"

    if not name:
        print("Name is required")
        return

    conn = get_connection()
    cur = conn.cursor()
    gid = ensure_group(cur, group) if group else None
    cur.execute(
        "INSERT INTO phonebook(first_name, email, birthday, group_id) VALUES (%s, %s, %s, %s) RETURNING id",
        (name, email, birthday, gid),
    )
    cid = cur.fetchone()[0]
    if phone:
        cur.execute(
            "INSERT INTO phones(contact_id, phone, type) VALUES (%s, %s, %s) ON CONFLICT (phone) DO NOTHING",
            (cid, phone, ptype),
        )
    conn.commit()
    cur.close()
    conn.close()
    print("Contact added")


def update_contact():
    name = input("Contact name to update: ").strip()
    if not name:
        print("Name is required")
        return

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM phonebook WHERE first_name = %s", (name,))
    row = cur.fetchone()
    if not row:
        print("Contact not found")
        cur.close()
        conn.close()
        return

    cid = row[0]
    new_name = input("New name (leave blank to keep): ").strip() or None
    new_email = input("New email (leave blank to keep): ").strip() or None
    new_birthday = input("New birthday (YYYY-MM-DD, leave blank to keep): ").strip() or None
    new_group = input("New group (leave blank to keep): ").strip() or None

    if new_name is None and new_email is None and new_birthday is None and new_group is None:
        print("Nothing to update")
        cur.close()
        conn.close()
        return

    if new_name:
        cur.execute("UPDATE phonebook SET first_name = %s WHERE id = %s", (new_name, cid))
    if new_email is not None:
        cur.execute("UPDATE phonebook SET email = %s WHERE id = %s", (new_email, cid))
    if new_birthday is not None:
        cur.execute("UPDATE phonebook SET birthday = %s WHERE id = %s", (new_birthday, cid))
    if new_group:
        gid = ensure_group(cur, new_group)
        cur.execute("UPDATE phonebook SET group_id = %s WHERE id = %s", (gid, cid))

    conn.commit()
    cur.close()
    conn.close()
    print("Contact updated")


def delete_contact():
    name = input("Contact name to delete: ").strip()
    if not name:
        print("Name is required")
        return

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM phonebook WHERE first_name = %s", (name,))
    conn.commit()
    cur.close()
    conn.close()
    print("Contact deleted")


def run_console():
    ensure_schema()
    page = 0
    filter_group = None
    search_email = None
    sort_by = "name"

    while True:
        print("\n========== PHONEBOOK ==========")
        print("1. Add contact")
        print("2. Show contacts")
        print("3. Search")
        print("4. Filter by group")
        print("5. Sort")
        print("6. Export JSON")
        print("7. Import JSON")
        print("8. Import CSV")
        print("9. Add phone")
        print("10. Move group")
        print("11. Update contact")
        print("12. Delete contact")
        print("0. Exit")
        cmd = input("Choose option: ").strip().lower()
        if cmd in ("0", "quit", "exit"):
            break
        if cmd in ("2", "list", "show"):
            page = 0
            rows = list_contacts(filter_group, search_email, sort_by, page)
            if not rows:
                print("No contacts found")
            else:
                for r in rows:
                    print(f"{r[1]} | {r[2]} | {r[3]} | {r[6]}")
        elif cmd == "next":
            page += 1
            rows = list_contacts(filter_group, search_email, sort_by, page)
            if not rows:
                print("No more pages")
                page -= 1
            else:
                for r in rows:
                    print(f"{r[1]} | {r[2]} | {r[3]} | {r[6]}")
        elif cmd == "prev":
            if page > 0:
                page -= 1
            rows = list_contacts(filter_group, search_email, sort_by, page)
            if not rows:
                print("No contacts found")
            else:
                for r in rows:
                    print(f"{r[1]} | {r[2]} | {r[3]} | {r[6]}")
        elif cmd in ("3", "search"):
            q = input("Search term (name/email/phone): ").strip()
            for row in search_contacts(q):
                print(row)
        elif cmd in ("4", "filter"):
            g = input("Group (Family/Work/Friend/Other or blank to clear): ").strip()
            filter_group = g if g else None
            print("Filter set to", filter_group)
        elif cmd in ("5", "sort"):
            s = input("Sort by (name/birthday/date): ").strip().lower()
            if s in ("name", "birthday", "date"):
                sort_by = s
            print("Sort set to", sort_by)
        elif cmd in ("6", "export"):
            path = input("Export path (contacts.json): ").strip() or "contacts.json"
            export_json(path)
        elif cmd in ("7", "import"):
            path = input("Import JSON path: ").strip()
            if path:
                import_json(path)
        elif cmd in ("8", "csv"):
            path = input("CSV path: ").strip() or "contacts.csv"
            import_csv(path)
        elif cmd in ("1", "add", "addcontact"):
            add_contact()
        elif cmd in ("9", "addphone"):
            name = input("Contact name: ").strip()
            phone = input("Phone: ").strip()
            ptype = input("Type (home/work/mobile): ").strip()
            conn = get_connection()
            cur = conn.cursor()
            cur.execute("SELECT id FROM phonebook WHERE first_name = %s", (name,))
            row = cur.fetchone()
            if not row:
                print("Contact not found")
            else:
                cur.execute(
                    "INSERT INTO phones(contact_id, phone, type) VALUES (%s, %s, %s) ON CONFLICT (phone) DO NOTHING",
                    (row[0], phone, ptype),
                )
                conn.commit()
                print("Phone added")
            cur.close()
            conn.close()
        elif cmd in ("10", "move"):
            name = input("Contact name: ").strip()
            grp = input("New group: ").strip()
            conn = get_connection()
            cur = conn.cursor()
            gid = ensure_group(cur, grp)
            cur.execute("UPDATE phonebook SET group_id = %s WHERE first_name = %s", (gid, name))
            conn.commit()
            cur.close()
            conn.close()
            print("Moved")
        elif cmd in ("11", "update"):
            update_contact()
        elif cmd in ("12", "delete"):
            delete_contact()
        else:
            print("Unknown command")


if __name__ == "__main__":
    print("Phonebook console. Type \"list\" to view contacts.")
    run_console()
