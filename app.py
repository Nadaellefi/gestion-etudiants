import os
import sqlite3
from datetime import date
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cle-secrete-de-test")

# Sur Azure (Linux), /home est conserve apres redemarrage
if os.environ.get("WEBSITE_SITE_NAME"):
    DB_PATH = "/home/etudiants.db"
else:
    DB_PATH = "etudiants.db"

ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute('''CREATE TABLE IF NOT EXISTS etudiants (
        numero TEXT PRIMARY KEY,
        nom TEXT NOT NULL,
        prenom TEXT NOT NULL,
        email TEXT NOT NULL,
        filiere TEXT NOT NULL,
        niveau TEXT NOT NULL
    )''')
    # Ajout des nouvelles colonnes si la table est ancienne
    colonnes = [r[1] for r in db.execute('PRAGMA table_info(etudiants)')]
    if 'mot_de_passe' not in colonnes:
        db.execute('ALTER TABLE etudiants ADD COLUMN mot_de_passe TEXT')
    if 'date_inscription' not in colonnes:
        db.execute('ALTER TABLE etudiants ADD COLUMN date_inscription TEXT')
    if 'statut' not in colonnes:
        db.execute("ALTER TABLE etudiants ADD COLUMN statut TEXT DEFAULT 'Inscrit'")
    # Compte pour les etudiants existants : mot de passe initial = numero
    for r in db.execute('SELECT numero FROM etudiants WHERE mot_de_passe IS NULL').fetchall():
        db.execute('UPDATE etudiants SET mot_de_passe=? WHERE numero=?',
                   (generate_password_hash(r[0]), r[0]))
    db.execute("UPDATE etudiants SET date_inscription=? WHERE date_inscription IS NULL",
               (date.today().isoformat(),))
    db.execute("UPDATE etudiants SET statut='Inscrit' WHERE statut IS NULL")
    db.commit()
    db.close()


init_db()


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get('role') != 'admin':
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return wrapper


def etudiant_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get('role') != 'etudiant':
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return wrapper


@app.route('/')
def accueil():
    if session.get('role') == 'admin':
        return redirect(url_for('liste'))
    if session.get('role') == 'etudiant':
        return redirect(url_for('mon_inscription'))
    return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = request.form['utilisateur'].strip()
        mdp = request.form['mot_de_passe']
        # 1. Administrateur
        if user == ADMIN_USER and mdp == ADMIN_PASSWORD:
            session.clear()
            session['role'] = 'admin'
            return redirect(url_for('liste'))
        # 2. Etudiant (numero ou email)
        etu = get_db().execute(
            'SELECT * FROM etudiants WHERE numero=? OR lower(email)=lower(?)',
            (user, user)).fetchone()
        if etu and etu['mot_de_passe'] and check_password_hash(etu['mot_de_passe'], mdp):
            session.clear()
            session['role'] = 'etudiant'
            session['numero'] = etu['numero']
            return redirect(url_for('mon_inscription'))
        flash('Identifiants incorrects.')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


# ---------- Partie administrateur ----------

@app.route('/etudiants')
@admin_required
def liste():
    etudiants = get_db().execute('SELECT * FROM etudiants ORDER BY nom, prenom').fetchall()
    return render_template('liste.html', etudiants=etudiants)


@app.route('/etudiants/ajouter', methods=['GET', 'POST'])
@admin_required
def ajouter():
    if request.method == 'POST':
        numero, nom, prenom, email, filiere, niveau = [
            request.form[c].strip() for c in ('numero', 'nom', 'prenom', 'email', 'filiere', 'niveau')]
        try:
            get_db().execute(
                'INSERT INTO etudiants (numero, nom, prenom, email, filiere, niveau, '
                'mot_de_passe, date_inscription, statut) VALUES (?,?,?,?,?,?,?,?,?)',
                (numero, nom, prenom, email, filiere, niveau,
                 generate_password_hash(numero), date.today().isoformat(), 'Inscrit'))
            get_db().commit()
            flash('Etudiant ajoute. Mot de passe initial : son numero.')
            return redirect(url_for('liste'))
        except sqlite3.IntegrityError:
            flash('Ce numero existe deja.')
    return render_template('formulaire.html', etudiant=None)


@app.route('/etudiants/modifier/<numero>', methods=['GET', 'POST'])
@admin_required
def modifier(numero):
    db = get_db()
    etudiant = db.execute('SELECT * FROM etudiants WHERE numero=?', (numero,)).fetchone()
    if etudiant is None:
        return redirect(url_for('liste'))
    if request.method == 'POST':
        db.execute('UPDATE etudiants SET nom=?, prenom=?, email=?, filiere=?, niveau=? WHERE numero=?',
                   (request.form['nom'].strip(), request.form['prenom'].strip(), request.form['email'].strip(),
                    request.form['filiere'].strip(), request.form['niveau'].strip(), numero))
        db.commit()
        flash('Etudiant modifie.')
        return redirect(url_for('liste'))
    return render_template('formulaire.html', etudiant=etudiant)


@app.route('/etudiants/supprimer/<numero>', methods=['POST'])
@admin_required
def supprimer(numero):
    db = get_db()
    db.execute('DELETE FROM etudiants WHERE numero=?', (numero,))
    db.commit()
    flash('Etudiant supprime.')
    return redirect(url_for('liste'))


@app.route('/statistiques')
@admin_required
def statistiques():
    db = get_db()
    total = db.execute('SELECT COUNT(*) FROM etudiants').fetchone()[0]
    par_filiere = db.execute(
        'SELECT filiere, COUNT(*) AS nb FROM etudiants GROUP BY filiere ORDER BY nb DESC').fetchall()
    par_niveau = db.execute(
        'SELECT niveau, COUNT(*) AS nb FROM etudiants GROUP BY niveau ORDER BY niveau').fetchall()
    return render_template('statistiques.html', total=total,
                           par_filiere=par_filiere, par_niveau=par_niveau)


# ---------- Espace etudiant ----------

@app.route('/mon-inscription')
@etudiant_required
def mon_inscription():
    # L'identifiant vient de la session, jamais de l'URL
    etu = get_db().execute('SELECT * FROM etudiants WHERE numero=?',
                           (session['numero'],)).fetchone()
    if etu is None:
        session.clear()
        return redirect(url_for('login'))
    return render_template('mon_inscription.html', etu=etu)


@app.route('/mot-de-passe', methods=['GET', 'POST'])
@etudiant_required
def mot_de_passe():
    db = get_db()
    etu = db.execute('SELECT * FROM etudiants WHERE numero=?', (session['numero'],)).fetchone()
    if request.method == 'POST':
        ancien = request.form['ancien']
        nouveau = request.form['nouveau']
        confirmation = request.form['confirmation']
        if not check_password_hash(etu['mot_de_passe'], ancien):
            flash('Ancien mot de passe incorrect.')
        elif len(nouveau) < 6:
            flash('Le nouveau mot de passe doit contenir au moins 6 caracteres.')
        elif nouveau != confirmation:
            flash('Les deux nouveaux mots de passe ne sont pas identiques.')
        else:
            db.execute('UPDATE etudiants SET mot_de_passe=? WHERE numero=?',
                       (generate_password_hash(nouveau), session['numero']))
            db.commit()
            flash('Mot de passe modifie.')
            return redirect(url_for('mon_inscription'))
    return render_template('mot_de_passe.html')


if __name__ == '__main__':
    app.run(debug=True)