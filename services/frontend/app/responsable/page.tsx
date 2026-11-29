/**
 * Tableau de bord responsable (rôle R) — périmètre global IIT ET ISB.
 *
 * Ce rôle remplace l'ancien administrateur unifié : aucun libellé
 * « Administrateur » n'apparaît dans l'interface ni dans les commentaires UI.
 *
 * Fonctions : statistiques et entonnoir, comparaison IIT/ISB, gestion du corpus
 * RAG (upload / statut / réindexation / suppression), formations et tarifs
 * synchronisés depuis les documents, état des agents et journaux paginés.
 */
'use client';

import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent } from 'react';
import { CoquilleTableau } from '@/components/CoquilleTableau';
import { EnteteSection, EtatChargement, EtatErreur, EtatVide, Pagination, Pastille } from '@/components/Etats';
import { api } from '@/lib/api';
import type {
  DocumentRAG,
  EtapeFunnel,
  EtatAgent,
  Formation,
  Journal,
  StatistiquesOverview,
  StatistiqueProgramme,
} from '@/lib/types';

const LIENS = [
  { href: '#vue-globale', libelle: 'Vue globale IIT · ISB' },
  { href: '#documents', libelle: 'Corpus RAG' },
  { href: '#formations', libelle: 'Formations & tarifs' },
  { href: '#agents', libelle: 'État des agents' },
  { href: '#journaux', libelle: 'Journaux' },
];

/** Taille maximale d'un document, conforme à la table 15 (50 Mo). */
const TAILLE_MAX_DOCUMENT = 50 * 1024 * 1024;

export default function PageResponsable() {
  const [statistiques, setStatistiques] = useState<StatistiquesOverview | null>(null);
  const [funnel, setFunnel] = useState<EtapeFunnel[]>([]);
  const [programmes, setProgrammes] = useState<StatistiqueProgramme[]>([]);
  const [documents, setDocuments] = useState<DocumentRAG[]>([]);
  const [formations, setFormations] = useState<Formation[]>([]);
  const [agents, setAgents] = useState<EtatAgent[]>([]);
  const [journaux, setJournaux] = useState<Journal[]>([]);

  const [chargement, setChargement] = useState(true);
  const [erreurs, setErreurs] = useState<Record<string, unknown>>({});
  const [message, setMessage] = useState<string | null>(null);

  const [fichier, setFichier] = useState<File | null>(null);
  const [etablissement, setEtablissement] = useState<'IIT' | 'ISB'>('IIT');
  const [pageJournaux, setPageJournaux] = useState(1);
  const [totalJournaux, setTotalJournaux] = useState(0);

  /** Recharge toutes les sections indépendamment (une panne n'en cache pas une autre). */
  const charger = useCallback(async () => {
    setChargement(true);
    setErreurs({});
    const taches: Array<[string, Promise<unknown>]> = [
      ['stats', api.statistiquesOverview()],
      ['funnel', api.funnel()],
      ['programmes', api.statistiquesProgrammes()],
      ['documents', api.documents({ limit: 100 })],
      ['formations', api.formations()],
      ['agents', api.etatAgents()],
      ['journaux', api.journaux({ page: pageJournaux, limit: 20 })],
    ];
    const resultats = await Promise.allSettled(taches.map(([, t]) => t));
    resultats.forEach((resultat, index) => {
      if (resultat.status === 'rejected') {
        const cle = taches[index][0];
        setErreurs((precedent) => ({ ...precedent, [cle]: resultat.reason }));
      }
    });
    if (resultats[0].status === 'fulfilled') setStatistiques(resultats[0].value as StatistiquesOverview);
    if (resultats[1].status === 'fulfilled') setFunnel((resultats[1].value as { donnees: EtapeFunnel[] }).donnees ?? []);
    if (resultats[2].status === 'fulfilled') setProgrammes((resultats[2].value as { donnees: StatistiqueProgramme[] }).donnees ?? []);
    if (resultats[3].status === 'fulfilled') setDocuments((resultats[3].value as { donnees: DocumentRAG[] }).donnees ?? []);
    if (resultats[4].status === 'fulfilled') setFormations((resultats[4].value as { donnees: Formation[] }).donnees ?? []);
    if (resultats[5].status === 'fulfilled') setAgents((resultats[5].value as { donnees: EtatAgent[] }).donnees ?? []);
    if (resultats[6].status === 'fulfilled') {
      const valeur = resultats[6].value as { donnees: Journal[]; pagination: { total: number | null } };
      setJournaux(valeur.donnees ?? []);
      setTotalJournaux(valeur.pagination.total ?? 0);
    }
    setChargement(false);
  }, [pageJournaux]);

  useEffect(() => { void charger(); }, [charger]);

  /** Téléverse un document dans le corpus RAG (contrôle de taille côté client). */
  const televerser = async (evenement: FormEvent<HTMLFormElement>) => {
    evenement.preventDefault();
    if (!fichier) return;
    if (fichier.size > TAILLE_MAX_DOCUMENT) {
      setErreurs((precedent) => ({ ...precedent, upload: new Error('Le document dépasse la limite de 50 Mo.') }));
      return;
    }
    setMessage(null);
    try {
      const documentCree = await api.televerserDocument(fichier, etablissement);
      setMessage(`Document « ${documentCree.filename} » téléversé (statut : ${documentCree.status}).`);
      setFichier(null);
      await charger();
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, upload: cause }));
    }
  };

  /** Relance l'indexation asynchrone d'un document. */
  const reindexer = async (id: number) => {
    try {
      await api.reindexerDocument(id);
      setMessage(`Réindexation du document #${id} lancée.`);
      await charger();
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, documents: cause }));
    }
  };

  /** Supprime un document et ses vecteurs associés. */
  const supprimer = async (id: number) => {
    try {
      await api.supprimerDocument(id);
      setMessage(`Document #${id} supprimé du corpus et de l’index.`);
      await charger();
    } catch (cause) {
      setErreurs((precedent) => ({ ...precedent, documents: cause }));
    }
  };

  /** Sélection du fichier (input file contrôlé par son nom). */
  const surFichier = (evenement: ChangeEvent<HTMLInputElement>) => {
    setFichier(evenement.target.files?.[0] ?? null);
  };

  return (
    <CoquilleTableau
      role="R"
      titre="Pilotage IIT & ISB"
      sousTitre="Supervision globale des deux établissements, du corpus documentaire et des agents IA."
      liens={LIENS}
    >
      {message ? <div className="alerte alerte--ok" role="status">{message}</div> : null}
      {chargement ? <EtatChargement lignes={6} libelle="Chargement du pilotage" /> : null}

      {/* ---------------- Vue globale et entonnoir ---------------- */}
      <section id="vue-globale" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection titre="Vue globale" description="Indicateurs consolidés IIT et ISB." />
        {erreurs.stats ? <EtatErreur erreur={erreurs.stats} surReessayer={() => void charger()} /> : null}
        <div className="grille-tableau grille-tableau--3">
          {[
            ['Conversations', statistiques?.conversations],
            ['Préinscriptions', statistiques?.preinscriptions],
            ['Entretiens', statistiques?.entretiens],
            ['Inscriptions', statistiques?.inscriptions],
            ['Candidats', statistiques?.candidats],
          ].map(([libelle, valeur]) => (
            <div className="carte-admin" key={String(libelle)}>
              <span className="etiquette-valeur">{libelle}</span>
              <p className="chiffre-admin">{valeur ?? '—'}</p>
            </div>
          ))}
        </div>

        <h3 style={{ fontSize: '1.1rem', margin: '1.6rem 0 .8rem' }}>Entonnoir de conversion</h3>
        {erreurs.funnel ? <EtatErreur erreur={erreurs.funnel} /> : null}
        {funnel.length === 0 && !erreurs.funnel ? <EtatVide titre="Aucune donnée d’entonnoir" description="Les étapes apparaîtront dès les premières conversions." /> : null}
        <ul className="competences">
          {funnel.map((etape) => (
            <li key={etape.etape} data-n={String(etape.valeur)}>
              <div style={{ flex: 1 }}>
                <strong>{etape.etape}</strong>
                {etape.taux !== undefined ? <div className="ligne-progression"><span style={{ width: `${Math.min(Math.max(etape.taux, 0), 1) * 100}%` }} /></div> : null}
              </div>
            </li>
          ))}
        </ul>

        <h3 style={{ fontSize: '1.1rem', margin: '1.6rem 0 .8rem' }}>Formations les plus demandées (IIT / ISB)</h3>
        {erreurs.programmes ? <EtatErreur erreur={erreurs.programmes} /> : null}
        <div className="tableau-defilant">
          <table className="table-admin">
            <thead><tr><th>Formation</th><th>Établissement</th><th>Demandes</th></tr></thead>
            <tbody>
              {programmes.map((programme, index) => (
                <tr key={`${programme.formation}-${index}`}>
                  <td>{programme.formation}</td>
                  <td><Pastille ton={programme.universite === 'IIT' ? 'nouveau' : 'ok'}>{programme.universite}</Pastille></td>
                  <td>{programme.demandes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* ---------------- Corpus RAG ---------------- */}
      <section id="documents" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection titre="Corpus documentaire RAG" description="Téléversement, indexation et suppression des sources utilisées par l'assistant." />
        <form className="champs champs--2" onSubmit={televerser} style={{ marginBottom: '1.2rem' }}>
          <div className="champ">
            <label htmlFor="fichier-document">Document (PDF, HTML — 50 Mo max)</label>
            <input id="fichier-document" type="file" accept=".pdf,.html,.htm,text/html,application/pdf" onChange={surFichier} />
          </div>
          <div className="champ">
            <label htmlFor="etablissement-document">Établissement</label>
            <select id="etablissement-document" value={etablissement} onChange={(e) => setEtablissement(e.target.value as 'IIT' | 'ISB')}>
              <option value="IIT">IIT</option><option value="ISB">ISB</option>
            </select>
          </div>
          {erreurs.upload ? <p className="erreur" role="alert">Le téléversement a échoué (voir le code d’erreur renvoyé).</p> : null}
          <button type="submit" className="btn btn--or btn--petit" disabled={!fichier}>Téléverser dans le corpus</button>
        </form>

        {erreurs.documents ? <EtatErreur erreur={erreurs.documents} surReessayer={() => void charger()} /> : null}
        {documents.length === 0 && !erreurs.documents ? <EtatVide titre="Corpus vide" description="Téléversez une brochure ou une fiche de formation pour alimenter l'assistant." /> : null}
        <div className="tableau-defilant">
          <table className="table-admin">
            <thead><tr><th>Fichier</th><th>Type</th><th>Établissement</th><th>Statut</th><th>Chunks</th><th>Taille</th><th>Actions</th></tr></thead>
            <tbody>
              {documents.map((document) => (
                <tr key={document.id}>
                  <td>{document.filename}</td>
                  <td>{document.type}</td>
                  <td>{document.etablissement}</td>
                  <td>
                    <Pastille ton={document.status === 'INDEXED' ? 'ok' : document.status === 'FAILED' ? 'erreur' : 'nouveau'}>
                      {document.status}
                    </Pastille>
                  </td>
                  <td>{document.chunks_count}</td>
                  <td>{(document.size_bytes / 1024).toFixed(0)} Ko</td>
                  <td>
                    <div className="actions">
                      <button type="button" className="btn btn--ligne btn--petit" onClick={() => void reindexer(document.id)}>Réindexer</button>
                      <button type="button" className="suppr" onClick={() => void supprimer(document.id)}>Supprimer</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* ---------------- Formations et tarifs synchronisés ---------------- */}
      <section id="formations" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection
          titre="Formations & tarifs synchronisés"
          description="Valeurs extraites des documents indexés (evidence) : aucune donnée inventée."
          action={<button type="button" className="btn btn--ligne btn--petit" onClick={() => void charger()}>↻ Synchroniser</button>}
        />
        {erreurs.formations ? <EtatErreur erreur={erreurs.formations} surReessayer={() => void charger()} /> : null}
        {formations.length === 0 && !erreurs.formations ? <EtatVide titre="Aucune formation synchronisée" description="Les formations et tarifs apparaissent après l'indexation des documents sources." /> : null}
        <div className="tableau-defilant">
          <table className="table-admin">
            <thead><tr><th>Formation</th><th>Établissement</th><th>Durée</th><th>Tarifs</th><th>Programmes</th></tr></thead>
            <tbody>
              {formations.map((formation) => (
                <tr key={formation.id}>
                  <td><strong>{formation.nom}</strong><br /><span className="aide">{formation.description ?? ''}</span></td>
                  <td><Pastille ton={formation.universite === 'IIT' ? 'nouveau' : 'ok'}>{formation.universite}</Pastille></td>
                  <td>{formation.duree ?? '—'}</td>
                  <td>
                    {formation.tarifs?.length ? formation.tarifs.map((tarif, index) => (
                      <div key={index} className="aide">{tarif.type_tarif} : {tarif.montant} {tarif.devise} / {tarif.periode}</div>
                    )) : '—'}
                  </td>
                  <td>{formation.programmes?.length ?? 0} semestre(s)</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* ---------------- État des agents ---------------- */}
      <section id="agents" className="carte-admin" style={{ marginBottom: '1.4rem' }}>
        <EnteteSection titre="État des agents IA" description="Disponibilité, latence et file d'attente (LLM, RAG, Whisper)." />
        {erreurs.agents ? <EtatErreur erreur={erreurs.agents} /> : null}
        {agents.length === 0 && !erreurs.agents ? <EtatVide titre="Aucun agent déclaré" description="Les sondes de disponibilité sont remontées par les services." /> : null}
        <div className="grille-tableau grille-tableau--3">
          {agents.map((agent) => (
            <div className="carte" key={agent.nom}>
              <span className="carte__num">{agent.nom}</span>
              <Pastille ton={agent.disponible ? 'ok' : 'erreur'}>{agent.disponible ? 'Disponible' : 'Indisponible'}</Pastille>
              <p className="aide">Latence : {agent.latence_ms ?? '—'} ms · File : {agent.file_attente ?? '—'}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ---------------- Journaux paginés ---------------- */}
      <section id="journaux" className="carte-admin">
        <EnteteSection titre="Journaux techniques et d'audit" description="Corrélés par X-Request-Id, avec filtres serveur niveau/date/service." />
        {erreurs.journaux ? <EtatErreur erreur={erreurs.journaux} surReessayer={() => void charger()} /> : null}
        {journaux.length === 0 && !erreurs.journaux ? <EtatVide titre="Aucune entrée de journal" description="Les événements de la période sélectionnée apparaîtront ici." /> : null}
        <div className="tableau-defilant">
          <table className="table-admin">
            <thead><tr><th>Date</th><th>Niveau</th><th>Service</th><th>Message</th><th>Requête</th></tr></thead>
            <tbody>
              {journaux.map((journal) => (
                <tr key={journal.id}>
                  <td>{new Date(journal.date).toLocaleString('fr-TN')}</td>
                  <td><Pastille ton={journal.niveau === 'ERROR' ? 'erreur' : journal.niveau === 'WARN' ? 'nouveau' : 'neutre'}>{journal.niveau}</Pastille></td>
                  <td>{journal.service}</td>
                  <td>{journal.message}</td>
                  <td className="code-erreur">{journal.request_id ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pagination
          page={pageJournaux}
          totalPages={Math.max(Math.ceil(totalJournaux / 20), 1)}
          surChanger={setPageJournaux}
        />
      </section>
    </CoquilleTableau>
  );
}
