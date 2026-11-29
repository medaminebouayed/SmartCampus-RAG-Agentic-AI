/**
 * Tableau de bord enseignant (rôle E) — route protégée.
 *
 * RÈGLE D'AFFECTATION STRICTE : un enseignant ne voit que les candidats qui
 * lui sont affectés (`enseignant_affecte_id`). Le backend applique Casbin et
 * renvoie `CANDIDATE_003` (403) pour tout autre dossier. Cette règle est
 * reflétée dans l'UI : filtre local défensif + panneau de démonstration qui
 * appelle réellement GET /candidates/999 et affiche l'erreur normalisée.
 */
'use client';

import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { CoquilleTableau } from '@/components/CoquilleTableau';
import { EnteteSection, EtatChargement, EtatErreur, EtatVide, Pastille } from '@/components/Etats';
import { utiliserAuth } from '@/components/AuthProvider';
import { api, ErreurService } from '@/lib/api';
import {
  LIBELLES_STATUT_DOSSIER,
  type Candidat,
  type Creneau,
  type DecisionFinale,
  type RendezVous,
  type ResultatQCM,
} from '@/lib/types';

const LIENS = [
  { href: '#affectes', libelle: 'Candidats affectés' },
  { href: '#qcm', libelle: 'Synthèse QCM' },
  { href: '#entretiens', libelle: 'Entretiens' },
  { href: '#creneaux', libelle: 'Créneaux' },
  { href: '#affectation', libelle: 'Règle d’affectation' },
];

export default function PageEnseignant() {
  const { utilisateur } = utiliserAuth();
  const [candidats, setCandidats] = useState<Candidat[]>([]);
  const [rendezVous, setRendezVous] = useState<RendezVous[]>([]);
  const [creneaux, setCreneaux] = useState<Creneau[]>([]);
  const [chargement, setChargement] = useState(true);
  const [erreurs, setErreurs] = useState<Record<string, unknown>>({});
  const [message, setMessage] = useState<string | null>(null);

  // Synthèse QCM.
  const [qcmId, setQcmId] = useState('1');
  const [synthese, setSynthese] = useState<ResultatQCM | null>(null);

  // Resultat d'entretien : décision + observations.
  const [rdvSelectionne, setRdvSelectionne] = useState<number | null>(null);
  const [decision, setDecision] = useState<DecisionFinale>('en_attente');
  const [observations, setObservations] = useState('');

  // Démonstration contrôle d'accès (CANDIDATE_003).
  const [controleAcces, setControleAcces] = useState<{ code: string; message: string } | null>(null);

  /** Charge les listes ; le backend filtre déjà les candidats affectés. */
  const charger = useCallback(async () => {
    setChargement(true);
    setErreurs({});
    const taches: Array<[string, Promise<unknown>]> = [
      ['candidats', api.listerCandidats({ limit: 100 })],
      ['rendezVous', api.rendezVousEnseignant()],
      ['creneaux', utilisateur ? api.creneaux(utilisateur.id) : api.creneaux()],
    ];
    const resultats = await Promise.allSettled(taches.map(([, t]) => t));
    resultats.forEach((resultat, index) => {
      if (resultat.status === 'rejected') {
        const cle = taches[index][0];
        setErreurs((precedent) => ({ ...precedent, [cle]: resultat.reason }));
      }
    });
    if (resultats[0].status === 'fulfilled') {
      const liste = (resultats[0].value as { donnees: Candidat[] }).donnees ?? [];
      // Filtre défensif : même si le backend changeait, aucun dossier non
      // affecté ne doit apparaître dans l'interface enseignant.
      setCandidats(liste.filter((candidat) => (
        !utilisateur || candidat.enseignant_affecte_id === utilisateur.id
      )));
    }
    if (resultats[1].status === 'fulfilled') setRendezVous((resultats[1].value as { donnees: RendezVous[] }).donnees ?? []);
    if (resultats[2].status === 'fulfilled') setCreneaux((resultats[2].value as { donnees: Creneau[] }).donnees ?? []);
    setChargement(false);
  }, [utilisateur]);

  useEffect(() => { void charger(); }, [charger]);

  /** Charge la synthèse pédagogique complète d'un QCM. */
  const chargerSynthese = async () => {
    const identifiant = Number(qcmId);
    if (!Number.isInteger(identifiant) || identifiant <= 0) return;
    setMessage(null);
    try {
      const resultat = await api.resultatQCM(identifiant);
      setSynthese(resultat);
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, qcm: cause }));
    }
  };

  /** Enregistre la décision finale d'admission (enseignant affecté uniquement). */
  const enregistrerIssue = async (evenement: FormEvent<HTMLFormElement>) => {
    evenement.preventDefault();
    if (rdvSelectionne === null) return;
    setMessage(null);
    try {
      await api.saisirIssue(rdvSelectionne, { decision_finale: decision, observations });
      setMessage('Décision d’entretien enregistrée.');
      setObservations('');
      await charger();
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, issue: cause }));
    }
  };

  /** Tente un accès à un dossier non affecté : attendu 403 CANDIDATE_003. */
  const testerAccesNonAffecte = async () => {
    setControleAcces(null);
    try {
      await api.candidatParId(999);
      setControleAcces({ code: 'ACCÈS_INATTENDU', message: 'Ce dossier aurait dû être refusé par la règle d’affectation.' });
    } catch (cause) {
      if (cause instanceof ErreurService) {
        // Message d'UI exigé par la règle de non-affectation, affiché en plus
        // du code métier renvoyé par le backend (403 CANDIDATE_003).
        const message = cause.code === 'CANDIDATE_003'
          ? 'Ce candidat ne vous est pas affecté.'
          : cause.message;
        setControleAcces({ code: cause.code, message });
      } else {
        setControleAcces({ code: 'ERREUR_INCONNUE', message: 'Impossible de vérifier la règle d’affectation.' });
      }
    }
  };

  return (
    <CoquilleTableau
      role="E"
      titre="Espace enseignant"
      sousTitre="Vous accédez uniquement aux dossiers des candidats qui vous sont affectés."
      liens={LIENS}
    >
      {message ? <div className="alerte alerte--ok" role="status">{message}</div> : null}
      {chargement ? <EtatChargement lignes={5} libelle="Chargement des dossiers affectés" /> : null}

      {/* ---------------- Candidats affectés ---------------- */}
      <section id="affectes" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection
          titre="Candidats affectés"
          description={`${candidats.length} dossier(s) accessibles — filtrés par enseignant_affecte_id.`
        }
        />
        {erreurs.candidats ? <EtatErreur erreur={erreurs.candidats} surReessayer={() => void charger()} /> : null}
        {candidats.length === 0 && !erreurs.candidats && !chargement ? (
          <EtatVide titre="Aucun candidat affecté" description="Le responsable doit valider une affectation pour rendre un dossier visible ici." />
        ) : null}
        <div className="tableau-defilant">
          <table className="table-admin">
            <thead><tr><th>Candidat</th><th>Niveau</th><th>Établissement visé</th><th>Statut du dossier</th></tr></thead>
            <tbody>
              {candidats.map((candidat) => (
                <tr key={candidat.id}>
                  <td><strong>{candidat.prenom} {candidat.nom}</strong><br /><span className="aide">{candidat.email}</span></td>
                  <td>{candidat.niveau_etudes ?? '—'}</td>
                  <td>{candidat.etablissement_vise ?? '—'}</td>
                  <td><Pastille ton="nouveau">{LIBELLES_STATUT_DOSSIER[candidat.statut_dossier]}</Pastille></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* ---------------- Synthèse QCM ---------------- */}
      <section id="qcm" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection titre="Synthèse des QCM" description="Points forts, points faibles et pistes d'entretien (accès étendu E/R)." />
        <form onSubmit={(e) => { e.preventDefault(); void chargerSynthese(); }} style={{ display: 'flex', gap: '.6rem', flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <div className="champ" style={{ maxWidth: '200px' }}>
            <label htmlFor="qcm-id">Identifiant du QCM</label>
            <input id="qcm-id" inputMode="numeric" value={qcmId} onChange={(e) => setQcmId(e.target.value.replace(/\D/g, ''))} />
          </div>
          <button type="submit" className="btn btn--encre btn--petit">Charger la synthèse</button>
        </form>
        {erreurs.qcm ? <EtatErreur erreur={erreurs.qcm} /> : null}
        {synthese ? (
          <div className="grille-tableau grille-tableau--3" style={{ marginTop: '1rem' }}>
            <div className="carte"><span className="carte__num">Score</span><h3>{Math.round(synthese.score)} %</h3></div>
            <div className="carte"><span className="carte__num">Points forts</span><p>{synthese.synthese?.points_forts?.join(', ') || '—'}</p></div>
            <div className="carte"><span className="carte__num">Points d’entretien</span><p>{synthese.synthese?.points_entretien?.join(', ') || '—'}</p></div>
          </div>
        ) : null}
      </section>

      {/* ---------------- Entretiens et décision ---------------- */}
      <section id="entretiens" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection titre="Entretiens" description="Saisie de la décision finale pour les candidats affectés." />
        {erreurs.rendezVous ? <EtatErreur erreur={erreurs.rendezVous} surReessayer={() => void charger()} /> : null}
        {rendezVous.length === 0 && !erreurs.rendezVous && !chargement ? (
          <EtatVide titre="Aucun entretien planifié" description="Les entretiens apparaissent après réservation par les candidats." />
        ) : null}
        <div className="tableau-defilant">
          <table className="table-admin">
            <thead><tr><th>Date</th><th>Candidat</th><th>Lieu</th><th>Décision</th><th></th></tr></thead>
            <tbody>
              {rendezVous.map((rdv) => (
                <tr key={rdv.id}>
                  <td>{rdv.date_confirmee ?? rdv.date_proposee ?? '—'}</td>
                  <td>#{rdv.candidat_id}</td>
                  <td>{rdv.lieu}</td>
                  <td>{rdv.decision_finale ?? <Pastille ton="nouveau">à statuer</Pastille>}</td>
                  <td><button type="button" className="btn btn--ligne btn--petit" onClick={() => setRdvSelectionne(rdv.id)}>Statuer</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {rdvSelectionne !== null ? (
          <form onSubmit={enregistrerIssue} className="champs" style={{ marginTop: '1.2rem', maxWidth: '560px' }}>
            <span className="etiquette">Entretien #{rdvSelectionne}</span>
            <div className="champ">
              <label htmlFor="decision">Décision finale</label>
              <select id="decision" value={decision} onChange={(e) => setDecision(e.target.value as DecisionFinale)}>
                <option value="admis">Admis</option>
                <option value="refuse">Refusé</option>
                <option value="en_attente">En attente</option>
                <option value="complement_demande">Complément demandé</option>
              </select>
            </div>
            <div className="champ">
              <label htmlFor="observations">Observations (max 2000 caractères)</label>
              <textarea id="observations" maxLength={2000} value={observations} onChange={(e) => setObservations(e.target.value)} />
            </div>
            {erreurs.issue ? <EtatErreur erreur={erreurs.issue} /> : null}
            <div style={{ display: 'flex', gap: '.6rem', flexWrap: 'wrap' }}>
              <button type="submit" className="btn btn--or btn--petit">Enregistrer la décision</button>
              <button type="button" className="btn btn--ligne btn--petit" onClick={() => setRdvSelectionne(null)}>Annuler</button>
            </div>
          </form>
        ) : null}
      </section>

      {/* ---------------- Créneaux ---------------- */}
      <section id="creneaux" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection titre="Mes créneaux" description="Disponibilités publiées pour les entretiens d'admission." />
        {erreurs.creneaux ? <EtatErreur erreur={erreurs.creneaux} /> : null}
        {creneaux.length === 0 && !erreurs.creneaux ? <EtatVide titre="Aucun créneau publié" description="Les disponibilités sont publiées via le service de rendez-vous." /> : null}
        <ul className="competences">
          {creneaux.map((creneau) => (
            <li key={creneau.id} data-n={creneau.disponible ? '✓' : '•'}>
              <div><strong>{new Date(creneau.date_heure).toLocaleString('fr-TN')}</strong><br /><span className="aide">{creneau.lieu}</span></div>
            </li>
          ))}
        </ul>
      </section>

      {/* ---------------- Règle d'affectation (CANDIDATE_003) ---------------- */}
      <section id="affectation" className="carte-admin" style={{ borderLeft: '3px solid var(--or)' }}>
        <EnteteSection
          titre="Règle d’affectation stricte"
          description="Un enseignant ne peut consulter, modifier ou saisir le résultat d’un entretien que pour ses candidats affectés."
          action={<button type="button" className="btn btn--ligne btn--petit" onClick={() => void testerAccesNonAffecte()}>Tester un accès non affecté</button>}
        />
        {controleAcces ? (
          <div className={`alerte ${controleAcces.code === 'CANDIDATE_003' ? 'alerte--ok' : 'alerte--erreur'}`} role="status">
            <strong>{controleAcces.code}</strong> — {controleAcces.message}
            <p className="aide" style={{ marginBottom: 0 }}>
              {controleAcces.code === 'CANDIDATE_003'
                ? 'Accès refusé conformément à la matrice Casbin : le dossier #999 n’est affecté à aucun enseignant.'
                : 'La réponse du serveur ne correspond pas à la règle attendue.'}
            </p>
          </div>
        ) : (
          <p className="aide" style={{ marginBottom: 0 }}>
            Lancez le test pour vérifier que le backend renvoie bien une erreur 403 avec le code
            <code> CANDIDATE_003</code> lors d’un accès à un dossier non affecté.
          </p>
        )}
      </section>
    </CoquilleTableau>
  );
}
