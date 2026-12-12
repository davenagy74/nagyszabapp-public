#!/usr/bin/env python3
import os
from flask import Flask, render_template, request, redirect, url_for, session, Response, flash
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
import io
import csv
import pdfplumber
import re
import hashlib

try:
    from ai_helpers import ai_suggest_category, ai_ocr_bevasarlo
except ImportError:
    ai_suggest_category = None
    ai_ocr_bevasarlo = None

basedir = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "").strip()
if not app.secret_key:
    raise RuntimeError("Set SECRET_KEY to a random secret before starting NagyszabApp.")

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'penzugyek.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

class Tranzakcio(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    datum = db.Column(db.DateTime, default=datetime.utcnow)
    osszeg = db.Column(db.Integer, nullable=False)
    tipus = db.Column(db.String(20), nullable=False)
    kategoria = db.Column(db.String(50), nullable=False)
    kassza = db.Column(db.String(50), nullable=False)
    megjegyzes = db.Column(db.String(200))
    rogzitette = db.Column(db.String(50), nullable=False, default='Rendszer')

class Kategoria(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nev = db.Column(db.String(50), unique=True, nullable=False)
    szin = db.Column(db.String(20), default='#14ff00')

class Felhasznalo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    felhasznalonev = db.Column(db.String(50), unique=True, nullable=False)
    jelszo_hash = db.Column(db.String(200), nullable=False)
    szin = db.Column(db.String(20), default='#14ff00')

class Kassza(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nev = db.Column(db.String(50), unique=True, nullable=False)
    tipus = db.Column(db.String(50), nullable=False) # 'Készpénz', 'Bankszámla' stb.
    tulajdonos = db.Column(db.String(50), nullable=False)

class KategoriaKulcsszo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    kulcsszo = db.Column(db.String(100), unique=True, nullable=False)
    kategoria_nev = db.Column(db.String(50), nullable=False)

class BevasarloTetel(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nev = db.Column(db.String(100), nullable=False)
    pipa = db.Column(db.Boolean, default=False)
    datum = db.Column(db.DateTime, default=datetime.utcnow)

class FeltoltottKivonat(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hash = db.Column(db.String(64), unique=True, nullable=False)
    feltoltes_ideje = db.Column(db.DateTime, default=datetime.utcnow)

alap_kategoriak_lista = [
    'Fizetés', 'Rezsi', 'Élelmiszer', 'Bevásárlás', 'Étterem/Rendelés',
    'Szórakozás', 'Autó', 'Átvezetés', 'Megtakarítás', 'Importált'
]
# Neon kategória színek - auto-hozzárendeléshez
NEON_KAT_COLORS = [
    '#ff0090',  # neon pink
    '#00ffff',  # cián
    '#ffb000',  # amber
    '#ff3333',  # neon piros
    '#bf00ff',  # neon lila
    '#ff6600',  # neon narancs
    '#00ff44',  # neon lime
    '#ff00ff',  # magenta
    '#00ccff',  # ég kék
    '#ffff00',  # neon sárga
    '#ff0055',  # neon bíbor
    '#00ff99',  # neon menta
]

with app.app_context():
    db.create_all()
    # Alap kasszák biztosítása (különösen: vallalkozas) – csak ha hiányoznak.
    def _ensure_kassza(nev: str, tipus: str, tulajdonos: str):
        if not Kassza.query.filter_by(nev=nev).first():
            db.session.add(Kassza(nev=nev, tipus=tipus, tulajdonos=tulajdonos))

    for _u in ["ferj", "feleseg", "vallalkozas"]:
        _ensure_kassza(f"OTP - {_u}", "Bankszámla", _u)
        _ensure_kassza(f"Revolut - {_u}", "Bankszámla", _u)
        _ensure_kassza(f"Készpénz - {_u}", "Készpénz", _u)

    # Alap kategóriák biztosítása (ha hiányoznak)
    for i, kat_nev in enumerate(alap_kategoriak_lista):
        if not Kategoria.query.filter_by(nev=kat_nev).first():
            szin = NEON_KAT_COLORS[i % len(NEON_KAT_COLORS)]
            db.session.add(Kategoria(nev=kat_nev, szin=szin))

    # Okosszótár: magyar cégek -> kategóriák (KategoriaKulcsszo)
    OKOSSZOTAR = [
        ("egészségpénztár", "Megtakarítás"), ("egeszsegpenztar", "Megtakarítás"),
        ("MOL", "Autó"), ("OMV", "Autó"), ("Shell", "Autó"),
        ("SPAR", "Bevásárlás"), ("Tesco", "Bevásárlás"), ("Aldi", "Bevásárlás"),
        ("Lidl", "Bevásárlás"), ("CBA", "Bevásárlás"), ("Penny", "Bevásárlás"),
        ("WOLT", "Étterem/Rendelés"), ("Bolt", "Étterem/Rendelés"),
        ("Netpincer", "Étterem/Rendelés"), ("Netpincér", "Étterem/Rendelés"),
        ("Wolt", "Étterem/Rendelés"), ("Foodora", "Étterem/Rendelés"),
        ("Netflix", "Szórakozás"), ("Spotify", "Szórakozás"),
        ("HBO", "Szórakozás"), ("Disney", "Szórakozás"),
        ("Yettel", "Rezsi"), ("Vodafone", "Rezsi"), ("Telenor", "Rezsi"),
        ("Magyar Telekom", "Rezsi"), ("ELMŰ", "Rezsi"), ("FŐGÁZ", "Rezsi"),
    ]
    for kulcs, kat in OKOSSZOTAR:
        if not KategoriaKulcsszo.query.filter_by(kulcsszo=kulcs.strip()).first():
            db.session.add(KategoriaKulcsszo(kulcsszo=kulcs.strip(), kategoria_nev=kat))
    db.session.commit()

@app.context_processor
def inject_globals():
    return {"NEON_KAT_COLORS": NEON_KAT_COLORS}

def lookup_category_by_megjegyzes(szoveg: str) -> str:
    """Okosszótár alapján kategória visszaadása. Ha nincs találat: 'Importált'."""
    if not szoveg:
        return 'Importált'
    szoveg_lower = szoveg.lower()
    for k in KategoriaKulcsszo.query.all():
        if k.kulcsszo.lower() in szoveg_lower:
            return k.kategoria_nev
    return 'Importált'

def extract_keyword_from_megjegyzes(megjegyzes: str) -> str | None:
    """
    Kulcsszó kinyerése a megjegyzésből – jóváhagyott besorolás esetén az okosszótárba kerül.
    Pl. '[OTP CSV] (Eredeti: 5000 Ft) EGÉSZSÉGPÉNZTÁR KULCS' -> 'egészségpénztár'
    """
    if not megjegyzes or len(megjegyzes) < 3:
        return None
    # Eltávolítjuk a gyakori prefixeket
    stop = {'eredeti', 'ft', 'forrás', 'otp', 'csv', 'pdf', 'revolut', 'atm', 'banki', 'átvezetés', 'átvezetes'}
    # Zárójelek, [] tartalma, számok
    text = re.sub(r'\[[^\]]*\]', '', megjegyzes)
    text = re.sub(r'\([^)]*\)', '', text)
    words = re.findall(r'[a-zA-ZáéíóöőúüűÁÉÍÓÖŐÚÜŰ]+', text)
    for w in words:
        w_lower = w.lower()
        if len(w_lower) >= 4 and w_lower not in stop:
            return w_lower  # első jelentős szó (normálva)
    return None

@app.template_filter('ezres')
def ezres_filter(szam):
    try:
        return "{:,}".format(int(szam)).replace(',', ' ')
    except (ValueError, TypeError):
        return szam

@app.before_request
def require_login():
    engedelyezett_utvonalak = ['login', 'static']
    if request.endpoint not in engedelyezett_utvonalak and not session.get('bejelentkezve'):
        if request.path.startswith("/api/"):
            return {"error": "Bejelentkezés szükséges."}, 401
        return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    hiba = None
    if request.method == 'POST':
        bekuldott_nev = request.form.get('felhasznalo')
        bekuldott_jelszo = request.form.get('jelszo')
        felhasznalo = Felhasznalo.query.filter_by(felhasznalonev=bekuldott_nev).first()

        if felhasznalo and check_password_hash(felhasznalo.jelszo_hash, bekuldott_jelszo):
            session['bejelentkezve'] = True
            session['aktualis_felhasznalo'] = felhasznalo.felhasznalonev
            flash("Sikeres bejelentkezés.", "success")
            return redirect(url_for('kezdooldal'))
        else:
            hiba = 'Hozzáférés megtagadva! Hibás azonosító vagy kód.'

    return render_template('login.html', hiba=hiba, first_setup=False)

@app.route('/logout')
def logout():
    session.pop('bejelentkezve', None)
    session.pop('aktualis_felhasznalo', None)
    return redirect(url_for('login'))


# --- SEGÉDFÜGGVÉNY: KÖZÖS ADATOK LEKÉRÉSE ---
def get_alap_adatok(kivalasztott_honap):
    osszes_tetel_query = Tranzakcio.query.order_by(Tranzakcio.datum.desc()).all()
    elerheto_honapok = sorted(list(set(t.datum.strftime('%Y-%m') for t in osszes_tetel_query)), reverse=True)

    if kivalasztott_honap:
        osszes_tetel = [t for t in osszes_tetel_query if t.datum.strftime('%Y-%m') == kivalasztott_honap]
    else:
        osszes_tetel = osszes_tetel_query

    kasszak_db = Kassza.query.all()
    kassza_adatok = {k.nev: {'id': k.id, 'nev': k.nev, 'tipus': k.tipus, 'tulajdonos': k.tulajdonos, 'egyenleg': 0, 'tetelek': []} for k in kasszak_db}

    felhasznalok_db = Felhasznalo.query.all()
    aktualis_felhasznalok = {f.felhasznalonev: {'szin': f.szin, 'kiadasok': [], 'ossz_kiadas': 0} for f in felhasznalok_db}

    csaladi_vagyon = 0
    kassza_lista = [k.nev for k in kasszak_db]

    for t in osszes_tetel:
        valtozas = t.osszeg if t.tipus == 'Bevétel' else -t.osszeg
        if t.kassza in kassza_adatok:
            kassza_adatok[t.kassza]['egyenleg'] += valtozas
            kassza_adatok[t.kassza]['tetelek'].append(t)
        csaladi_vagyon += valtozas

        # User költések gyűjtése a megadott hónapban
        if t.tipus == 'Kiadás' and t.rogzitette in aktualis_felhasznalok:
            aktualis_felhasznalok[t.rogzitette]['kiadasok'].append(t)
            aktualis_felhasznalok[t.rogzitette]['ossz_kiadas'] += t.osszeg

    tulajdonosi_vagyon = {f.felhasznalonev: 0 for f in felhasznalok_db}
    for def_user in ['ferj', 'feleseg', 'vallalkozas']:
        if def_user not in tulajdonosi_vagyon:
            tulajdonosi_vagyon[def_user] = 0

    tulajdonosi_vagyon['Közös'] = 0
    kategoriak_db = Kategoria.query.all()
    kategoria_lista = [k.nev for k in kategoriak_db]

    for k in kassza_adatok.values():
        tul = k['tulajdonos']
        if tul in tulajdonosi_vagyon:
            tulajdonosi_vagyon[tul] += k['egyenleg']
        else:
            tulajdonosi_vagyon['Közös'] += k['egyenleg']

    return {
        'osszes_tetel_query': osszes_tetel_query,
        'osszes_tetel': osszes_tetel,
        'elerheto_honapok': elerheto_honapok,
        'kassza_adatok': kassza_adatok,
        'kassza_lista': kassza_lista,
        'felhasznaloi_kiadasok': aktualis_felhasznalok,
        'felhasznalok_db': felhasznalok_db,
        'tulajdonosi_vagyon': tulajdonosi_vagyon,
        'osszesen': csaladi_vagyon,
        'kategoria_lista': kategoria_lista,
        'kategoriak_db': kategoriak_db
    }

# --- ÚTVONALAK ---

@app.route('/api/kasszak')
def api_kasszak():
    from flask import jsonify
    kasszak = Kassza.query.all()
    return jsonify([{'nev': k.nev, 'tipus': k.tipus, 'tulajdonos': k.tulajdonos} for k in kasszak])

@app.route('/')
def kezdooldal():
    kivalasztott_honap = request.args.get('honap')
    adatok = get_alap_adatok(kivalasztott_honap)
    utolso_mozgasok = Tranzakcio.query.order_by(Tranzakcio.datum.desc()).limit(5).all()

    return render_template('index.html',
                           **adatok,
                           kivalasztott_honap=kivalasztott_honap,
                           utolso_mozgasok=utolso_mozgasok)

@app.route('/kimutatasok')
def kimutatasok():
    kivalasztott_honap = request.args.get('honap')
    adatok = get_alap_adatok(kivalasztott_honap)

    # Auto-neon szín összerendelése a kategóriákhoz, ha hiányzik
    kategoriak_db_list = adatok['kategoriak_db']
    for i, k in enumerate(kategoriak_db_list):
        if not k.szin or k.szin == '#14ff00':
            k.szin = NEON_KAT_COLORS[i % len(NEON_KAT_COLORS)]
            db.session.add(k)
    db.session.commit()

    # Kategória bontás
    kategoriak_adatok = []
    for k in kategoriak_db_list:
        kategoriak_adatok.append({'id': k.id, 'nev': k.nev, 'szin': k.szin, 'osszeg': 0})

    for t in adatok['osszes_tetel']:
        for k in kategoriak_adatok:
            if k['nev'] == t.kategoria:
                k['osszeg'] += t.osszeg if t.tipus == 'Kiadás' else 0

    kategoriak_szin_dict = {k.nev: k.szin for k in kategoriak_db_list}

    # ---- DIAGRAM 1: Felhasználók összes kiadásai (kördiagram) ----
    FELHASZNALO_SZINEK = {'ferj': '#14ff00', 'feleseg': '#ff1493', 'vallalkozas': '#ffb000'}
    user_osszegek = {}
    for t in adatok['osszes_tetel_query']:
        if t.tipus == 'Kiadás':
            user = t.rogzitette
            user_osszegek[user] = user_osszegek.get(user, 0) + t.osszeg

    user_labels = sorted(user_osszegek.keys())
    user_values = [user_osszegek[u] for u in user_labels]
    user_colors = [FELHASZNALO_SZINEK.get(u, '#00ffff') for u in user_labels]

    user_dataset = {
        'labels': user_labels,
        'datasets': [{
            'data': user_values,
            'backgroundColor': [c + 'bb' for c in user_colors],
            'borderColor': user_colors,
            'borderWidth': 2
        }]
    }

    # ---- DIAGRAM 2: Kategória szerinti kiadások (kördiagram, egyedi neon színek) ----
    # Egyedi szín minden kategóriának – Fizetés/Bevétel fix zöld, többi neon paletta
    NEON_PALETTE = [
        '#ff0090', '#00ffff', '#ffb000', '#bf00ff', '#ff6600',
        '#ff00ff', '#00ccff', '#ffff00', '#ff0055', '#00ff99',
        '#ff4444', '#44ffdd', '#ff8800', '#8800ff', '#00ff44'
    ]

    kat_osszegek = {}
    for t in adatok['osszes_tetel_query']:
        if t.tipus == 'Kiadás':
            k_nev = t.kategoria
            kat_osszegek[k_nev] = kat_osszegek.get(k_nev, 0) + t.osszeg

    kat_labels = sorted(kat_osszegek.keys())
    kat_values = [kat_osszegek[k] for k in kat_labels]

    # Egyedi szín-kiosztás: Fizetés/Bevétel = zöld, többiek neon paletta (nem ismétlő)
    used_colors = set()
    kat_colors = []
    palette_idx = 0
    for kat in kat_labels:
        if kat.lower() in ('fizetés', 'bevétel', 'jövedelem', 'átvezetés'):
            kat_colors.append('#14ff00')
            used_colors.add('#14ff00')
        else:
            # Következő szín ami még nem szerepel
            while NEON_PALETTE[palette_idx % len(NEON_PALETTE)] in used_colors:
                palette_idx += 1
            c = NEON_PALETTE[palette_idx % len(NEON_PALETTE)]
            kat_colors.append(c)
            used_colors.add(c)
            palette_idx += 1

    kat_dataset = {
        'labels': kat_labels,
        'datasets': [{
            'data': kat_values,
            'backgroundColor': [c + 'bb' for c in kat_colors],
            'borderColor': kat_colors,
            'borderWidth': 2
        }]
    }

    # ---- DIAGRAM 3: Teljes vagyon eloszlás felhasználónként ----
    vagyon_labels = sorted(adatok['tulajdonosi_vagyon'].keys())
    vagyon_values = [adatok['tulajdonosi_vagyon'][u] for u in vagyon_labels]
    vagyon_colors = [FELHASZNALO_SZINEK.get(u, '#00ffff') for u in vagyon_labels]

    vagyon_dataset = {
        'labels': vagyon_labels,
        'datasets': [{
            'data': vagyon_values,
            'backgroundColor': [c + 'bb' for c in vagyon_colors],
            'borderColor': vagyon_colors,
            'borderWidth': 2
        }]
    }

    return render_template('kimutatasok.html',
                           **adatok,
                           kivalasztott_honap=kivalasztott_honap,
                           kategoriak=kategoriak_adatok,
                           alap_kategoriak=alap_kategoriak_lista,
                           user_dataset=user_dataset,
                           kat_dataset=kat_dataset,
                           vagyon_dataset=vagyon_dataset)

@app.route('/lekerdezesek')
def lekerdezesek():
    kivalasztott_honap = request.args.get('honap')
    adatok = get_alap_adatok(kivalasztott_honap)
    return render_template('lekerdezesek.html',
                           **adatok,
                           kivalasztott_honap=kivalasztott_honap)

@app.route('/importalas_exportalas')
def importalas_exportalas():
    kivalasztott_honap = request.args.get('honap')
    adatok = get_alap_adatok(kivalasztott_honap)
    return render_template('import_export.html',
                           **adatok,
                           kivalasztott_honap=kivalasztott_honap)

@app.route('/ai_besorolas')
def ai_besorolas():
    """
    Besorolja az 'Importált' kategóriájú tételeket.
    Ha az okosszótár már ismeri (pl. korábbi jóváhagyás után) -> nem kell AI, automatikusan alkalmazható.
    Csak a szótár által nem ismert tételek kerülnek AI-hoz.
    """
    kivalasztott_honap = request.args.get('honap')
    adatok = get_alap_adatok(kivalasztott_honap)
    raw = Tranzakcio.query.filter_by(kategoria='Importált').order_by(Tranzakcio.datum.desc()).all()
    importaltak = []
    valtozas = False
    for t in raw:
        szotar_kat = lookup_category_by_megjegyzes(t.megjegyzes or "")
        if szotar_kat != 'Importált':
            t.kategoria = szotar_kat
            valtozas = True
        else:
            importaltak.append({"t": t, "szotar_kat": None})

    if valtozas:
        db.session.commit()

    return render_template('ai_besorolas.html',
                           **adatok,
                           kivalasztott_honap=kivalasztott_honap,
                           importaltak=importaltak,
                           ai_available=ai_suggest_category is not None and bool(
                               os.environ.get("HUGGINGFACE_API_TOKEN") or os.environ.get("HF_TOKEN")
                           ))

@app.route('/api/ai_suggest', methods=['POST'])
def api_ai_suggest():
    """API: AI kategória javaslat. JSON: {megjegyzes, kategoria_lista} vagy {tranzakcio_id}."""
    from flask import jsonify
    if not ai_suggest_category:
        return jsonify({"error": "AI nincs konfigurálva (HUGGINGFACE_API_TOKEN)"}), 503
    data = request.get_json() or {}
    t_id = data.get("tranzakcio_id", type=int)
    if t_id:
        t = Tranzakcio.query.get(t_id)
        if not t:
            return jsonify({"error": "Tranzakció nem található"}), 404
        megj = (t.megjegyzes or "").strip()[:200]
    else:
        megj = (data.get("megjegyzes") or "").strip()[:200]
    kat_lista = data.get("kategoria_lista") or [k.nev for k in Kategoria.query.all()]
    if not megj:
        return jsonify({"error": "Hiányzó megjegyzés"}), 400
    javaslat = ai_suggest_category(megj, kat_lista)
    return jsonify({"javaslat": javaslat, "uj_kategoria": javaslat not in kat_lista if javaslat else False})

@app.route('/api/apply_ai_category', methods=['POST'])
def api_apply_ai_category():
    """API: Javaslat alkalmazása – tétel kategóriája frissül, kulcsszó az okosszótárba kerül (következő számlán ismeri)."""
    from flask import jsonify
    t_id = request.form.get("tranzakcio_id", type=int)
    uj_kat = (request.form.get("kategoria") or "").strip()
    uj_kategoria_letrehoz = request.form.get("uj_kategoria_letrehoz") == "1"
    if not t_id or not uj_kat:
        return jsonify({"error": "Hiányzó adat"}), 400
    t = Tranzakcio.query.get(t_id)
    if not t:
        return jsonify({"error": "Tranzakció nem található"}), 404
    if uj_kategoria_letrehoz and not Kategoria.query.filter_by(nev=uj_kat).first():
        meglevo_szinek = set(k.szin for k in Kategoria.query.all() if k.szin)
        auto_szin = next((s for s in NEON_KAT_COLORS if s not in meglevo_szinek), NEON_KAT_COLORS[0])
        db.session.add(Kategoria(nev=uj_kat, szin=auto_szin))
    t.kategoria = uj_kat
    # Jóváhagyott besorolás -> okosszótárba, hogy a következő számlán is felismerje
    kulcs = extract_keyword_from_megjegyzes(t.megjegyzes or "")
    if kulcs and not KategoriaKulcsszo.query.filter_by(kulcsszo=kulcs).first():
        db.session.add(KategoriaKulcsszo(kulcsszo=kulcs, kategoria_nev=uj_kat))

    if kulcs:
        hasonloak = Tranzakcio.query.filter(Tranzakcio.kategoria == 'Importált', Tranzakcio.megjegyzes.ilike(f'%{kulcs}%')).all()
        for h in hasonloak:
            h.kategoria = uj_kat

    db.session.commit()
    return jsonify({"ok": True})

# --- MŰVELETEK ---

@app.route('/uj_tranzakcio', methods=['POST'])
def uj_tranzakcio():
    kapott_tipus = request.form.get('tipus')
    kapott_kassza = request.form.get('kassza')
    kapott_kategoria = request.form.get('kategoria')
    kapott_osszeg = abs(int(request.form.get('osszeg')))
    kapott_megjegyzes = request.form.get('megjegyzes')
    # A rogzitette a formból jön (kiválasztott felhasználó), ha nincs, sessionből
    ki_rogzitette = request.form.get('rogzitette') or session.get('aktualis_felhasznalo', 'Ismeretlen')

    # Készpénzfelvétel kezelése
    if kapott_tipus == 'Készpénzfelvétel':
        # Kiadás az OTP-ből
        db.session.add(Tranzakcio(
            tipus='Kiadás', kassza=kapott_kassza, kategoria='Átvezetés',
            osszeg=kapott_osszeg, megjegyzes=f'[Készpénzfelvétel] {kapott_megjegyzes or ""}',
            rogzitette=ki_rogzitette
        ))
        # Bevétel a Készpénz zsebbe
        keszpenz_nev = f'Készpénz - {ki_rogzitette}'
        db.session.add(Tranzakcio(
            tipus='Bevétel', kassza=keszpenz_nev, kategoria='Átvezetés',
            osszeg=kapott_osszeg, megjegyzes=f'[ATM Átvezetés] {kapott_megjegyzes or ""}',
            rogzitette=ki_rogzitette
        ))
    else:
        db.session.add(Tranzakcio(
            tipus=kapott_tipus, kassza=kapott_kassza, kategoria=kapott_kategoria,
            osszeg=kapott_osszeg, megjegyzes=kapott_megjegyzes,
            rogzitette=ki_rogzitette
        ))

    db.session.commit()
    flash("Tétel sikeresen rögzítve!", "success")
    return redirect(request.referrer or url_for('kezdooldal'))

@app.route('/uj_kategoria', methods=['POST'])
def uj_kategoria():
    uj_nev = request.form.get('kategoria_nev')
    uj_szin = request.form.get('kategoria_szin')
    if uj_nev:
        letezik = Kategoria.query.filter_by(nev=uj_nev).first()
        if not letezik:
            if uj_szin and uj_szin in NEON_KAT_COLORS:
                szin = uj_szin
            else:
                meglevo_szinek = set(k.szin for k in Kategoria.query.all() if k.szin)
                szin = next((s for s in NEON_KAT_COLORS if s not in meglevo_szinek), NEON_KAT_COLORS[0])
            db.session.add(Kategoria(nev=uj_nev, szin=szin))
            db.session.commit()
            flash(f"'{uj_nev}' kategória létrehozva!", "success")
    return redirect(request.referrer or url_for('kimutatasok'))

@app.route('/modosit_kategoria', methods=['POST'])
def modosit_kategoria():
    kat_id = request.form.get('kat_id')
    uj_szin = request.form.get('modosit_szin')
    kategoria = Kategoria.query.get(kat_id)
    if kategoria and uj_szin:
        kategoria.szin = uj_szin
        db.session.commit()
    return redirect(request.referrer or url_for('kimutatasok'))

@app.route('/uj_kassza', methods=['POST'])
def uj_kassza():
    uj_nev = (request.form.get('kassza_nev') or '').strip()
    tipus = request.form.get('kassza_tipus') or 'Bankszámla'
    tulajdonos = request.form.get('kassza_tulajdonos') or 'ferj'
    if uj_nev:
        letezik = Kassza.query.filter_by(nev=uj_nev).first()
        if not letezik:
            db.session.add(Kassza(nev=uj_nev, tipus=tipus, tulajdonos=tulajdonos))
            db.session.commit()
            flash(f"Új számla/készpénz hozzáadva: {uj_nev}", "success")
        else:
            flash(f"A(z) {uj_nev} tárca már létezik!", "error")
    return redirect(request.referrer or url_for('kezdooldal'))
@app.route('/uj_felhasznalo', methods=['POST'])
def uj_felhasznalo():
    uj_nev = request.form.get('uj_f_nev')
    uj_pass = request.form.get('uj_f_jelszo')
    uj_szin = request.form.get('uj_f_szin', '#ffffff')
    if uj_nev and uj_pass:
        if not Felhasznalo.query.filter_by(felhasznalonev=uj_nev).first():
            jelszo_hash = generate_password_hash(uj_pass)
            db.session.add(Felhasznalo(felhasznalonev=uj_nev, jelszo_hash=jelszo_hash, szin=uj_szin))
            # Új userhez alap tárcák, hogy azonnal lehessen rögzíteni/importálni.
            if not Kassza.query.filter_by(nev=f"OTP - {uj_nev}").first():
                db.session.add(Kassza(nev=f"OTP - {uj_nev}", tipus="Bankszámla", tulajdonos=uj_nev))
            if not Kassza.query.filter_by(nev=f"Revolut - {uj_nev}").first():
                db.session.add(Kassza(nev=f"Revolut - {uj_nev}", tipus="Bankszámla", tulajdonos=uj_nev))
            if not Kassza.query.filter_by(nev=f"Készpénz - {uj_nev}").first():
                db.session.add(Kassza(nev=f"Készpénz - {uj_nev}", tipus="Készpénz", tulajdonos=uj_nev))
            db.session.commit()
            flash(f"Új felhasználó: {uj_nev} sikeresen létrehozva!", "success")
    return redirect(request.referrer or url_for('kezdooldal'))


@app.route('/torles/<int:id>')
def torles(id):
    torlendo_tetel = Tranzakcio.query.get_or_404(id)
    db.session.delete(torlendo_tetel)
    db.session.commit()
    return redirect(request.referrer or url_for('kezdooldal'))

@app.route('/torles_kategoria/<int:id>')
def torles_kategoria(id):
    torlendo_kategoria = Kategoria.query.get_or_404(id)
    if torlendo_kategoria.nev not in alap_kategoriak_lista:
        db.session.delete(torlendo_kategoria)
        db.session.commit()
    return redirect(request.referrer or url_for('kimutatasok'))

@app.route('/profil_modositas', methods=['POST'])
def profil_modositas():
    uj_nev = request.form.get('uj_nev')
    regi_jelszo = request.form.get('regi_jelszo')
    uj_jelszo = request.form.get('uj_jelszo')
    uj_jelszo_ujra = request.form.get('uj_jelszo_ujra')

    aktualis_nev = session.get('aktualis_felhasznalo')
    felhasznalo = Felhasznalo.query.filter_by(felhasznalonev=aktualis_nev).first()

    if felhasznalo:
        if regi_jelszo and check_password_hash(felhasznalo.jelszo_hash, regi_jelszo):
            if uj_nev and uj_nev != aktualis_nev:
                letezik_e = Felhasznalo.query.filter_by(felhasznalonev=uj_nev).first()
                if not letezik_e:
                    felhasznalo.felhasznalonev = uj_nev
                    session['aktualis_felhasznalo'] = uj_nev
            if uj_jelszo and uj_jelszo == uj_jelszo_ujra:
                felhasznalo.jelszo_hash = generate_password_hash(uj_jelszo)
            db.session.commit()
            flash("Profil sikeresen módosítva!", "success")
        else:
            flash("A név vagy jelszó módosításához kérlek add meg a régi biztonsági kódot!", "error")

    return redirect(request.referrer or url_for('kezdooldal'))

@app.route('/export')
def export_csv():
    kivalasztott_honap = request.args.get('honap')
    osszes_tetel_query = Tranzakcio.query.order_by(Tranzakcio.datum.desc()).all()
    if kivalasztott_honap:
        osszes_tetel = [t for t in osszes_tetel_query if t.datum.strftime('%Y-%m') == kivalasztott_honap]
    else:
        osszes_tetel = osszes_tetel_query

    si = io.StringIO()
    cw = csv.writer(si, delimiter=';')
    cw.writerow(['Dátum', 'Típus', 'Kategória', 'Kassza', 'Összeg (Ft)', 'Megjegyzés', 'Rögzítette'])
    for t in osszes_tetel:
        cw.writerow([
            t.datum.strftime('%Y-%m-%d %H:%M'), t.tipus, t.kategoria,
            t.kassza, t.osszeg, t.megjegyzes or "", t.rogzitette
        ])
    return Response(
        si.getvalue().encode('utf-8-sig'),
        mimetype="text/csv",
        headers={"Content-disposition": "attachment; filename=nagyszab_penzugyek.csv"}
    )

@app.route('/import', methods=['POST'])
def import_csv():
    if 'csv_file' not in request.files:
        flash("Nincs kiválasztva fájl az importáláshoz!", "error")
        return redirect(request.referrer or url_for('kezdooldal'))

    file = request.files['csv_file']
    ki_rogzitette = request.form.get('import_user', 'ferj')

    if file.filename == '':
        flash("Üres fájlnév!", "error")
        return redirect(request.referrer or url_for('kezdooldal'))

    is_csv = file.filename.lower().endswith('.csv')
    is_pdf = file.filename.lower().endswith('.pdf')

    if not is_csv and not is_pdf:
        flash("Csak CSV vagy PDF formátumú fájl tölthető fel!", "error")
        return redirect(request.referrer or url_for('importalas_exportalas'))

    file_content = file.read()
    file_hash = hashlib.sha256(file_content).hexdigest()
    file.seek(0)

    if FeltoltottKivonat.query.filter_by(hash=file_hash).first():
        flash("Ezt a bankszámlakivonatot már feltöltötted korábban!", "error")
        return redirect(request.referrer or url_for('importalas_exportalas'))

    uj_tetelek_szama = 0
    # OTP kivonat záró egyenlegének követése
    closing_balance_otp = None
    otp_last_tx_date = None

    # 1. Lekérjük az összes kulcsszót a gyorsabb keresés érdekében
    kulcsszavak = KategoriaKulcsszo.query.all()

    def get_category_by_megjegyzes(szoveg):
        szoveg_lower = szoveg.lower()
        for k in kulcsszavak:
            if k.kulcsszo.lower() in szoveg_lower:
                return k.kategoria_nev
        return 'Importált'

    def ensure_kassza_exists(nev, tipus, tulajdonos):
        """Ha a kassza nem létezik, létrehozza – így az import működik vallalkozas/feleseg/ferj esetén is."""
        if not Kassza.query.filter_by(nev=nev).first():
            db.session.add(Kassza(nev=nev, tipus=tipus, tulajdonos=tulajdonos))

    def apply_closing_balance_if_any():
        """OTP záró egyenleg alapján egyenleg-korrekciós tétel beszúrása, hogy a tárca egyezzen a kivonattal."""
        nonlocal closing_balance_otp, uj_tetelek_szama, otp_last_tx_date
        if closing_balance_otp is None:
            return
        target_kassza_bank = f"OTP - {ki_rogzitette}"
        # Frissítjük az aktuális egyenleget (az újonnan importált tételekkel együtt)
        db.session.flush()

        if otp_last_tx_date:
            utolso_kassza_tetel = Tranzakcio.query.filter_by(kassza=target_kassza_bank).order_by(Tranzakcio.datum.desc()).first()
            if utolso_kassza_tetel and utolso_kassza_tetel.datum.date() > otp_last_tx_date.date():
                # Nem írjuk felül az egyenleget, mert vannak a feltöltött kivonatnál frissebb tranzakciók a rendszerben!
                return

        tranzakciok = Tranzakcio.query.filter_by(kassza=target_kassza_bank).order_by(Tranzakcio.datum.asc()).all()
        aktualis_egyenleg = 0
        for t in tranzakciok:
            aktualis_egyenleg += t.osszeg if t.tipus == "Bevétel" else -t.osszeg
        delta = closing_balance_otp - aktualis_egyenleg
        if delta == 0:
            return
        korrekcio_datum = otp_last_tx_date or datetime.utcnow()
        tipus = "Bevétel" if delta > 0 else "Kiadás"
        db.session.add(Tranzakcio(
            datum=korrekcio_datum,
            tipus=tipus,
            kassza=target_kassza_bank,
            kategoria="Egyenlegkorrekció",
            osszeg=abs(delta),
            megjegyzes=f"[OTP záró egyenleg szinkronizálás] Záró: {closing_balance_otp} Ft, korábbi: {aktualis_egyenleg} Ft",
            rogzitette=ki_rogzitette
        ))
        uj_tetelek_szama += 1

    # Segédfüggvény tétel felviteléhez és esetleges Átvezetéshez
    def handle_transaction(datum, tipus, osszeg, base_megjegyzes, source_format):
        nonlocal uj_tetelek_szama, otp_last_tx_date
        auto_kat = get_category_by_megjegyzes(base_megjegyzes)

        # Meghatározzuk a célkasszát a formátum és a felhasználó alapján
        if "OTP" in source_format:
            target_kassza_bank = f"OTP - {ki_rogzitette}"
            otp_last_tx_date = datum
        elif "Revolut" in source_format:
            target_kassza_bank = f"Revolut - {ki_rogzitette}"
        else:
            target_kassza_bank = f"OTP - {ki_rogzitette}" # Fallback

        # Tárcák automatikus létrehozása, ha még nem léteznek (pl. vallalkozas)
        ensure_kassza_exists(target_kassza_bank, "Bankszámla", ki_rogzitette)
        ensure_kassza_exists(f"Készpénz - {ki_rogzitette}", "Készpénz", ki_rogzitette)
        if "Revolut" in source_format or target_kassza_bank.startswith("Revolut"):
            ensure_kassza_exists(f"Revolut - {ki_rogzitette}", "Bankszámla", ki_rogzitette)

        # --- SPECIÁLIS ÁTVEZETÉSI LOGIKÁK ---

        # 1. ATM / KÉSZPÉNZFELVÉTEL (OTP -> Készpénz)
        if tipus == "Kiadás" and ("készpénzfelvétel" in base_megjegyzes.lower() or "atm" in base_megjegyzes.lower() or "cash withdrawal" in base_megjegyzes.lower()):
            auto_kat = "Átvezetés"
            keszpenz_kassza_nev = f"Készpénz - {ki_rogzitette}"

            db.session.add(Tranzakcio(
                datum=datum, tipus="Bevétel", kassza=keszpenz_kassza_nev, kategoria="Átvezetés",
                osszeg=abs(osszeg), megjegyzes=f"[ATM ÁTVEZETÉS] Forrás: {target_kassza_bank} | Eredeti: {osszeg} Ft | {base_megjegyzes[:100]}",
                rogzitette=ki_rogzitette
            ))
            uj_tetelek_szama += 1

        # 2. REVOLUT FELTÖLTÉS (OTP -> Revolut)
        elif "OTP" in source_format and tipus == "Kiadás" and ("revolut" in base_megjegyzes.lower()):
            auto_kat = "Átvezetés"
            revolut_kassza_nev = f"Revolut - {ki_rogzitette}"

            db.session.add(Tranzakcio(
                datum=datum, tipus="Bevétel", kassza=revolut_kassza_nev, kategoria="Átvezetés",
                osszeg=abs(osszeg), megjegyzes=f"[BANKI ÁTVEZETÉS] Forrás: {target_kassza_bank} | Eredeti: {osszeg} Ft | {base_megjegyzes[:100]}",
                rogzitette=ki_rogzitette
            ))
            uj_tetelek_szama += 1

        # Az eredeti tétel rögzítése (hogy lásd a mínuszt is az ellenőrzéshez)
        db.session.add(Tranzakcio(
            datum=datum, tipus=tipus, kassza=target_kassza_bank, kategoria=auto_kat,
            osszeg=abs(osszeg), megjegyzes=f"[{source_format}] (Eredeti: {osszeg} Ft) {base_megjegyzes[:160]}",
            rogzitette=ki_rogzitette
        ))
        uj_tetelek_szama += 1

    try:
        if is_pdf:
            # --- OTP PDF LOGIKA ---
            with pdfplumber.open(file) as pdf:
                text = ""
                for page in pdf.pages:
                    t = page.extract_text()
                    if t: text += t + "\n"

            start_str = "KÖNYVELÉS/ÉRTÉKNAP MEGNEVEZÉS ÖSSZEG"
            if start_str in text:
                text = text[text.find(start_str) + len(start_str):]

            lines = text.split("\n")
            transactions = []
            current_tx = None

            pattern = re.compile(r'^(\d{2}\.\d{2}\.\d{2})\s+(?:\d{2}\.\d{2}\.\d{2}\s+)?(.*?)\s+([-]?\d{1,3}(?:\.\d{3})*)$')

            for line in lines:
                line = line.strip()
                if not line: continue
                # Amint elérjük a záró összesítőt, kész vagyunk – de a záró egyenleget elmentjük
                if "ZÁRÓ EGYENLEG" in line:
                    try:
                        tokens = line.replace("\xa0", " ").split()
                        nums = [t for t in tokens if any(ch.isdigit() for ch in t)]
                        if nums:
                            raw = nums[-1].replace(".", "").replace(" ", "")
                            closing_balance_otp = int(raw)
                    except Exception:
                        pass
                if "ZÁRÓ EGYENLEG" in line or "JÓVÁÍRÁSOK ÖSSZESEN" in line:
                    if current_tx: transactions.append(current_tx)
                    break

                if "NYITÓ EGYENLEG" in line:
                    continue

                match = pattern.match(line)
                if match:
                    if current_tx: transactions.append(current_tx)
                    date_str = match.group(1)
                    megnevezes = match.group(2)
                    osszeg_str = match.group(3).replace('.', '')

                    year, month, day = date_str.split('.')
                    full_date = f"20{year}-{month}-{day}"

                    current_tx = {
                        'datum': full_date,
                        'megjegyzes': megnevezes.strip(),
                        'osszeg': int(osszeg_str)
                    }
                else:
                    if current_tx: current_tx['megjegyzes'] += " " + line

            if current_tx: transactions.append(current_tx)

            for tx in transactions:
                datum = datetime.strptime(tx['datum'], '%Y-%m-%d')
                osszeg = int(tx['osszeg'])
                tipus = "Bevétel" if osszeg > 0 else "Kiadás"

                handle_transaction(datum, tipus, osszeg, tx['megjegyzes'], "OTP PDF")
            # A PDF-ben szereplő záró egyenleggel szinkronizáljuk az OTP tárca egyenlegét
            apply_closing_balance_if_any()

        else:
            # --- CSV LOGIKÁK ---
            stream = io.StringIO(file.stream.read().decode("utf-8-sig"), newline=None)
            fejlec_sor = stream.readline().strip()
            stream.seek(0)

            if ';' in fejlec_sor and "Könyvelés dátuma" in fejlec_sor:
                csv_reader = csv.DictReader(stream, delimiter=';')
                for row in csv_reader:
                    datum_str = row.get("Könyvelés dátuma", "").strip()
                    osszeg_raw = row.get("Összeg", "")
                    osszeg_str = osszeg_raw.replace(" ", "").strip()
                    raw_megjegyzes = row.get("Közlemény", "") or ""
                    megjegyzes = raw_megjegyzes.strip()[:200]
                    # OTP CSV-ben a záró egyenleg sorát külön kezeljük – ez írja felül az OTP tárca egyenlegét
                    if "záró egyenleg" in raw_megjegyzes.lower():
                        try:
                            if osszeg_str:
                                closing_balance_otp = int(osszeg_str)
                        except ValueError:
                            try:
                                closing_balance_otp = int(osszeg_str.replace(".", "").replace(",", ""))
                            except ValueError:
                                pass
                        continue
                    if not datum_str or not osszeg_str:
                        continue

                    datum = datetime.strptime(datum_str, '%Y-%m-%d')
                    osszeg = int(osszeg_str)
                    tipus = "Bevétel" if osszeg > 0 else "Kiadás"

                    handle_transaction(datum, tipus, osszeg, megjegyzes, "OTP CSV")
                # A CSV-ben szereplő záró egyenleggel szinkronizáljuk az OTP tárca egyenlegét
                apply_closing_balance_if_any()

            elif ',' in fejlec_sor and "Started Date" in fejlec_sor:
                csv_reader = csv.DictReader(stream, delimiter=',')
                for row in csv_reader:
                    datum_str = row.get("Started Date", "").strip()
                    osszeg_str = row.get("Amount", "").strip()
                    megjegyzes = row.get("Description", "").strip()[:200]

                    state = row.get("State", "").strip().upper()
                    tranzakcio_tipusa = row.get("Type", "").strip()

                    if not datum_str or not osszeg_str: continue
                    if state in ["DECLINED", "REVERTED", "FAILED"]:
                        continue

                    try: datum = datetime.strptime(datum_str, '%Y-%m-%d %H:%M:%S')
                    except ValueError: datum = datetime.strptime(datum_str, '%Y-%m-%d')

                    osszeg = int(float(osszeg_str))
                    tipus = "Bevétel" if osszeg > 0 else "Kiadás"

                    bovitett_m_jegyzes = f"{tranzakcio_tipusa} | {megjegyzes}"
                    handle_transaction(datum, tipus, osszeg, bovitett_m_jegyzes, "Revolut")

            else:
                flash("Nem felismerhető bankszámla kivonat formátum! OTP/Revolut CSV-t küldj.", "error")
                return redirect(request.referrer or url_for('kezdooldal'))

        db.session.add(FeltoltottKivonat(hash=file_hash))
        db.session.commit()
        flash(f"Sikeresen importálva: {uj_tetelek_szama} tétel!", "success")
    except Exception as e:
        db.session.rollback()
        print(f"Hiba az importálás során: {e}")
        flash("Hiba történt a fájl feldolgozásakor!", "error")

    return redirect(request.referrer or url_for('importalas_exportalas'))

# --- BEVÁSÁRLÓLISTA ÚTVONALAK ---

@app.route('/bevasarlo_lista')
def bevasarlo_lista():
    tetelek_nyitott = BevasarloTetel.query.filter_by(pipa=False).order_by(BevasarloTetel.datum.desc()).all()
    tetelek_zart = BevasarloTetel.query.filter_by(pipa=True).order_by(BevasarloTetel.datum.desc()).all()

    # Közös adatok a navhoz és headhez
    kivalasztott_honap = request.args.get('honap')
    adatok = get_alap_adatok(kivalasztott_honap)
    return render_template('bevasarlo.html',
                           **adatok,
                           kivalasztott_honap=kivalasztott_honap,
                           tetelek_nyitott=tetelek_nyitott,
                           tetelek_zart=tetelek_zart)

@app.route('/bevasarlo_lista/add', methods=['POST'])
def bevasarlo_lista_add():
    nev = request.form.get('nev')
    if nev:
        db.session.add(BevasarloTetel(nev=nev.strip()))
        db.session.commit()
    return redirect(url_for('bevasarlo_lista'))

@app.route('/bevasarlo_lista/toggle/<int:tetel_id>', methods=['POST'])
def bevasarlo_lista_toggle(tetel_id):
    t = BevasarloTetel.query.get_or_404(tetel_id)
    t.pipa = not t.pipa
    db.session.commit()
    return redirect(url_for('bevasarlo_lista'))

@app.route('/bevasarlo_lista/delete/<int:tetel_id>', methods=['POST'])
def bevasarlo_lista_delete(tetel_id):
    t = BevasarloTetel.query.get_or_404(tetel_id)
    db.session.delete(t)
    db.session.commit()
    return redirect(url_for('bevasarlo_lista'))

@app.route('/bevasarlo_lista/clear', methods=['POST'])
def bevasarlo_lista_clear():
    # Minden törlése (nullázás új vásárlás után)
    BevasarloTetel.query.delete()
    db.session.commit()
    flash("Bevásárlólista sikeresen nullázva!", "success")
    return redirect(url_for('bevasarlo_lista'))

@app.route('/api/ocr_bevasarlo', methods=['POST'])
def api_ocr_bevasarlo():
    from flask import jsonify
    # Ellenőrizzük, kérte-e a feladó a korábbi lista törlését (kép feltöltés előtt érdeklődünk)
    clear_existing = request.form.get('clear_existing') == 'true'

    if clear_existing:
        BevasarloTetel.query.delete()
        db.session.commit()

    if 'image' not in request.files:
        flash("Nincs kép feltöltve!", "error")
        return redirect(url_for('bevasarlo_lista'))

    file = request.files['image']
    if file.filename == '':
        flash("Nincs kép kiválasztva!", "error")
        return redirect(url_for('bevasarlo_lista'))

    image_bytes = file.read()
    if ai_ocr_bevasarlo:
        uj_lista = ai_ocr_bevasarlo(image_bytes)
        added = 0
        for nev in uj_lista:
            # Csak ha még nincs a listán ugyanaz (duplikáció szűrés)
            if not BevasarloTetel.query.filter_by(nev=nev, pipa=False).first():
                db.session.add(BevasarloTetel(nev=nev))
                added += 1
        db.session.commit()
        if added > 0:
            flash(f"AI sikeresen felismert és hozzáadott {added} új tételt a listához!", "success")
        else:
            flash("Az AI nem talált új felismerhető szöveget a képen.", "warning")
    else:
        flash("AI modul hiányzik a képfeldolgozáshoz.", "error")

    return redirect(url_for('bevasarlo_lista'))

if __name__ == '__main__':
    app.run(debug=False, port=5001)