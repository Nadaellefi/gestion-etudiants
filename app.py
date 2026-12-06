import os
import sqlite3
from datetime import date
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cle-secrete-de-test")

ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

# Si DATABASE_URL existe (Render), on utilise PostgreSQL (donnees conservees).
# Sinon (ordinateur local), on utilise un fichier SQLite.
DATABASE_URL = os.environ.get("DATABASE_URL")
USE_PG = bool(DATABASE_URL)
DB_PATH = "etudiants.db"

if USE_PG:
    import psycopg
    from psycopg.rows import dict_row
    ERREURS_UNICITE = (psycopg.errors.UniqueViolation,)
else:
    ERREURS_UNICITE = (sqlite3.IntegrityError,)


def connecter():
    if USE_PG:
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def sql(requete):
    # SQLite utilise ? et PostgreSQL utilise %s
    return requete.replace('?', '%s') if USE_PG else requete


def get_db():
    if "db" not in g:
        g.db = connecter()
    return g.db


def executer(requete, params=()):
    return get_db().execute(sql(requete), params)


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = connecter()
    conn.execute('''CREATE TABLE IF NOT EXISTS etudiants (
        numero TEXT PRIMARY KEY,
        nom TEXT NOT NULL,
        prenom TEXT NOT NULL,
        email TEXT NOT NULL,
        filiere TEXT NOT NULL,
        niveau TEXT NOT NULL,
        mot_de_passe TEXT,
        date_inscription TEXT,
        statut TEXT DEFAULT 'Inscrit'
    )''')
    if not USE_PG:
        # Ancienne base locale : ajout des colonnes manquantes
        colonnes = [r[1] for r in conn.execute('PRAGMA table_info(etudiants)')]
        for nom, definition in (('mot_de_passe', 'TEXT'), ('date_inscription', 'TEXT'),
                                ('statut', "TEXT DEFAULT 'Inscrit'")):
            if nom not in colonnes:
                conn.execute('ALTER TABLE etudiants ADD COLUMN %s %s' % (nom, definition))
    conn.commit()
    conn.close()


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
        if user == ADMIN_USER and mdp == ADMIN_PASSWORD:
            session.clear()
            session['role'] = 'admin'
            return redirect(url_for('liste'))
        etu = executer('SELECT * FROM etudiants WHERE numero=? OR lower(email)=lower(?)',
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
    etudiants = executer('SELECT * FROM etudiants ORDER BY nom, prenom').fetchall()
    return render_template('liste.html', etudiants=etudiants)


@app.route('/etudiants/ajouter', methods=['GET', 'POST'])
@admin_required
def ajouter():
    if request.method == 'POST':
        numero, nom, prenom, email, filiere, niveau = [
            request.form[c].strip() for c in ('numero', 'nom', 'prenom', 'email', 'filiere', 'niveau')]
        db = get_db()
        try:
            executer(
                'INSERT INTO etudiants (numero, nom, prenom, email, filiere, niveau, '
                'mot_de_passe, date_inscription, statut) VALUES (?,?,?,?,?,?,?,?,?)',
                (numero, nom, prenom, email, filiere, niveau,
                 generate_password_hash(numero), date.today().isoformat(), 'Inscrit'))
            db.commit()
            flash('Etudiant ajoute. Mot de passe initial : son numero.')
            return redirect(url_for('liste'))
        except ERREURS_UNICITE:
            db.rollback()
            flash('Ce numero existe deja.')
    return render_template('formulaire.html', etudiant=None)


@app.route('/etudiants/modifier/<numero>', methods=['GET', 'POST'])
@admin_required
def modifier(numero):
    db = get_db()
    etudiant = executer('SELECT * FROM etudiants WHERE numero=?', (numero,)).fetchone()
    if etudiant is None:
        return redirect(url_for('liste'))
    if request.method == 'POST':
        executer('UPDATE etudiants SET nom=?, prenom=?, email=?, filiere=?, niveau=? WHERE numero=?',
                 (request.form['nom'].strip(), request.form['prenom'].strip(), request.form['email'].strip(),
                  request.form['filiere'].strip(), request.form['niveau'].strip(), numero))
        db.commit()
        flash('Etudiant modifie.')
        return redirect(url_for('liste'))
    return render_template('formulaire.html', etudiant=etudiant)


@app.route('/etudiants/supprimer/<numero>', methods=['POST'])
@admin_required
def supprimer(numero):
    executer('DELETE FROM etudiants WHERE numero=?', (numero,))
    get_db().commit()
    flash('Etudiant supprime.')
    return redirect(url_for('liste'))


@app.route('/statistiques')
@admin_required
def statistiques():
    total = executer('SELECT COUNT(*) AS n FROM etudiants').fetchone()['n']
    par_filiere = executer(
        'SELECT filiere, COUNT(*) AS nb FROM etudiants GROUP BY filiere ORDER BY nb DESC').fetchall()
    par_niveau = executer(
        'SELECT niveau, COUNT(*) AS nb FROM etudiants GROUP BY niveau ORDER BY niveau').fetchall()
    return render_template('statistiques.html', total=total,
                           par_filiere=par_filiere, par_niveau=par_niveau)


# ---------- Espace etudiant ----------

@app.route('/mon-inscription')
@etudiant_required
def mon_inscription():
    # L'identifiant vient de la session, jamais de l'URL
    etu = executer('SELECT * FROM etudiants WHERE numero=?', (session['numero'],)).fetchone()
    if etu is None:
        session.clear()
        return redirect(url_for('login'))
    return render_template('mon_inscription.html', etu=etu)


@app.route('/mot-de-passe', methods=['GET', 'POST'])
@etudiant_required
def mot_de_passe():
    db = get_db()
    etu = executer('SELECT * FROM etudiants WHERE numero=?', (session['numero'],)).fetchone()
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
            executer('UPDATE etudiants SET mot_de_passe=? WHERE numero=?',
                     (generate_password_hash(nouveau), session['numero']))
            db.commit()
            flash('Mot de passe modifie.')
            return redirect(url_for('mon_inscription'))
    return render_template('mot_de_passe.html')


if __name__ == '__main__':
    app.run(debug=True)
