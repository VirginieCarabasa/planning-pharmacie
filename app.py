import streamlit as st
import psycopg2
import pandas as pd
import smtplib
from email.mime.text import MIMEText
from datetime import datetime, date, time, timedelta

st.set_page_config(page_title="Planning Pharmacie du Moulin Rose", page_icon="⚕️", layout="wide")

@st.cache_resource
def get_conn():
    return psycopg2.connect(st.secrets["DATABASE_URL"])

def init_db():
    conn = get_conn()
    conn.autocommit = True
    c = conn.cursor()
    c.execute('CREATE TABLE IF NOT EXISTS users (id SERIAL PRIMARY KEY, nom TEXT UNIQUE, role TEXT, heures_contrat REAL, pin TEXT, est_admin INTEGER)')
    c.execute('CREATE TABLE IF NOT EXISTS shifts (id SERIAL PRIMARY KEY, user_id INTEGER, date_shift TEXT, heure_debut TEXT, heure_fin TEXT, type_creneau TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS leaves (id SERIAL PRIMARY KEY, user_id INTEGER, date_debut TEXT, date_fin TEXT, type_conge TEXT, statut TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS guards (id SERIAL PRIMARY KEY, user_id INTEGER, date_garde TEXT, type_garde TEXT, heures_effectives REAL, indemnite REAL)')
    c.execute("UPDATE users SET est_admin = CASE WHEN role = 'Titulaire' THEN 1 ELSE 0 END")
    return conn

conn = init_db()

def exec_sql(query, params=None):
    c = conn.cursor()
    c.execute(query, params or ())

def fmt_date_fr(ds):
    try:
        return datetime.strptime(str(ds), "%Y-%m-%d").strftime("%d/%m/%Y")
    except Exception:
        return str(ds)

def envoyer_notif_email(nom_emp, dd_fr, df_fr, type_c):
    try:
        if "SMTP_EMAIL" in st.secrets and "SMTP_PASSWORD" in st.secrets:
            dest = st.secrets.get("NOTIFY_EMAIL", st.secrets["SMTP_EMAIL"])
            msg = MIMEText(f"Bonjour Virginie,\n\n{nom_emp} demande des congés ({type_c}) du {dd_fr} au {df_fr}.")
            msg["Subject"] = f"🌴 Demande de congés : {nom_emp} ({dd_fr} au {df_fr})"
            msg["From"] = st.secrets["SMTP_EMAIL"]
            msg["To"] = dest
            with smtplib.SMTP_SSL("https://gmail.com", 465) as s:
                s.login(st.secrets["SMTP_EMAIL"], st.secrets["SMTP_PASSWORD"])
                s.send_message(msg)
    except Exception:
        pass

def calculer_duree(d1, d2):
    return round((datetime.strptime(d2, "%H:%M") - datetime.strptime(d1, "%H:%M")).total_seconds() / 3600.0, 2)

def verifier_pharma(date_str):
    js = datetime.strptime(date_str, "%Y-%m-%d").weekday()
    if js == 6: return True, "Dimanche (Fermé)"
    requis = [("09:00", "13:00"), ("14:00", "19:30")] if js < 5 else [("09:00", "12:30")]
    df = pd.read_sql_query("SELECT s.heure_debut, s.heure_fin FROM shifts s JOIN users u ON s.user_id = u.id WHERE s.date_shift = %s AND u.role IN ('Titulaire', 'Pharmacien') AND s.type_creneau = 'Travail'", conn, params=(date_str,))
    if df.empty: return False, "⚠️ ALERTE : Aucun pharmacien !"
    for r_deb, r_fin in requis:
        tc, te = datetime.strptime(r_deb, "%H:%M"), datetime.strptime(r_fin, "%H:%M")
        while tc < te:
            if not any(datetime.strptime(r['heure_debut'], "%H:%M") <= tc < datetime.strptime(r['heure_fin'], "%H:%M") for _, r in df.iterrows()):
                return False, f"⚠️ ALERTE : Pas de pharmacien à {tc.strftime('%H:%M')} !"
            tc += timedelta(minutes=30)
    return True, "🟢 Pharma OK"

if 'user' not in st.session_state: st.session_state.user = None

if st.session_state.user is None:
    st.title("⚕️ Connexion - Pharmacie du Moulin Rose")
    users_df = pd.read_sql_query("SELECT * FROM users ORDER BY id", conn)
    c1, _ = st.columns([1, 2])
    with c1:
        nom = st.selectbox("Votre profil", users_df['nom'])
        pin = st.text_input("Code PIN", type="password")
        if st.button("Se connecter", type="primary"):
            row = users_df[users_df['nom'] == nom].iloc[0]
            if pin == row['pin']:
                st.session_state.user = row.to_dict()
                st.rerun()
            else: st.error("Code PIN incorrect")
    st.stop()

user = st.session_state.user
st.sidebar.title(f"👤 {user['nom']}")
st.sidebar.caption("Titulaire (Gérante)" if user['role'] == 'Titulaire' else f"{user['role']} ({user['heures_contrat']}h)")
menu = ["📅 Planning", "🌴 Congés", "🚨 Gardes"] + (["📊 Compta & Équipe"] if user['role'] == 'Titulaire' else [])
choix = st.sidebar.radio("Menu", menu)
if st.sidebar.button("Déconnexion"):
    st.session_state.user = None
    st.rerun()

if user['role'] == 'Titulaire':
    nb_att = int(pd.read_sql_query("SELECT COUNT(*) AS n FROM leaves WHERE statut='En attente'", conn)['n'].iloc[0])
    if nb_att > 0:
        st.warning(f"🔔 **Notification :** Vous avez **{nb_att} demande(s) de congés** en attente de validation dans **Congés** !")

if choix == "📅 Planning":
    st.header("📅 Planning Hebdomadaire")
    d_ref = st.date_input("Semaine du", date.today(), format="DD/MM/YYYY")
    lundi = d_ref - timedelta(days=d_ref.weekday())
    jours = [lundi + timedelta(days=i) for i in range(7)]
    noms = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
    if user['role'] == 'Titulaire':
        with st.expander("➕ Ajouter un créneau"):
            c1, c2, c3, c4, c5 = st.columns(5)
            udf = pd.read_sql_query("SELECT id, nom, role FROM users ORDER BY id", conn)
            enom = c1.selectbox("Collaborateur", udf['nom'])
            eid = int(udf[udf['nom'] == enom]['id'].iloc[0])
            erole = udf[udf['nom'] == enom]['role'].iloc[0]
            jchoisi = c2.selectbox("Jour", jours, format_func=lambda d: f"{noms[d.weekday()]} {d.strftime('%d/%m/%Y')}")
            ctype = c3.selectbox("Horaire", ["Matin (09:00-13:00)", "Après-midi (14:00-19:30)", "Samedi (09:00-12:30)", "Autre"])
            if ctype == "Matin (09:00-13:00)": hd, hf = time(9,0), time(13,0)
            elif ctype == "Après-midi (14:00-19:30)": hd, hf = time(14,0), time(19,30)
            elif ctype == "Samedi (09:00-12:30)": hd, hf = time(9,0), time(12,30)
            else: hd, hf = c4.time_input("Début", time(9,0)), c5.time_input("Fin", time(13,0))
            statut = st.radio("Statut", ["Travail", "École"], horizontal=True) if erole == "Alternante" else "Travail"
            if st.button("Enregistrer", type="primary"):
                exec_sql("INSERT INTO shifts (user_id, date_shift, heure_debut, heure_fin, type_creneau) VALUES (%s,%s,%s,%s,%s)", (eid, jchoisi.strftime("%Y-%m-%d"), hd.strftime("%H:%M"), hf.strftime("%H:%M"), statut))
                st.rerun()

        with st.expander("⚡ Générer automatiquement le roulement (Semaine A / Semaine B - 35h)", expanded=False):
            ca, cb, cc = st.columns([2, 1, 1])
            mode_sem = ca.radio("Cycle :", ["Semaine A (Samedi : Céline, Anaëlle, Caroline | Repos Flora : Jeudi)", "Semaine B (Samedi : Virginie, Flora, Caroline | Repos Flora : Vendredi)"])
            klara_ecole = cb.checkbox("Klara à l'école", value=False)
            if cc.button("🪄 Appliquer sur la semaine", type="primary"):
                for j in jours: exec_sql("DELETE FROM shifts WHERE date_shift = %s", (j.strftime("%Y-%m-%d"),))
                udf_map = dict(pd.read_sql_query("SELECT nom, id FROM users", conn).values)
                sk = "École" if klara_ecole else "Travail"
                if "Semaine A" in mode_sem:
                    plan = {
                        "Virginie": [(0,"09:00","13:00","Travail"),(0,"14:00","18:30","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","18:30","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","18:30","Travail"), (4,"09:00","13:00","Travail")],
                        "Caroline": [(0,"09:00","13:00","Travail"),(0,"15:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"15:00","19:30","Travail"), (3,"09:00","13:00","Travail"),(3,"15:00","19:30","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","19:30","Travail"), (5,"09:00","12:30","Travail")],
                        "Anaëlle":  [(0,"09:00","13:00","Travail"),(0,"14:00","18:00","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","18:00","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","17:45","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","17:45","Travail"), (5,"09:00","12:30","Travail")],
                        "Céline":   [(1,"09:00","13:00","Travail"),(1,"14:00","18:00","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","18:00","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","17:45","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","17:45","Travail"), (5,"09:00","12:30","Travail")],
                        "Flora":    [(0,"09:00","13:00","Travail"),(0,"14:00","19:00","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:00","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","18:30","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","18:30","Travail")],
                        "Klara":    [(0,"09:00","13:00",sk),(0,"14:00","17:00",sk), (1,"09:00","13:00",sk),(1,"14:00","17:00",sk), (2,"09:00","13:00",sk),(2,"14:00","17:00",sk), (3,"09:00","13:00",sk),(3,"14:00","17:00",sk), (4,"09:00","13:00",sk),(4,"14:00","17:00",sk)]
                    }
                else:
                    plan = {
                        "Virginie": [(0,"09:00","13:00","Travail"),(0,"14:00","18:00","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","18:00","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","18:00","Travail"), (4,"14:00","19:30","Travail"), (5,"09:00","12:30","Travail")],
                        "Caroline": [(0,"09:00","13:00","Travail"),(0,"15:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"15:00","19:30","Travail"), (3,"09:00","13:00","Travail"),(3,"15:00","19:30","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","19:30","Travail"), (5,"09:00","12:30","Travail")],
