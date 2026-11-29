/**
 * Tableau de bord candidat (rôle C) — route protégée par CoquilleTableau.
 *
 * Sections : profil (table 17), recommandations (table 20) avec acceptation /
 * rejet, QCM adaptatif, prise de rendez-vous (table 21), notifications et
 * droits RGPD (export + effacement). Toutes les données sont chargées via
 * l'API avec cookies httpOnly ; aucun jeton n'est manipulé côté navigateur.
 *
 * Les états chargement / erreur / vide sont affichés pour chaque bloc.
 */
'use client';

import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { CoquilleTableau } from '@/components/CoquilleTableau';
import { EnteteSection, EtatChargement, EtatErreur, EtatVide, Pastille } from '@/components/Etats';
import { api } from '@/lib/api';
import {
  LIBELLES_STATUT_DOSSIER,
  type Candidat,
  type Creneau,
  type Formation,
  type MiseAJourProfil,
  type Notification,
  type QCM,
  type Recommandation,
  type RendezVous,
  type ReponsesQCM,
  type ResultatQCM,
} from '@/lib/types';

/** Sections du menu latéral. */
const LIENS = [
  { href: '#profil', libelle: 'Mon profil' },
  { href: '#recommandations', libelle: 'Recommandations' },
  { href: '#qcm', libelle: 'QCM d’orientation' },
  { href: '#rendez-vous', libelle: 'Entretien' },
  { href: '#notifications', libelle: 'Notifications' },
  { href: '#rgpd', libelle: 'Mes données (RGPD)' },
];

export default function PageCandidat() {
  const [candidat, setCandidat] = useState<Candidat | null>(null);
  const [recommandations, setRecommandations] = useState<Recommandation[]>([]);
  const [rendezVous, setRendezVous] = useState<RendezVous[]>([]);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [formations, setFormations] = useState<Formation[]>([]);
  const [creneaux, setCreneaux] = useState<Creneau[]>([]);

  const [chargement, setChargement] = useState(true);
  const [erreurs, setErreurs] = useState<Record<string, unknown>>({});
  const [message, setMessage] = useState<string | null>(null);

  // Formulaire d'édition du profil.
  const [profil, setProfil] = useState<MiseAJourProfil>({});
  // QCM actif et réponses choisies.
  const [qcm, setQcm] = useState<QCM | null>(null);
  const [reponses, setReponses] = useState<ReponsesQCM>({});
  const [resultatQCM, setResultatQCM] = useState<ResultatQCM | null>(null);
  // Rejet de recommandation : motif saisi avant envoi.
  const [rejetEnCours, setRejetEnCours] = useState<number | null>(null);
  const [motifRejet, setMotifRejet] = useState('');
  // Confirmation en deux temps de l'effacement RGPD.
  const [confirmationEffacement, setConfirmationEffacement] = useState(false);

  /** Recharge l'ensemble des données du tableau de bord. */
  const charger = useCallback(async () => {
    setChargement(true);
    setErreurs({});
    const taches: Array<[string, Promise<unknown>]> = [
      ['profil', api.monDossier()],
      ['recommandations', api.mesRecommandations()],
      ['rendezVous', api.mesRendezVous()],
      ['notifications', api.notifications()],
      ['formations', api.formations()],
      ['creneaux', api.creneaux()],
    ];
    const resultats = await Promise.allSettled(taches.map(([, tache]) => tache));
    resultats.forEach((resultat, index) => {
      const cle = taches[index][0];
      if (resultat.status === 'rejected') {
        setErreurs((precedent) => ({ ...precedent, [cle]: resultat.reason }));
      }
    });

    if (resultats[0].status === 'fulfilled') {
      const valeur = resultats[0].value as Candidat;
      setCandidat(valeur);
      setProfil({
        interets: valeur.interets ?? [],
        objectif_professionnel: valeur.objectif_professionnel ?? '',
        etablissement_vise: valeur.etablissement_vise ?? 'indifférent',
        niveau_etudes: valeur.niveau_etudes,
      });
    }
    if (resultats[1].status === 'fulfilled') setRecommandations((resultats[1].value as { donnees: Recommandation[] }).donnees ?? []);
    if (resultats[2].status === 'fulfilled') setRendezVous((resultats[2].value as { donnees: RendezVous[] }).donnees ?? []);
    if (resultats[3].status === 'fulfilled') setNotifications((resultats[3].value as { donnees: Notification[] }).donnees ?? []);
    if (resultats[4].status === 'fulfilled') setFormations((resultats[4].value as { donnees: Formation[] }).donnees ?? []);
    if (resultats[5].status === 'fulfilled') setCreneaux((resultats[5].value as { donnees: Creneau[] }).donnees ?? []);
    setChargement(false);
  }, []);

  useEffect(() => { void charger(); }, [charger]);

  /** Sauvegarde du profil via PATCH /candidates/me/profile. */
  const enregistrerProfil = async (evenement: FormEvent<HTMLFormElement>) => {
    evenement.preventDefault();
    setMessage(null);
    try {
      const modifie = await api.modifierProfil(profil);
      setCandidat(modifie);
      setMessage('Profil mis à jour avec succès.');
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, formulaire: cause }));
    }
  };

  /** Accepte une recommandation : déclenche la préinscription côté backend. */
  const accepter = async (id: number) => {
    setMessage(null);
    try {
      await api.accepterRecommandation(id);
      setMessage('Recommandation acceptée : votre pré-inscription est enregistrée.');
      await charger();
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, recommandations: cause }));
    }
  };

  /** Refuse une recommandation avec motif obligatoire. */
  const refuser = async (id: number) => {
    if (!motifRejet.trim()) return;
    setMessage(null);
    try {
      await api.refuserRecommandation(id, { motif: motifRejet });
      setRejetEnCours(null);
      setMotifRejet('');
      setMessage('Recommandation refusée : une nouvelle orientation sera proposée.');
      await charger();
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, recommandations: cause }));
    }
  };

  /** Génère un QCM pour une formation réellement présente au catalogue. */
  const genererQCM = async () => {
    setMessage(null);
    const formation =
      formations.find((f) => candidat?.etablissement_vise === f.universite) ?? formations[0];
    if (!formation) {
      setErreurs((precedent) => ({
        ...precedent,
        qcm: new Error('Aucune formation réelle disponible : impossible de générer un QCM.'),
      }));
      return;
    }
    try {
      const nouveau = await api.genererQCM(formation.id);
      setQcm(nouveau);
      setReponses({});
      setResultatQCM(null);
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, qcm: cause }));
    }
  };

  /** Soumet les réponses du QCM (identifiants de réponses persistés). */
  const soumettreQCM = async () => {
    if (!qcm) return;
    try {
      const resultat = await api.soumettreQCM(qcm.id, reponses);
      setResultatQCM(resultat);
      setMessage(`QCM terminé : score ${Math.round(resultat.score)} %.`);
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, qcm: cause }));
    }
  };

  /** Réserve un créneau d'entretien (table 21, statut initial « propose »). */
  const reserver = async (creneau: Creneau) => {
    if (!candidat) return;
    setMessage(null);
    try {
      await api.reserverRendezVous({
        candidat_id: candidat.id,
        enseignant_id: creneau.enseignant_id,
        dateHeure: creneau.date_heure,
        salleOuLien: creneau.lieu,
      });
      setMessage('Entretien proposé. Vous recevrez une confirmation par e-mail.');
      await charger();
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, rendezVous: cause }));
    }
  };

  /** Export RGPD : télécharge un Blob sans resource externe. */
  const exporter = async () => {
    try {
      const blob = await api.exporterDonnees();
      const lien = document.createElement('a');
      lien.href = URL.createObjectURL(blob);
      lien.download = `smartcampus-mes-donnees-${new Date().toISOString().slice(0, 10)}.json`;
      lien.click();
      URL.revokeObjectURL(lien.href);
      setMessage('Export de vos données téléchargé.');
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, rgpd: cause }));
    }
  };

  /** Effacement RGPD : confirmation en deux temps côté interface. */
  const effacer = async () => {
    if (!confirmationEffacement) {
      setConfirmationEffacement(true);
      return;
    }
    try {
      await api.effacerDonnees();
      setMessage('Demande d’effacement enregistrée. Vous serez déconnecté.');
      setConfirmationEffacement(false);
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, rgpd: cause }));
    }
  };

  return (
    <CoquilleTableau
      role="C"
      titre="Espace candidat"
      sousTitre="Suivez votre dossier, vos recommandations et votre parcours d'admission."
      liens={LIENS}
    >
      {message ? <div className="alerte alerte--ok" role="status">{message}</div> : null}
      {chargement ? <EtatChargement lignes={6} libelle="Chargement de votre dossier" /> : null}

      {/* ---------------- Profil ---------------- */}
      <section id="profil" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection
          titre="Mon profil"
          description="Les informations du dossier servent à personnaliser les recommandations."
          action={candidat ? <Pastille ton="nouveau">{LIBELLES_STATUT_DOSSIER[candidat.statut_dossier]}</Pastille> : undefined}
        />
        {erreurs.profil ? <EtatErreur erreur={erreurs.profil} surReessayer={() => void charger()} /> : null}
        {candidat ? (
          <div className="grille-tableau grille-tableau--2">
            <table className="fiche">
              <tbody>
                <tr><th>Nom complet</th><td>{candidat.prenom} {candidat.nom}</td></tr>
                <tr><th>E-mail</th><td>{candidat.email}</td></tr>
                <tr><th>Niveau d&apos;études</th><td>{candidat.niveau_etudes ?? 'Non renseigné'}</td></tr>
                <tr><th>Établissement visé</th><td>{candidat.etablissement_vise ?? 'Non renseigné'}</td></tr>
                <tr><th>Enseignant affecté</th><td>{candidat.enseignant_affecte_id ?? 'En attente d’affectation'}</td></tr>
                <tr><th>Spécialités</th><td>{candidat.specialites?.join(', ') || '—'}</td></tr>
              </tbody>
            </table>
            <form className="champs" onSubmit={enregistrerProfil}>
              <div className="champ">
                <label htmlFor="interets">Centres d&apos;intérêt (séparés par une virgule)</label>
                <input
                  id="interets"
                  value={(profil.interets ?? []).join(', ')}
                  onChange={(e) => setProfil({ ...profil, interets: e.target.value.split(',').map((v) => v.trim()).filter(Boolean).slice(0, 10) })}
                />
              </div>
              <div className="champ">
                <label htmlFor="objectif">Objectif professionnel</label>
                <textarea id="objectif" maxLength={500} value={profil.objectif_professionnel ?? ''} onChange={(e) => setProfil({ ...profil, objectif_professionnel: e.target.value })} />
              </div>
              <div className="champ">
                <label htmlFor="vise">Établissement visé</label>
                <select id="vise" value={profil.etablissement_vise ?? 'indifférent'} onChange={(e) => setProfil({ ...profil, etablissement_vise: e.target.value as MiseAJourProfil['etablissement_vise'] })}>
                  <option value="IIT">IIT</option><option value="ISB">ISB</option><option value="indifférent">Indifférent</option>
                </select>
              </div>
              {erreurs.formulaire ? <p className="erreur" role="alert">La mise à jour a échoué.</p> : null}
              <button type="submit" className="btn btn--encre btn--petit">Enregistrer mon profil</button>
            </form>
          </div>
        ) : null}
      </section>

      {/* ---------------- Recommandations ---------------- */}
      <section id="recommandations" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection titre="Recommandations" description="Parcours proposés avec score de compatibilité et justification." />
        {erreurs.recommandations ? <EtatErreur erreur={erreurs.recommandations} surReessayer={() => void charger()} /> : null}
        {!erreurs.recommandations && recommandations.length === 0 && !chargement ? (
          <EtatVide titre="Aucune recommandation" description="Enrichissez votre profil ou échangez avec l'assistant pour obtenir une orientation." />
        ) : null}
        <div className="grille-tableau grille-tableau--2">
          {recommandations.flatMap((recommandation) => recommandation.parcours.map((parcours, index) => (
            <article className="carte" key={`${recommandation.id}-${index}`}>
              <span className="carte__num">{parcours.formation_nom}</span>
              <h3>Compatibilité {Math.round(parcours.score_compatibilite * 100)} %</h3>
              <div className="ligne-progression" aria-hidden="true"><span style={{ width: `${Math.round(parcours.score_compatibilite * 100)}%` }} /></div>
              <p>{parcours.justification}</p>
              <p className="aide"><strong>Avantages :</strong> {parcours.avantages.join(', ') || '—'}<br /><strong>Débouchés :</strong> {parcours.debouches.join(', ') || '—'}</p>
              <Pastille ton={recommandation.status === 'valide' ? 'ok' : 'nouveau'}>{recommandation.status}</Pastille>
              <div style={{ display: 'flex', gap: '.5rem', flexWrap: 'wrap', marginTop: '1rem' }}>
                <button type="button" className="btn btn--or btn--petit" onClick={() => void accepter(recommandation.id)}>Accepter</button>
                <button type="button" className="btn btn--ligne btn--petit" onClick={() => setRejetEnCours(recommandation.id)}>Refuser</button>
              </div>
              {rejetEnCours === recommandation.id ? (
                <div className="champ" style={{ marginTop: '.8rem' }}>
                  <label htmlFor={`motif-${recommandation.id}`}>Motif du refus</label>
                  <input id={`motif-${recommandation.id}`} value={motifRejet} maxLength={500} onChange={(e) => setMotifRejet(e.target.value)} />
                  <button type="button" className="btn btn--danger btn--petit" onClick={() => void refuser(recommandation.id)} disabled={!motifRejet.trim()}>Confirmer le refus</button>
                </div>
              ) : null}
            </article>
          )))}
        </div>
      </section>

      {/* ---------------- QCM ---------------- */}
      <section id="qcm" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection
          titre="QCM d'orientation"
          description="Questions adaptées à la formation visée, générées par l'agent."
          action={<button type="button" className="btn btn--encre btn--petit" onClick={() => void genererQCM()}>Générer un QCM</button>}
        />
        {erreurs.qcm ? <EtatErreur erreur={erreurs.qcm} /> : null}
        {!qcm && !erreurs.qcm ? <EtatVide titre="Aucun QCM en cours" description="Générez un QCM pour évaluer votre projet et préparer l'entretien." /> : null}
        {qcm ? (
          <form onSubmit={(e) => { e.preventDefault(); void soumettreQCM(); }}>
            <ol className="etapes">
              {qcm.questions.map((question) => (
                <li key={question.id}>
                  <strong>{question.contenu}</strong>
                  <div className="champs" style={{ gap: '.35rem', marginTop: '.5rem' }}>
                    {question.reponses.map((reponse) => (
                      <label key={reponse.id} style={{ fontFamily: 'var(--corps)', textTransform: 'none', letterSpacing: 0 }}>
                        <input
                          type="radio"
                          name={`question-${question.id}`}
                          checked={reponses[question.id] === reponse.id}
                          onChange={() => setReponses({ ...reponses, [question.id]: reponse.id })}
                          style={{ width: 'auto', marginRight: '.5rem' }}
                        />
                        {reponse.contenu}
                      </label>
                    ))}
                  </div>
                </li>
              ))}
            </ol>
            <button type="submit" className="btn btn--or btn--petit" disabled={Object.keys(reponses).length !== qcm.questions.length}>Envoyer mes réponses</button>
          </form>
        ) : null}
        {resultatQCM ? (
          <div className="alerte alerte--ok" role="status" style={{ marginTop: '1rem' }}>
            Score obtenu : <strong>{Math.round(resultatQCM.score)} %</strong>
            {resultatQCM.points_forts.length > 0 ? (
              <div>Points forts : {resultatQCM.points_forts.join(' ')}</div>
            ) : null}
            {resultatQCM.points_faibles.length > 0 ? (
              <div>À consolider : {resultatQCM.points_faibles.join(' ')}</div>
            ) : null}
            {resultatQCM.recommandations_entretien ? (
              <div>Entretien : {resultatQCM.recommandations_entretien}</div>
            ) : null}
          </div>
        ) : null}
      </section>

      {/* ---------------- Entretien ---------------- */}
      <section id="rendez-vous" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection titre="Entretien individuel" description="Choisissez un créneau proposé par un enseignant affecté." />
        {erreurs.rendezVous ? <EtatErreur erreur={erreurs.rendezVous} surReessayer={() => void charger()} /> : null}
        {rendezVous.length > 0 ? (
          <table className="table-admin">
            <thead><tr><th>Date</th><th>Lieu</th><th>Statut</th><th>Décision</th></tr></thead>
            <tbody>
              {rendezVous.map((rdv) => (
                <tr key={rdv.id}>
                  <td>{rdv.date_confirmee ?? rdv.date_proposee ?? '—'}</td>
                  <td>{rdv.lieu}</td>
                  <td><Pastille ton={rdv.status === 'confirme' ? 'ok' : 'nouveau'}>{rdv.status}</Pastille></td>
                  <td>{rdv.decision_finale ?? 'En attente'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <EtatVide titre="Aucun entretien" description="Sélectionnez un créneau ci-dessous pour proposer un entretien." />}
        <h3 style={{ fontSize: '1.05rem', margin: '1.4rem 0 .8rem' }}>Créneaux disponibles</h3>
        {erreurs.creneaux ? <EtatErreur erreur={erreurs.creneaux} /> : null}
        {creneaux.filter((c) => c.disponible).length === 0 && !erreurs.creneaux ? (
          <EtatVide titre="Aucun créneau disponible" description="Les créneaux sont publiés par les enseignants et le responsable." />
        ) : null}
        <div className="grille-tableau grille-tableau--3">
          {creneaux.filter((c) => c.disponible).map((creneau) => (
            <div className="carte" key={creneau.id}>
              <span className="carte__num">Enseignant #{creneau.enseignant_id}</span>
              <h3 style={{ fontSize: '1rem' }}>{new Date(creneau.date_heure).toLocaleString('fr-TN')}</h3>
              <p className="aide">{creneau.lieu}</p>
              <button type="button" className="btn btn--encre btn--petit" onClick={() => void reserver(creneau)}>Réserver ce créneau</button>
            </div>
          ))}
        </div>
      </section>

      {/* ---------------- Notifications ---------------- */}
      <section id="notifications" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection titre="Notifications" description="Confirmations, relances et rappels d'entretien." />
        {erreurs.notifications ? <EtatErreur erreur={erreurs.notifications} /> : null}
        {notifications.length === 0 && !erreurs.notifications ? <EtatVide titre="Aucune notification" description="Vos messages apparaîtront ici au fil de votre parcours." /> : null}
        <ul className="competences">
          {notifications.map((notification) => (
            <li key={notification.id} data-n={notification.lu ? '✓' : '•'}>
              <div>
                <strong style={{ fontFamily: 'var(--display)' }}>{notification.type}</strong>
                <p className="aide" style={{ margin: 0 }}>{notification.contenu}</p>
                <span className="carte__num">{new Date(notification.date).toLocaleString('fr-TN')}</span>
              </div>
            </li>
          ))}
        </ul>
      </section>

      {/* ---------------- RGPD ---------------- */}
      <section id="rgpd" className="carte-admin">
        <EnteteSection titre="Mes données personnelles" description="Droits d'accès et à l'effacement (RGPD)." />
        {erreurs.rgpd ? <EtatErreur erreur={erreurs.rgpd} /> : null}
        <div style={{ display: 'flex', gap: '.7rem', flexWrap: 'wrap' }}>
          <button type="button" className="btn btn--encre btn--petit" onClick={() => void exporter()}>Exporter mes données</button>
          <button type="button" className="btn btn--danger btn--petit" onClick={() => void effacer()}>
            {confirmationEffacement ? 'Confirmer l’effacement définitif' : 'Effacer mes données'}
          </button>
        </div>
        <p className="aide" style={{ marginTop: '.8rem' }}>
          L&apos;effacement supprime le dossier et les conversations associées. Cette action est irréversible.
        </p>
      </section>
    </CoquilleTableau>
  );
}
