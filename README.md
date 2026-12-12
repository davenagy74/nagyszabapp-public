# NagyszabApp

NagyszabApp is a Hungarian-language Flask application for tracking household and small-business cash flow in a shared ledger. It combines manual entries with imports from selected Hungarian OTP Bank and Revolut statement formats.

**Portfolio preview.** Use synthetic data in an isolated local environment. Access controls and financial reconciliation are incomplete. Keep the application off public networks.

## Features

- Record income, expenses and cash withdrawals across bank accounts and cash wallets. Browse transactions by month and export a semicolon-delimited UTF-8 CSV.
- Parse text-based OTP PDF statements, OTP CSV files and Revolut CSV files. A SHA-256 digest detects repeat uploads of identical files.
- Recognize selected ATM withdrawals and Revolut top-ups as paired transfers. An OTP closing balance can trigger an automatic adjustment.
- Match transaction descriptions against a local keyword dictionary. Approving a category can save a keyword and reclassify similar uncategorized entries.
- Review spending by recorder and category, plus net balances by owner, in three interactive doughnut charts.
- Manage a shared shopping checklist. Sign in with a password and edit profile credentials.

## Architecture

Flask renders Jinja templates and exposes a small set of endpoints for browser requests. A request hook checks the signed session before granting access to ledger pages and APIs. All authenticated users share the same data.

| Component | Responsibility |
| --- | --- |
| `app.py` | Routes, session checks, Werkzeug password hashing, SQLAlchemy models, statement parsing, aggregation and CSV export |
| `ai_helpers.py` | Experimental Hugging Face requests and optional local image recognition |
| `templates/` and `static/css/` | Hungarian UI, JavaScript, Bootstrap, Chart.js and Driver.js |
| `penzugyek.db` | Local SQLite database created at startup and excluded from version control |

The seven models store transactions, categories, users, wallets, keyword rules, shopping items and statement digests. Several relationships rely on names. Renaming a user can leave older entries associated with the previous name.

## Local preview

Use Python 3.10 or later. These commands assume a POSIX shell in the project directory.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
unset HUGGINGFACE_API_TOKEN HF_TOKEN
```

The signing key is required. A missing or blank value stops startup before database initialization. The command above generates a fresh key for this shell. Changing it invalidates existing sessions. `.env.example` lists the variables with empty values. The application reads the process environment directly.

### First account

Startup creates tables, wallets and keyword rules. A fresh database has no user and the UI has no public registration flow. For a disposable demo, start `python -m flask --app app shell` and enter the following once. The sample name matches an existing wallet owner. Choose a unique demo password at the hidden prompt.

```python
from getpass import getpass
from werkzeug.security import generate_password_hash
from app import db, Felhasznalo

password = getpass("Demo password: ")
if password.strip() and not Felhasznalo.query.filter_by(felhasznalonev="ferj").first():
    db.session.add(Felhasznalo(felhasznalonev="ferj", jelszo_hash=generate_password_hash(password)))
    db.session.commit()

del password
exit()
```

Run `python app.py` and open [the local sign-in page](http://127.0.0.1:5001/login). Debug mode is off. Browser assets load from a third-party CDN.

## Experimental AI and OCR

Local keyword matching works independently of remote inference. Leave **both** `HUGGINGFACE_API_TOKEN` and its fallback `HF_TOKEN` unset to disable remote requests.

- **Category suggestions** target Mistral-7B-Instruct-v0.2. A known JSON parsing bug currently blocks the normal request. The intended request sends a transaction description and category names to Hugging Face.
- **Shopping-list recognition** can send the entire uploaded image to Hugging Face for moondream2 inference. The local fallback requires Pillow, pytesseract, the Tesseract executable and Hungarian language data. These prerequisites are not all covered by `requirements.txt`.

Remote availability and accuracy are unverified. Keep real statements, personal photos and credentials out of demos.

## Known limitations

- Authentication does not enforce owner or administrator permissions. CSRF protection and upload limits are missing. Some GET requests change stored data.
- OTP parsing can duplicate the final PDF entry. Automatic adjustments can mask discrepancies. Overlapping statements can duplicate transactions.
- Amounts are treated as whole forints. Revolut fractions are truncated and currency is ignored. Transfers can inflate spending totals.
- Monthly figures show net movement. Two spending charts use the full history. The chart color loop can stall with many categories.
- Replacing the shopping list can erase existing items before recognition succeeds.

See the [development roadmap](ROADMAP.md) for priorities and verification criteria.
