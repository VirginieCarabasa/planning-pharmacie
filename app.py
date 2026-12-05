import streamlit as st
import psycopg2
import pandas as pd
from datetime import datetime, date, time, timedelta

st.set_page_config(page_title="Planning Pharmacie", page_icon="⚕️", layout="wide")

@st.cache_resource
def init_db():
    conn = psycopg2.connect(st.secrets['DATABASE_URL'])
    conn.autocommit = True
    c = conn.cursor()
    c.execute('CREATE TABLE IF NOT EXISTS users (id SERIAL PRIMARY KEY, nom TEXT UNIQUE, role TEXT, heures_contrat REAL, pin TEXT, est_admin INTEGER)')
    c.execute('CREATE TABLE IF NOT EXISTS shifts (id SERIAL PRIMARY KEY, user_id INTEGER, date_shift TEXT, heure_debut TEXT, heure_fin TEXT, type_creneau TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS leaves (id SERIAL PRIMARY KEY, user_id INTEGER, date_debut TEXT, date_fin TEXT, type_conge TEXT, statut TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS guards (id SERIAL PRIMARY KEY, user_id INTEGER, date_garde TEXT, type_garde TEXT, heures_effectives REAL, indemnite REAL)')
    c.execute("SELECT COUNT(*) FROM users")
    if c.fetchone()[0] == 0:
        equipe = [("Virginie", "Titulaire", 35.0, "1234", 1), ("Caroline", "Pharmacien", 35.0, "0000", 0), ("Anaëlle", "Préparatrice", 35.0, "0000", 0), ("Céline", "Préparatrice", 35.0, "0000", 0), ("Flora", "Préparatrice", 35.0, "0000", 0), ("Klara", "Alternante", 35.0, "0000", 0)]
        c.executemany("INSERT INTO users (nom, role, heures_contrat, pin, est_admin) VALUES (%s, %s, %s, %s, %s)", equipe)
        
    c.execute("UPDATE users SET est_admin = CASE WHEN role = 'Titulaire' THEN 1 ELSE 0 END")
    return conn

conn = init_db()

def exec_sql(q, p=None):
    cur = conn.cursor()
    cur.execute(q, p or ())

import smtplib
from email.mime.text import MIMEText

def fmt_date_fr(ds):
    try: return datetime.strptime(str(ds), "%Y-%m-%d").strftime("%d/%m/%Y")
    except: return str(ds)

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
    except: pass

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
    st.title("⚕️ Connexion - Planning Officine")
    users_df = pd.read_sql_query("SELECT * FROM users", conn)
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
st.sidebar.caption("Titulaire (Gérante)" if user['role'] == "Titulaire" else f"{user['role']} ({user['heures_contrat']}h)")
menu = ["📅 Planning", "🌴 Congés", "🚨 Gardes"] + (["📊 Compta & Équipe"] if user['role'] == 'Titulaire' else [])
choix = st.sidebar.radio("Menu", menu)
if st.sidebar.button("Déconnexion"):
    st.session_state.user = None
    st.rerun()

if user['role'] == 'Titulaire':
    nb_att = int(pd.read_sql_query("SELECT COUNT(*) AS n FROM leaves WHERE statut='En attente'", conn)['n'].iloc[0])
    if nb_att > 0:
        st.warning(f"🔔 **Notification :** Vous avez **{nb_att} demande(s) de congés** en attente de validation dans **Congés**!") 
        if choix == "📅 Planning":
    st.header("📅 Planning Hebdomadaire")
    d_ref = st.date_input("Semaine du", date.today(), format="DD/MM/YYYY")
    lundi = d_ref - timedelta(days=d_ref.weekday())
    jours = [lundi + timedelta(days=i) for i in range(7)]
    noms = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
    if user['role'] == 'Titulaire':
        with st.expander("➕ Ajouter un créneau"):
            c1, c2, c3, c4, c5 = st.columns(5)
            udf = pd.read_sql_query("SELECT id, nom, role FROM users", conn)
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
    if user['role'] == 'Titulaire':
        with st.expander("⚡ Générer automatiquement le roulement (Semaine A / Semaine B - 35h)", expanded=True):
            ca, cb, cc = st.columns([2, 1, 1])
            mode_sem = ca.radio("Choisir le cycle pour cette semaine :", [
                "Semaine A (Samedi : Céline, Anaëlle, Caroline | Repos Flora : Jeudi)",
                "Semaine B (Samedi : Virginie, Flora, Caroline | Repos Flora : Vendredi)"
            ])
            klara_ecole = cb.checkbox("Klara à l'école cette semaine", value=False)
            if cc.button("🪄 Appliquer sur la semaine", type="primary"):
                for j in jours:
                    exec_sql("DELETE FROM shifts WHERE date_shift = %s", (j.strftime("%Y-%m-%d"),))
                
                udf_map = dict(pd.read_sql_query("SELECT nom, id FROM users", conn).values)
                statut_klara = "École" if klara_ecole else "Travail"
                
                if "Semaine A" in mode_sem:
                    plan = {
                        "Virginie": [(0,"09:00","13:00","Travail"),(0,"14:00","18:30","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","18:30","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","18:30","Travail"), (4,"09:00","13:00","Travail")],
                        "Caroline": [(0,"09:00","13:00","Travail"),(0,"15:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"15:00","19:30","Travail"), (3,"09:00","13:00","Travail"),(3,"15:00","19:30","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","19:30","Travail"), (5,"09:00","12:30","Travail")],
                        "Anaëlle":  [(0,"09:00","13:00","Travail"),(0,"14:00","18:00","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","17:45","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","17:45","Travail"), (5,"09:00","12:30","Travail")],
                        "Céline":   [(1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","18:00","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","17:45","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","17:45","Travail"), (5,"09:00","12:30","Travail")],
                        "Flora":    [(0,"09:00","13:00","Travail"),(0,"14:00","19:00","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:00","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","18:30","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","18:30","Travail")],
                        "Klara":    [(0,"09:00","13:00",statut_klara),(0,"14:00","17:00",statut_klara), (1,"09:00","13:00",statut_klara),(1,"14:00","17:00",statut_klara), (2,"09:00","13:00",statut_klara),(2,"14:00","17:00",statut_klara), (3,"09:00","13:00",statut_klara),(3,"14:00","17:00",statut_klara), (4,"09:00","13:00",statut_klara),(4,"14:00","17:00",statut_klara)]
                    }
                else:
                    plan = {
                        "Virginie": [(0,"09:00","13:00","Travail"),(0,"14:00","18:00","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","18:00","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","18:00","Travail"), (4,"14:00","19:30","Travail"), (5,"09:00","12:30","Travail")],
                        "Caroline": [(0,"09:00","13:00","Travail"),(0,"15:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"15:00","19:30","Travail"), (3,"09:00","13:00","Travail"),(3,"15:00","19:30","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","19:30","Travail"), (5,"09:00","12:30","Travail")],
                        "Anaëlle":  [(0,"09:00","13:00","Travail"),(0,"14:00","19:00","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:00","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","18:30","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","18:30","Travail")],
                        "Céline":   [(1,"09:00","13:00","Travail"),(1,"14:00","19:00","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","19:00","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","18:30","Travail"), (4,"09:00","13:00","Travail"),(4,"14:00","18:30","Travail")],
                        "Flora":    [(0,"09:00","13:00","Travail"),(0,"14:00","18:00","Travail"), (1,"09:00","13:00","Travail"),(1,"14:00","19:30","Travail"), (2,"09:00","13:00","Travail"),(2,"14:00","17:45","Travail"), (3,"09:00","13:00","Travail"),(3,"14:00","17:45","Travail"), (5,"09:00","12:30","Travail")],
                        "Klara":    [(0,"09:00","13:00",statut_klara),(0,"14:00","17:00",statut_klara), (1,"09:00","13:00",statut_klara),(1,"14:00","17:00",statut_klara), (2,"09:00","13:00",statut_klara),(2,"14:00","17:00",statut_klara), (3,"09:00","13:00",statut_klara),(3,"14:00","17:00",statut_klara), (4,"09:00","13:00",statut_klara),(4,"14:00","17:00",statut_klara)]
                    }
                for nom_emp, creneaux in plan.items():
                    uid = udf_map.get(nom_emp)
                    if uid:
                        for j_idx, hd, hf, st_c in creneaux:
                            exec_sql("INSERT INTO shifts (user_id, date_shift, heure_debut, heure_fin, type_creneau) VALUES (%s,%s,%s,%s,%s)",
                                         (uid, jours[j_idx].strftime("%Y-%m-%d"), hd, hf, st_c))
                
                st.success("Planning généré (35h / personne) !")
                st.rerun()

        cols = st.columns(7)
        for i, j in enumerate(jours):
            ds = j.strftime("%Y-%m-%d")
            with cols[i]:
                st.markdown(f"**{noms[i]} {j.strftime('%d/%m/%Y')}**")
                if i < 6:
                    ok, msg = verifier_pharma(ds)
                    if ok: st.caption(msg)
                    else: st.error(msg)
                else: st.caption("🔒 Fermé")
                filtre_v = "" if user["role"] == "Titulaire" else "AND u.role != 'Titulaire' "
                dfj = pd.read_sql_query(f"SELECT s.id, u.nom, u.role, s.heure_debut, s.heure_fin, s.type_creneau FROM shifts s JOIN users u ON s.user_id = u.id WHERE s.date_shift = %s {filtre_v}ORDER BY s.heure_debut", conn, params=(ds,))
                for _, r in dfj.iterrows():
                    b = "🎓" if r['type_creneau'] == "École" else ("⚕️" if r['role'] in ['Titulaire', 'Pharmacien'] else "💊")
                    if r['type_creneau'] == "École":
                        st.warning(f"🎓 **{r['nom']} (École)**\n\n{r['heure_debut']}-{r['heure_fin']}")
                    else:
                        st.info(f"{b} **{r['nom']}**\n\n{r['heure_debut']}-{r['heure_fin']}")
                    if user['role'] == 'Titulaire' and st.button("🗑️", key=f"d_{r['id']}"):
                        exec_sql("DELETE FROM shifts WHERE id = %s", (r['id'],))
                        
                        st.rerun()

elif choix == "🌴 Congés":
    st.header("🌴 Congés & Absences")
    with st.form("fc"):
        c1, c2, c3 = st.columns(3)
        dd, df = c1.date_input("Début", date.today(), format="DD/MM/YYYY"), c2.date_input("Fin", date.today(), format="DD/MM/YYYY")
        tc = c3.selectbox("Type", ["Congés Payés", "RTT", "Maladie", "Formation"])
        if st.form_submit_button("Demander"):
            exec_sql("INSERT INTO leaves (user_id, date_debut, date_fin, type_conge, statut) VALUES (%s,%s,%s,%s,%s)", (user['id'], dd.strftime("%Y-%m-%d"), df.strftime("%Y-%m-%d"), tc, "En attente")); envoyer_notif_email(user['nom'], dd.strftime("%d/%m/%Y"), df.strftime("%d/%m/%Y"), tc)
            
            st.rerun()
    if user['role'] == 'Titulaire':
        for _, r in pd.read_sql_query("SELECT l.id, u.nom, l.date_debut, l.date_fin, l.type_conge, l.statut FROM leaves l JOIN users u ON l.user_id = u.id ORDER BY l.id DESC", conn).iterrows():
            ca, cb, cc, cd = st.columns([4,1,1,0.5])
            ca.write(f"**{r['nom']}** : {fmt_date_fr(r['date_debut'])} au {fmt_date_fr(r['date_fin'])} ({r['type_conge']}) — **{r['statut']}**")
            if r['statut'] == "En attente":
                if cb.button("✅", key=f"v_{r['id']}"):
                    exec_sql("UPDATE leaves SET statut='Validé' WHERE id=%s", (r['id'],))
                st.rerun()
                if cc.button("❌", key=f"r_{r['id']}"):
                    exec_sql("UPDATE leaves SET statut='Refusé' WHERE id=%s", (r['id'],))
            st.rerun()         
            if cd.button("🗑️", key=f"del_l_{r['id']}"):
                     exec_sql("DELETE FROM leaves WHERE id=%s", (r['id'],))
                     st.rerun()

    else:
        st.dataframe(pd.read_sql_query("SELECT date_debut, date_fin, type_conge, statut FROM leaves WHERE user_id=%s", conn, params=(user['id'],)), use_container_width=True)

elif choix == "🚨 Gardes":
    st.header("🚨 Gardes Pharmaciens")
    if user['role'] == 'Titulaire':
        with st.form("fg"):
            c1, c2, c3, c4 = st.columns(4)
            ph = pd.read_sql_query("SELECT id, nom FROM users WHERE role IN ('Titulaire', 'Pharmacien')", conn)
            pn = c1.selectbox("Pharmacien", ph['nom'])
            pid = int(ph[ph['nom'] == pn]['id'].iloc[0])
            dg, tg = c2.date_input("Date", date.today(), format="DD/MM/YYYY"), c3.selectbox("Type", ["Volet fermé", "Volet ouvert", "Nuit"])
            he = c4.number_input("Heures intervention", 0.0, 24.0, step=0.5)
            ind = st.number_input("Indemnité (€)", 0.0, 500.0, 75.0, step=5.0)
            if st.form_submit_button("Ajouter"):
                exec_sql("INSERT INTO guards (user_id, date_garde, type_garde, heures_effectives, indemnite) VALUES (%s,%s,%s,%s,%s)", (pid, dg.strftime("%Y-%m-%d"), tg, he, ind))
                
                st.rerun()
    st.dataframe(pd.read_sql_query("SELECT u.nom, g.date_garde, g.type_garde, g.heures_effectives, g.indemnite FROM guards g JOIN users u ON g.user_id = u.id ORDER BY g.date_garde DESC", conn), use_container_width=True)

elif choix == "📊 Compta & Équipe" and user['role'] == 'Titulaire':
    st.header("📊 Comptabilité & Équipe")
    mois = st.selectbox("Mois", [f"2026-{m:02d}" for m in range(1, 13)], index=datetime.now().month - 1)
    udf = pd.read_sql_query("SELECT * FROM users", conn)
    sdf = pd.read_sql_query("SELECT * FROM shifts WHERE date_shift LIKE %s", conn, params=(f"{mois}%",))
    gdf = pd.read_sql_query("SELECT * FROM guards WHERE date_garde LIKE %s", conn, params=(f"{mois}%",))
    ldf = pd.read_sql_query("SELECT * FROM leaves WHERE statut='Validé' AND date_debut LIKE %s", conn, params=(f"{mois}%",))
    
    if not sdf.empty:
        sdf['semaine'] = pd.to_datetime(sdf['date_shift']).dt.isocalendar().week
        
    recap = []
    for _, u in udf.iterrows():
        us = sdf[sdf['user_id'] == u['id']]
        us_travail = us[us['type_creneau'] == 'Travail']
        
        h_normales_tot = 0.0
        h_supp_tot = 0.0
        
        if not us_travail.empty:
            for sem, groupe in us_travail.groupby('semaine'):
                h_sem = sum(calculer_duree(r['heure_debut'], r['heure_fin']) for _, r in groupe.iterrows())
                contrat = float(u['heures_contrat'])
                if u['role'] == 'Titulaire':
                    h_normales_tot += h_sem
                elif h_sem > contrat:
                    h_normales_tot += contrat
                    h_supp_tot += (h_sem - contrat)
                else:
                    h_normales_tot += h_sem
                    
        he = sum(calculer_duree(r['heure_debut'], r['heure_fin']) for _, r in us[us['type_creneau'] != 'Travail'].iterrows())
        ug = gdf[gdf['user_id'] == u['id']]
        
        recap.append({
            "Nom": u['nom'],
            "Rôle": u['role'],
            "Contrat Hebdo (h)": u['heures_contrat'],
            "Heures Normales (h)": round(h_normales_tot, 2),
            "Heures Supp./Compl. (h)": round(h_supp_tot, 2),
            "Total Travail (h)": round(h_normales_tot + h_supp_tot, 2),
            "Heures École (h)": round(he, 2),
            "Heures Garde (h)": ug['heures_effectives'].sum(),
            "Primes Garde (€)": ug['indemnite'].sum(),
            "Congés Validés": len(ldf[ldf['user_id'] == u['id']])
        })
    dfr = pd.DataFrame(recap)
    st.dataframe(dfr, use_container_width=True)
    st.caption("ℹ️ Les heures supplémentaires sont calculées automatiquement par semaine civile au-delà du contrat hebdomadaire de chaque collaborateur.")
    st.download_button("📥 Export Comptable (CSV)", dfr.to_csv(index=False, sep=";").encode('utf-8-sig'), f"paie_{mois}.csv", "text/csv", type="primary")
    st.divider()
    for _, u in udf.iterrows():
        with st.form(f"eu_{u['id']}"):
            c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
            nn, nc, np = c1.text_input("Nom", u['nom']), c2.number_input("Contrat", value=float(u['heures_contrat'])), c3.text_input("PIN", u['pin'])
            if c4.form_submit_button("OK"):
                exec_sql("UPDATE users SET nom=%s, heures_contrat=%s, pin=%s WHERE id=%s", (nn, nc, np, u['id']))
                st.rerun()
