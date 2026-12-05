import streamlit as st
import psycopg2
import pandas as pd
import smtplib
from fpdf import FPDF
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
    c.execute('CREATE TABLE IF NOT EXISTS users (id SERIAL PRIMARY KEY, nom TEXT UNIQUE, role TEXT, heures_contrat REAL, pin TEXT, est_admin INTEGER, solde_cp REAL DEFAULT 0)')
    c.execute('ALTER TABLE users ADD COLUMN IF NOT EXISTS solde_cp REAL DEFAULT 0')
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

def jours_ouvrables(d1_str, d2_str):
    try:
        d1 = datetime.strptime(str(d1_str), "%Y-%m-%d").date()
        d2 = datetime.strptime(str(d2_str), "%Y-%m-%d").date()
        if d2 < d1: return 0
        nb = 0
        cur = d1
        while cur <= d2:
            if cur.weekday() < 6:
                nb += 1
            cur += timedelta(days=1)
        return nb
    except Exception:
        return 0

def calculer_solde_cp_user(uid, solde_init):
    df_l = pd.read_sql_query("SELECT date_debut, date_fin FROM leaves WHERE user_id=%s AND type_conge='Congés Payés' AND statut='Validé' AND date_debut >= '2026-12-05'", conn, params=(int(uid),))
    pris = sum(jours_ouvrables(r['date_debut'], r['date_fin']) for _, r in df_l.iterrows())
    si = float(solde_init or 0.0)
    return round(si, 2), round(pris, 2), round(si - pris, 2)

def envoyer_notif_email(nom_emp, dd_fr, df_fr, type_c):
    try:
        if "SMTP_EMAIL" in st.secrets and "SMTP_PASSWORD" in st.secrets:
            dest = st.secrets.get("NOTIFY_EMAIL", st.secrets["SMTP_EMAIL"])
            msg = MIMEText(f"Bonjour Virginie,\n\n{nom_emp} demande des congés ({type_c}) du {dd_fr} au {df_fr}.")
            msg["Subject"] = f"🌴 Demande de congés : {nom_emp} ({dd_fr} au {df_fr})"
            msg["From"] = st.secrets["SMTP_EMAIL"]
            msg["To"] = dest
            with smtplib.SMTP_SSL("smtp." + "gmail.com", 465) as s:
                s.login(st.secrets["SMTP_EMAIL"], st.secrets["SMTP_PASSWORD"])
                s.send_message(msg)
    except Exception:
        pass

def calculer_duree(d1, d2):
    return round((datetime.strptime(d2, "%H:%M") - datetime.strptime(d1, "%H:%M")).total_seconds() / 3600.0, 2)

def presents_a(df, hhmm):
    t = datetime.strptime(hhmm, "%H:%M")
    return df[df.apply(lambda r: datetime.strptime(r['heure_debut'], "%H:%M") <= t < datetime.strptime(r['heure_fin'], "%H:%M"), axis=1)]

def verifier_jour(date_str):
    js = datetime.strptime(date_str, "%Y-%m-%d").weekday()
    if js == 6: return True, ["Dimanche (Fermé)"]
    df = pd.read_sql_query("SELECT u.nom, u.role, s.heure_debut, s.heure_fin, s.type_creneau FROM shifts s JOIN users u ON s.user_id = u.id WHERE s.date_shift = %s AND s.type_creneau IN ('Travail', 'Réunion')", conn, params=(date_str,))
    alertes = []
    requis = [("09:00", "13:00"), ("14:00", "19:30")] if js < 5 else [("09:00", "12:30")]
    df_ph = df[df['role'].isin(['Titulaire', 'Pharmacien'])]
    for r_deb, r_fin in requis:
        tc, te = datetime.strptime(r_deb, "%H:%M"), datetime.strptime(r_fin, "%H:%M")
        while tc < te:
            if presents_a(df_ph, tc.strftime("%H:%M")).empty:
                alertes.append(f"Pas de pharmacien à {tc.strftime('%H:%M')}")
                break
            tc += timedelta(minutes=30)
    p830 = presents_a(df, "08:30")
    if js == 3:
        if len(p830) < 5: alertes.append("Réunion 8h30-9h incomplète")
    else:
        if p830[p830['role'].isin(['Préparateur', 'Préparatrice'])].empty: alertes.append("Manque préparatrice 8h30 (commandes)")
    if js < 5:
        p1230 = presents_a(df, "12:30")
        nb_ph_1230 = len(p1230[p1230['role'].isin(['Titulaire', 'Pharmacien'])])
        nb_pr_1230 = len(p1230[p1230['role'].isin(['Préparateur', 'Préparatrice'])])
        if len(p1230) != 2 or nb_ph_1230 != 1 or nb_pr_1230 != 1:
            alertes.append("12h30-13h : doit être 1 pharma + 1 prép.")
        p1900 = presents_a(df, "19:00")
        nb_ph_1900 = len(p1900[p1900['role'].isin(['Titulaire', 'Pharmacien'])])
        nb_pr_1900 = len(p1900[p1900['role'].isin(['Préparateur', 'Préparatrice'])])
        if len(p1900) != 2 or nb_ph_1900 != 1 or nb_pr_1900 != 1:
            alertes.append("19h-19h30 : doit être 1 pharma + 1 prép.")
        if "Caroline" in p1900['nom'].values and "Virginie" in p1900['nom'].values:
            alertes.append("Virginie ne ferme pas quand Caroline est là")
    if alertes: return False, alertes
    return True, ["🟢 Règles & Pharma OK"]

def generer_pdf_planning(jours, noms, is_titulaire):
    _sem_ab = 'Semaine A' if (((lundi - date(2026, 12, 7)).days // 7) % 2 == 0) else 'Semaine B'
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    _ = pdf.add_page()
    _ = pdf.set_fill_color(20, 110, 90)
    _ = pdf.set_text_color(255, 255, 255)
    _ = pdf.set_font("Helvetica", "B", 15)
    titre = f"PHARMACIE DU MOULIN ROSE - Planning ({_type_semaine}) du {jours[0].strftime('%d/%m/%Y')} au {jours[5].strftime('%d/%m/%Y')}"
    _ = pdf.cell(0, 12, titre.encode("latin-1", "replace").decode("latin-1"), ln=True, align="C", fill=True)
    _ = pdf.ln(4)
    filtre_u = "" if is_titulaire else "WHERE role != 'Titulaire'"
    users_p = pd.read_sql_query(f"SELECT id, nom, role FROM users {filtre_u} ORDER BY id", conn)
    w_nom, w_jour = 37, 40
    _ = pdf.set_fill_color(230, 242, 238)
    _ = pdf.set_text_color(20, 60, 50)
    _ = pdf.set_font("Helvetica", "B", 10)
    _ = pdf.cell(w_nom, 10, "Collaboratrice", border=1, align="C", fill=True)
    for i in range(6):
        ent = f"{noms[i]} {jours[i].strftime('%d/%m')}"
        _ = pdf.cell(w_jour, 10, ent.encode("latin-1", "replace").decode("latin-1"), border=1, align="C", fill=True)
    _ = pdf.ln()
    _ = pdf.set_text_color(0, 0, 0)
    for idx_u, u in users_p.iterrows():
        fill_row = (idx_u % 2 == 1)
        _ = pdf.set_fill_color(248, 250, 252) if fill_row else pdf.set_fill_color(255, 255, 255)
        h_row = 22
        x0, y0 = pdf.get_x(), pdf.get_y()
        _ = pdf.set_font("Helvetica", "B", 10)
        _ = pdf.cell(w_nom, h_row, u['nom'].encode("latin-1", "replace").decode("latin-1"), border=1, align="C", fill=True)
        _ = pdf.set_font("Helvetica", "", 8.5)
        for i in range(6):
            ds = jours[i].strftime("%Y-%m-%d")
            df_c = pd.read_sql_query("SELECT heure_debut, heure_fin, type_creneau FROM shifts WHERE user_id=%s AND date_shift=%s ORDER BY heure_debut", conn, params=(int(u['id']), ds))
            lignes = []
            for _, r in df_c.iterrows():
                tag = " [Reunion]" if r['type_creneau'] == "Réunion" else (" [Ecole]" if r['type_creneau'] == "École" else "")
                lignes.append(f"{r['heure_debut']}-{r['heure_fin']}{tag}")
            txt = "\n".join(lignes) if lignes else "Repos"
            x_c = x0 + w_nom + i * w_jour
            _ = pdf.set_xy(x_c, y0)
            _ = pdf.rect(x_c, y0, w_jour, h_row, style="DF" if fill_row else "D")
            _ = pdf.multi_cell(w_jour, 5.2, txt.encode("latin-1", "replace").decode("latin-1"), border=0, align="C")
        _ = pdf.set_xy(x0, y0 + h_row)
    _ = pdf.ln(3)
    _ = pdf.set_font("Helvetica", "I", 8)
    _ = pdf.set_text_color(100, 100, 100)
    _ = pdf.cell(0, 6, f"Document edite le {datetime.now().strftime('%d/%m/%Y a %H:%M')} - Pharmacie du Moulin Rose".encode("latin-1", "replace").decode("latin-1"), align="R")
    return bytes(pdf.output())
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
    ctop1, ctop2 = st.columns([2, 1])
    d_ref = ctop1.date_input("Semaine du", date.today(), format="DD/MM/YYYY")
    lundi = d_ref - timedelta(days=d_ref.weekday())
    _type_semaine = 'Semaine A' if (((lundi - date(2026, 12, 7)).days // 7) % 2 == 0) else 'Semaine B'
    st.info(f"📅 Planning en cours : **{_type_semaine}** (du {lundi.strftime('%d/%m/%Y')} au {(lundi + timedelta(days=6)).strftime('%d/%m/%Y')})")
    jours = [lundi + timedelta(days=i) for i in range(7)]
    noms = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
    ctop2.write("")
    ctop2.download_button("🖨️ Télécharger le Planning PDF (Salle de pause)", data=generer_pdf_planning(jours, noms, user['role'] == 'Titulaire'), file_name=f"planning_semaine_{lundi.strftime('%d_%m_%Y')}.pdf", mime="application/pdf", type="primary")
    if user['role'] == 'Titulaire':
        with st.expander("➕ Ajouter un créneau"):
            c1, c2, c3, c4, c5 = st.columns(5)
            udf = pd.read_sql_query("SELECT id, nom, role FROM users ORDER BY id", conn)
            enom = c1.selectbox("Collaborateur", udf['nom'])
            eid = int(udf[udf['nom'] == enom]['id'].iloc[0])
            erole = udf[udf['nom'] == enom]['role'].iloc[0]
            jchoisi = c2.selectbox("Jour", jours, format_func=lambda d: f"{noms[d.weekday()]} {d.strftime('%d/%m/%Y')}")
            ctype = c3.selectbox("Horaire", ["Réunion (08:30-09:00)", "Commandes (08:30-09:00)", "Matin (09:00-12:30)", "Matin + Pause (09:00-13:00)", "Après-midi (14:00-19:30)", "Samedi (09:00-12:30)", "Autre"])
            if ctype == "Réunion (08:30-09:00)": hd, hf = time(8,30), time(9,0)
            elif ctype == "Commandes (08:30-09:00)": hd, hf = time(8,30), time(9,0)
            elif ctype == "Matin (09:00-12:30)": hd, hf = time(9,0), time(12,30)
            elif ctype == "Matin + Pause (09:00-13:00)": hd, hf = time(9,0), time(13,0)
            elif ctype == "Après-midi (14:00-19:30)": hd, hf = time(14,0), time(19,30)
            elif ctype == "Samedi (09:00-12:30)": hd, hf = time(9,0), time(12,30)
            else: hd, hf = c4.time_input("Début", time(9,0)), c5.time_input("Fin", time(13,0))
            opts_st = ["Travail", "École", "Réunion"] if erole == "Alternante" else ["Travail", "Réunion"]
            statut = st.radio("Statut", opts_st, horizontal=True, index=opts_st.index("Réunion") if ctype == "Réunion (08:30-09:00)" else 0)
            if st.button("Enregistrer", type="primary"):
                exec_sql("INSERT INTO shifts (user_id, date_shift, heure_debut, heure_fin, type_creneau) VALUES (%s,%s,%s,%s,%s)", (eid, jchoisi.strftime("%Y-%m-%d"), hd.strftime("%H:%M"), hf.strftime("%H:%M"), statut))
                st.rerun()

        with st.expander("⚡ Générer automatiquement le roulement (Semaine A / Semaine B)", expanded=False):
            ca, cb, cc = st.columns([2, 1, 1])
            mode_sem = ca.radio("Cycle :", ["Semaine A (Samedi : Céline, Anaëlle, Caroline | Repos Flora : Jeudi)", "Semaine B (Samedi : Virginie, Flora, Caroline | Repos Flora : Vendredi)"])
            klara_ecole = cb.checkbox("Klara à l'école", value=False)
            if cc.button("🧹 Vider la semaine"):
                for j in jours: exec_sql("DELETE FROM shifts WHERE date_shift = %s", (j.strftime("%Y-%m-%d"),))
                st.rerun()
            if cc.button("🪄 Appliquer sur la semaine", type="primary"):
                for j in jours: exec_sql("DELETE FROM shifts WHERE date_shift = %s", (j.strftime("%Y-%m-%d"),))
                udf_map = dict(pd.read_sql_query("SELECT nom, id FROM users", conn).values)
                sk = "École" if klara_ecole else "Travail"
                if "Semaine A" in mode_sem:
                    plan = {
                        "Virginie": [(0,"09:00","13:00","Travail"),(0,"14:00","18:30","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (2,"09:00","12:30","Travail"),(2,"14:00","18:30","Travail"), (3,"08:30","09:00","Réunion"),(3,"09:00","13:00","Travail"),(3,"14:00","18:30","Travail"), (4,"09:00","12:30","Travail")],
                        "Caroline": [(0,"09:00","12:30","Travail"),(0,"14:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","19:30","Travail"), (3,"08:30","09:00","Réunion"),(3,"09:00","12:00","Travail"),(3,"14:30","19:30","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","19:30","Travail"), (5,"09:00","12:30","Travail")],
                        "Anaëlle":  [(0,"09:00","12:30","Travail"),(0,"14:00","19:30","Travail"), (1,"08:30","12:30","Travail"),(1,"14:00","18:15","Travail"), (3,"08:30","09:00","Réunion"),(3,"09:00","12:30","Travail"),(3,"14:00","18:15","Travail"), (4,"09:00","12:30","Travail"),(4,"14:00","18:15","Travail"), (5,"08:30","12:30","Travail")],
                        "Céline":   [(1,"09:00","12:30","Travail"),(1,"14:00","18:30","Travail"), (2,"08:30","12:30","Travail"),(2,"14:00","19:30","Travail"), (3,"08:30","09:00","Réunion"),(3,"09:00","13:00","Travail"),(3,"14:30","19:30","Travail"), (4,"08:30","12:30","Travail"),(4,"14:00","19:30","Travail"), (5,"08:30","12:30","Travail")],
                        "Flora":    [(0,"08:30","13:00","Travail"),(0,"14:00","18:30","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","18:00","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","19:00","Travail")],
                        "Klara":    [(0,"09:00","12:30",sk),(0,"14:00","18:30",sk), (1,"09:00","12:30",sk),(1,"14:00","18:30",sk), (2,"09:00","12:30",sk),(2,"14:00","18:30",sk), (3,"08:30","09:00","Réunion"),(3,"09:00","12:30",sk),(3,"14:00","18:30",sk), (4,"09:00","12:30",sk),(4,"14:00","18:30",sk)]
                    }
                else:
                    plan = {
                        "Virginie": [(0,"09:00","13:00","Travail"),(0,"14:00","18:00","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (2,"09:00","12:30","Travail"),(2,"14:00","18:00","Travail"), (3,"08:30","09:00","Réunion"),(3,"09:00","13:00","Travail"),(3,"14:00","17:30","Travail"), (4,"14:00","19:00","Travail"), (5,"09:00","12:30","Travail")],
                        "Caroline": [(0,"09:00","12:30","Travail"),(0,"14:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","19:30","Travail"), (3,"08:30","09:00","Réunion"),(3,"09:00","12:00","Travail"),(3,"14:30","19:30","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","19:30","Travail"), (5,"09:00","12:30","Travail")],
                        "Anaëlle":  [(0,"09:00","12:30","Travail"),(0,"14:00","19:30","Travail"), (1,"08:30","12:30","Travail"),(1,"14:00","18:15","Travail"), (3,"08:30","09:00","Réunion"),(3,"09:00","12:30","Travail"),(3,"14:00","18:15","Travail"), (4,"09:00","12:30","Travail"),(4,"14:00","18:15","Travail")],
                        "Céline":   [(0,"08:30","12:30","Travail"),(0,"14:00","19:00","Travail"), (1,"09:00","12:30","Travail"),(1,"14:00","18:30","Travail"), (2,"08:30","12:30","Travail"),(2,"14:00","19:30","Travail"), (3,"08:30","09:00","Réunion"),(3,"09:00","12:30","Travail"),(3,"14:00","19:30","Travail"), (4,"08:30","13:00","Travail"),(4,"14:30","19:30","Travail")],
                        "Flora":    [(0,"09:00","13:00","Travail"),(0,"14:00","19:00","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","18:00","Travail"), (3,"08:30","09:00","Réunion"),(3,"09:00","13:00","Travail"),(3,"14:00","19:00","Travail"), (5,"08:30","12:30","Travail")],
                        "Klara":    [(0,"09:00","12:30",sk),(0,"14:00","18:30",sk), (1,"09:00","12:30",sk),(1,"14:00","18:30",sk), (2,"09:00","12:30",sk),(2,"14:00","18:30",sk), (3,"08:30","09:00","Réunion"),(3,"09:00","12:30",sk),(3,"14:00","18:30",sk), (4,"09:00","12:30",sk),(4,"14:00","18:30",sk)]
                    }
                for nom_emp, creneaux in plan.items():
                    uid = udf_map.get(nom_emp)
                    if uid:
                        for j_idx, hd, hf, st_c in creneaux:
                            exec_sql("INSERT INTO shifts (user_id, date_shift, heure_debut, heure_fin, type_creneau) VALUES (%s,%s,%s,%s,%s)", (uid, jours[j_idx].strftime("%Y-%m-%d"), hd, hf, st_c))
                st.rerun()
    cols = st.columns(7)
    for i, j in enumerate(jours):
        ds = j.strftime("%Y-%m-%d")
        with cols[i]:
            st.markdown(f"**{noms[i]} {j.strftime('%d/%m/%Y')}**")
            if i < 6:
                if user['role'] == 'Titulaire':
                    ok, msgs = verifier_jour(ds)
                    if ok:
                        st.caption(msgs[0])
                    else:
                        for m in msgs: st.error(f"⚠️ {m}")
                else:
                    st.caption("🏥 Ouvert")
            else:
                st.caption("🔒 Fermé")
            filtre_v = "" if user["role"] == "Titulaire" else "AND u.role != 'Titulaire' "
            dfj = pd.read_sql_query(f"SELECT s.id, u.nom, u.role, s.heure_debut, s.heure_fin, s.type_creneau FROM shifts s JOIN users u ON s.user_id = u.id WHERE s.date_shift = %s {filtre_v}ORDER BY s.heure_debut", conn, params=(ds,))
            for _, r in dfj.iterrows():
                if r['type_creneau'] == "École":
                    st.warning(f"🎓 **{r['nom']} (École)**\n\n{r['heure_debut']}-{r['heure_fin']}")
                elif r['type_creneau'] == "Réunion":
                    st.success(f"🤝 **{r['nom']} (Réunion)**\n\n{r['heure_debut']}-{r['heure_fin']}")
                else:
                    b = "⚕️" if r['role'] in ['Titulaire', 'Pharmacien'] else "💊"
                    st.info(f"{b} **{r['nom']}**\n\n{r['heure_debut']}-{r['heure_fin']}")
                if user['role'] == 'Titulaire':
                    cb1, cb2 = st.columns(2)
                    if cb1.button("✏️", key=f"e_{r['id']}", help="Modifier l'horaire (imprévu)"):
                        st.session_state[f"edit_{r['id']}"] = not st.session_state.get(f"edit_{r['id']}", False)
                    if cb2.button("🗑️", key=f"d_{r['id']}", help="Supprimer"):
                        exec_sql("DELETE FROM shifts WHERE id = %s", (r['id'],))
                        st.rerun()
                    if st.session_state.get(f"edit_{r['id']}", False):
                        with get_conn() as _c: users_edit = pd.read_sql_query("SELECT id, nom FROM users ORDER BY id", _c).to_dict('records')
                        noms_edit = [u['nom'] for u in users_edit]
                        idx_actuel = noms_edit.index(r['nom']) if r['nom'] in noms_edit else 0
                        n_nom = st.selectbox("Personnel", noms_edit, index=idx_actuel, key=f"nn_{r['id']}")
                        n_uid = next(u['id'] for u in users_edit if u['nom'] == n_nom)
                        t_deb = datetime.strptime(r['heure_debut'], "%H:%M").time()
                        t_fin = datetime.strptime(r['heure_fin'], "%H:%M").time()
                        nd = st.time_input("Début", t_deb, key=f"nd_{r['id']}")
                        nf = st.time_input("Fin", t_fin, key=f"nf_{r['id']}")
                        if st.button("✅ OK", key=f"ok_{r['id']}", type="primary"):
                            exec_sql("UPDATE shifts SET user_id = %s, heure_debut = %s, heure_fin = %s WHERE id = %s", (n_uid, nd.strftime("%H:%M"), nf.strftime("%H:%M"), r['id']))
                            st.session_state[f"edit_{r['id']}"] = False
                            st.rerun()

elif choix == "🌴 Congés":
    st.header("🌴 Congés & Absences")
    with st.form("fc"):
        c1, c2, c3 = st.columns(3)
        dd = c1.date_input("Date de début", date.today(), format="DD/MM/YYYY")
        df = c2.date_input("Date de fin", date.today(), format="DD/MM/YYYY")
        tc = c3.selectbox("Type de congé", ["Congés Payés", "RTT", "Maladie", "Formation"])
        if st.form_submit_button("Demander", type="primary"):
            exec_sql("INSERT INTO leaves (user_id, date_debut, date_fin, type_conge, statut) VALUES (%s,%s,%s,%s,%s)", (user['id'], dd.strftime("%Y-%m-%d"), df.strftime("%Y-%m-%d"), tc, "En attente"))
            envoyer_notif_email(user['nom'], dd.strftime("%d/%m/%Y"), df.strftime("%d/%m/%Y"), tc)
            st.success("✅ Demande transmise à Virginie !")
            st.rerun()
    st.divider()
    if user['role'] == 'Titulaire':
        df_leaves = pd.read_sql_query("SELECT l.id, l.user_id, u.nom, u.solde_cp, l.date_debut, l.date_fin, l.type_conge, l.statut FROM leaves l JOIN users u ON l.user_id = u.id ORDER BY l.id DESC", conn)
        for _, r in df_leaves.iterrows():
            ca, cb, cc, cd = st.columns([4.5,1,1,0.6])
            nb_j = jours_ouvrables(r['date_debut'], r['date_fin'])
            _, _, reste_cp = calculer_solde_cp_user(r['user_id'], r['solde_cp'])
            info_solde = f" — *{nb_j} j. ouvrables (Solde CP restant : {reste_cp} j.)*" if r['type_conge'] == "Congés Payés" else f" — *{nb_j} j.*"
            ca.write(f"**{r['nom']}** : du **{fmt_date_fr(r['date_debut'])}** au **{fmt_date_fr(r['date_fin'])}** ({r['type_conge']}){info_solde} — **{r['statut']}**")
            if r['statut'] == "En attente":
                if cb.button("✅ Valider", key=f"v_{r['id']}"): exec_sql("UPDATE leaves SET statut='Validé' WHERE id=%s", (r['id'],)); st.rerun()
                if cc.button("❌ Refuser", key=f"r_{r['id']}"): exec_sql("UPDATE leaves SET statut='Refusé' WHERE id=%s", (r['id'],)); st.rerun()
            if cd.button("🗑️", key=f"del_l_{r['id']}"):
                exec_sql("DELETE FROM leaves WHERE id=%s", (r['id'],))
                st.rerun()
    else:
        df_my = pd.read_sql_query("SELECT date_debut, date_fin, type_conge, statut FROM leaves WHERE user_id=%s ORDER BY id DESC", conn, params=(user['id'],))
        if not df_my.empty:
            df_my['date_debut'] = df_my['date_debut'].apply(fmt_date_fr)
            df_my['date_fin'] = df_my['date_fin'].apply(fmt_date_fr)
        st.dataframe(df_my, use_container_width=True, hide_index=True)

elif choix == "🚨 Gardes":
    st.header("🚨 Gardes Pharmaciens")
    if user['role'] == 'Titulaire':
        with st.form("fg"):
            c1, c2, c3, c4 = st.columns(4)
            ph = pd.read_sql_query("SELECT id, nom FROM users WHERE role IN ('Titulaire', 'Pharmacien')", conn)
            pn = c1.selectbox("Pharmacien", ph['nom'])
            pid = int(ph[ph['nom'] == pn]['id'].iloc[0])
            dg = c2.date_input("Date", date.today(), format="DD/MM/YYYY")
            tg = c3.selectbox("Type", ["Volet fermé", "Volet ouvert", "Nuit"])
            he = c4.number_input("Heures intervention", 0.0, 24.0, step=0.5)
            ind = st.number_input("Indemnité (€)", 0.0, 500.0, 75.0, step=5.0)
            if st.form_submit_button("Ajouter", type="primary"):
                exec_sql("INSERT INTO guards (user_id, date_garde, type_garde, heures_effectives, indemnite) VALUES (%s,%s,%s,%s,%s)", (pid, dg.strftime("%Y-%m-%d"), tg, he, ind))
                st.rerun()
    df_g = pd.read_sql_query("SELECT u.nom, g.date_garde, g.type_garde, g.heures_effectives, g.indemnite FROM guards g JOIN users u ON g.user_id = u.id ORDER BY g.date_garde DESC", conn)
    if not df_g.empty:
        df_g['date_garde'] = df_g['date_garde'].apply(fmt_date_fr)
    st.dataframe(df_g, use_container_width=True, hide_index=True)

elif choix == "📊 Compta & Équipe" and user['role'] == 'Titulaire':
    st.header("📊 Comptabilité & Équipe")
    mois = st.selectbox("Mois", [f"2026-{m:02d}" for m in range(1, 13)], index=datetime.now().month - 1)
    udf = pd.read_sql_query("SELECT * FROM users ORDER BY id", conn)
    sdf = pd.read_sql_query("SELECT * FROM shifts WHERE date_shift LIKE %s", conn, params=(f"{mois}%",))
    gdf = pd.read_sql_query("SELECT * FROM guards WHERE date_garde LIKE %s", conn, params=(f"{mois}%",))
    ldf = pd.read_sql_query("SELECT * FROM leaves WHERE statut='Validé' AND date_debut LIKE %s", conn, params=(f"{mois}%",))
    if not sdf.empty: sdf['semaine'] = pd.to_datetime(sdf['date_shift']).dt.isocalendar().week
    recap = []
    for _, u in udf.iterrows():
        us = sdf[sdf['user_id'] == u['id']]
        us_t = us[us['type_creneau'].isin(['Travail', 'Réunion'])]
        hn, hs = 0.0, 0.0
        if not us_t.empty:
            for _, gr in us_t.groupby('semaine'):
                h_sem = sum(calculer_duree(r['heure_debut'], r['heure_fin']) for _, r in gr.iterrows())
                if u['role'] == 'Titulaire': hn += h_sem
                elif h_sem > float(u['heures_contrat']): hn += float(u['heures_contrat']); hs += (h_sem - float(u['heures_contrat']))
                else: hn += h_sem
        he = sum(calculer_duree(r['heure_debut'], r['heure_fin']) for _, r in us[us['type_creneau'] == 'École'].iterrows())
        ug = gdf[gdf['user_id'] == u['id']]
        si, pris_cp, reste_cp = calculer_solde_cp_user(u['id'], u.get('solde_cp', 0.0))
        recap.append({"Nom": u['nom'], "Rôle": u['role'], "Contrat Hebdo (h)": u['heures_contrat'], "Heures Normales (h)": round(hn,2), "Heures Supp./Compl. (h)": round(hs,2), "Total Travail (h)": round(hn+hs,2), "Heures École (h)": round(he,2), "Heures Garde (h)": ug['heures_effectives'].sum(), "Primes Garde (€)": ug['indemnite'].sum(), "Solde CP Initial (j)": si, "CP Validés depuis 05/12 (j)": pris_cp, "Solde CP Restant (j)": reste_cp})
    dfr = pd.DataFrame(recap)
    st.dataframe(dfr, use_container_width=True, hide_index=True)
    st.download_button("📥 Export Comptable (CSV)", dfr.to_csv(index=False, sep=";").encode('utf-8-sig'), f"paie_{mois}.csv", "text/csv", type="primary")
    st.divider()
    st.subheader("👥 Paramètres de l'équipe & Soldes CP initiaux (au 05/12/2026)")
    for _, u in udf.iterrows():
        with st.form(f"eu_{u['id']}"):
            c1, c2, c3, c4, c5 = st.columns([2, 1, 1, 1.2, 0.8])
            nn = c1.text_input("Nom", u['nom'])
            nc = c2.number_input("Contrat (h)", value=float(u['heures_contrat']))
            np = c3.text_input("Code PIN", u['pin'])
            ns = c4.number_input("Solde CP initial (j)", value=float(u.get('solde_cp') or 0.0), step=0.5)
            if c5.form_submit_button("OK", type="primary"):
                exec_sql("UPDATE users SET nom=%s, heures_contrat=%s, pin=%s, solde_cp=%s WHERE id=%s", (nn, nc, np, ns, u['id']))
                st.rerun()
    st.divider()
    if st.button('⚠️ Effacer les données de test avant le 07/12/2026'):
        exec_sql("DELETE FROM shifts")
        exec_sql("DELETE FROM guards")
        exec_sql("DELETE FROM leaves")
        st.success('Base de données nettoyée avant le 07/12/2026 !')
        st.rerun()
