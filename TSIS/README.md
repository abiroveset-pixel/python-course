# TSIS1 PhoneBook — Extended Contact Management

Files added:

- `phonebook.py` — console application (list/search/filter/sort/pagination/export/import)
- `connect.py`, `config.py` — DB connection helpers
- `contacts.csv` — sample CSV for import
- `requirements.txt` — Python deps

Quick start:

1. Edit `config.py` to match your Postgres credentials.
2. Apply `schema.sql` and `procedures.sql` to your database (they already contain required objects).
3. Install deps:

```bash
pip install -r requirements.txt
```

4. Run the console:

```bash
python phonebook.py
```
