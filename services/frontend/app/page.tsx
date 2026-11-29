/**
 * Page d'accueil (serveur) — visiteur V.
 *
 * Reproduit la grammaire visuelle 2i2s : bandeau, en-tête, héros sombre avec
 * tracé ECG, panneau « moniteur », bande de chiffres, cartes de formation,
 * sections brume / encre, appels à l'action, pied détaillé. L'assistant
 * conversationnel flottant est l'interaction principale ; les boutons
 * « Se pré-inscrire » l'ouvrent directement via un événement client.
 *
 * Les contenus affichés sont strictement sourcés du document technique
 * (table 23 : 3 parcours IIT avec durées) : aucune donnée inventée.
 */
import Link from 'next/link';
import { BoutonAssistant } from '@/components/BoutonAssistant';
import { LigneVie, SchemaRAG, VisuelFormation } from '@/components/Decors';

/** Parcours IIT cités dans l'exemple de réponse agent du DOCX (table 23). */
const PARCOURS = [
  { code: 'IIT · 01', titre: 'Cycle Préparatoire', duree: '2 ans' },
  { code: 'IIT · 02', titre: 'Licence Informatique', duree: '3 ans' },
  { code: 'IIT · 03', titre: 'Ingénierie Informatique', duree: '5 ans' },
];

/** cartes de formation sans visuel photo : motif SVG original. */
const FORMATIONS = [
  {
    titre: 'Institut International de Technologie',
    etablissement: 'IIT',
    description: 'Cycle préparatoire, licence et ingénierie informatique. Un parcours progressif du socle scientifique à la spécialisation.',
  },
  {
    titre: 'International School of Business',
    etablissement: 'ISB',
    description: 'Une offre en sciences de gestion et de commerce, construite autour de compétences professionnelles et d’une ouverture internationale.',
  },
];

export default function PageAccueil() {
  return (
    <>
      {/* ---------------- Héros ---------------- */}
      <section className="heros" id="assistant">
        <div className="enveloppe heros__grille">
          <div>
            <span className="etiquette">Rentrée 2026 — IIT &amp; ISB</span>
            <h1>Trouvez votre parcours, <em>avec des réponses sourcées</em>.</h1>
            <p className="heros__texte">
              Posez votre question en français, en tunisien ou en arabizi. L&apos;assistant
              consulte les documents officiels, compare les formations et vous accompagne
              jusqu&apos;à la pré-inscription.
            </p>
            <div className="heros__actions">
              <BoutonAssistant libelle="Ouvrir l'assistant pour se pré-inscrire">
                Se pré-inscrire <span className="fleche" aria-hidden="true">→</span>
              </BoutonAssistant>
              <Link href="#formations" className="btn btn--clair">Découvrir les formations</Link>
            </div>
          </div>

          {/* Panneau « moniteur » : état du parcours, sans média externe. */}
          <aside className="moniteur" aria-label="Parcours proposés">
            <div className="moniteur__entete">
              <span><span className="temoin" aria-hidden="true" />Parcours ouverts</span>
              <span>Rentrée 2026</span>
            </div>
            {PARCOURS.map((parcours) => (
              <BoutonAssistant
                key={parcours.code}
                className="canal"
                libelle={`Poser une question sur ${parcours.titre}`}
              >
                <span className="canal__code">{parcours.code}</span>
                <span className="canal__titre" style={{ display: 'block' }}>{parcours.titre}</span>
                <span className="canal__note" style={{ display: 'block' }}>{parcours.duree}</span>
              </BoutonAssistant>
            ))}
            <p style={{ color: '#8FA3C4', fontSize: '.78rem', margin: '1rem 0 0', fontFamily: 'var(--data)' }}>
              Sources : brochures et fiches de formation indexées.
            </p>
          </aside>
        </div>
        <LigneVie />
      </section>

      {/* ---------------- Chiffres ---------------- */}
      <section className="chiffres" aria-label="Chiffres clés de la plateforme">
        <div className="enveloppe">
          <div className="chiffres__grille">
            <div className="chiffre"><span className="chiffre__valeur">3</span><span className="chiffre__label">Parcours IIT détaillés</span></div>
            <div className="chiffre"><span className="chiffre__valeur">2</span><span className="chiffre__label">Établissements couverts : IIT &amp; ISB</span></div>
            <div className="chiffre"><span className="chiffre__valeur">3</span><span className="chiffre__label">Langues comprises : fr, tn, arabizi</span></div>
            <div className="chiffre"><span className="chiffre__valeur">4</span><span className="chiffre__label">Acteurs : visiteur, candidat, enseignant, responsable</span></div>
          </div>
        </div>
      </section>

      {/* ---------------- Formations ---------------- */}
      <section className="section" id="formations">
        <div className="enveloppe">
          <span className="etiquette">Nos formations</span>
          <h2>Deux établissements, un même parcours d&apos;orientation</h2>
          <p className="intro" style={{ marginBottom: '2.6rem' }}>
            Les fiches de formation, les programmes et les tarifs sont extraits des
            documents indexés par le pipeline d&apos;ingestion. L&apos;assistant cite
            systématiquement la source de chaque affirmation.
          </p>

          <div className="grille-2">
            {FORMATIONS.map((formation, index) => (
              <article className="carte-formation" key={formation.etablissement}>
                <div className="carte-formation__visuel">
                  <VisuelFormation variante={index} />
                </div>
                <div className="carte-formation__corps">
                  <span className="carte-formation__diplome">Établissement · {formation.etablissement}</span>
                  <h3>{formation.titre}</h3>
                  <p>{formation.description}</p>
                  <BoutonAssistant className="btn btn--ligne" libelle={`Interroger l'assistant sur ${formation.etablissement}`}>
                    Interroger l&apos;assistant <span className="fleche" aria-hidden="true">→</span>
                  </BoutonAssistant>
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* ---------------- Pourquoi ---------------- */}
      <section className="section section--brume" id="approche">
        <div className="enveloppe">
          <span className="etiquette">Pourquoi SmartCampus</span>
          <h2 style={{ marginBottom: '2.4rem' }}>Une orientation vérifiable, du premier échange à l&apos;inscription</h2>
          <div className="grille-3">
            <div className="carte">
              <span className="carte__num">01</span>
              <h3>Réponses sourcées</h3>
              <p>Chaque réponse est appuyée sur un document indexé, avec son titre, son URL et sa page.</p>
            </div>
            <div className="carte">
              <span className="carte__num">02</span>
              <h3>Trois langues, un même service</h3>
              <p>Français, tunisien et arabizi : la langue est détectée automatiquement et affichée dans le chat.</p>
            </div>
            <div className="carte">
              <span className="carte__num">03</span>
              <h3>Un parcours complet</h3>
              <p>Pré-inscription, QCM adaptatif, recommandations, entretien et décision finale dans un seul espace.</p>
            </div>
          </div>
        </div>
      </section>

      {/* ---------------- Section technique (fond encre) ---------------- */}
      <section className="section section--encre" id="parcours">
        <div className="enveloppe">
          <div className="avec-cote">
            <div>
              <span className="etiquette">Assemblage de RAG</span>
              <h2>Une réponse construite, pas une réponse inventée</h2>
              <p className="intro" style={{ marginBottom: '2.2rem' }}>
                La question traverse plusieurs architectures de recherche (vectorielle,
                BM25, graphe, SQL), puis les affirmations sont vérifiées avant d&apos;être
                présentées avec leurs sources.
              </p>
              <div className="grille-2" style={{ gap: '2.4rem' }}>
                <div>
                  <h3 style={{ fontSize: '1.05rem', marginBottom: '.9rem' }}>Compréhension de la demande</h3>
                  <ul className="liste-puces" style={{ color: '#B9C7DF', fontSize: '.94rem' }}>
                    <li>Détection de la langue (fr / tn / arabizi)</li>
                    <li>Intentions : programme, orientation, préinscription, QCM, RDV</li>
                    <li>Mémoire des intérêts et du niveau de l&apos;étudiant</li>
                  </ul>
                </div>
                <div>
                  <h3 style={{ fontSize: '1.05rem', marginBottom: '.9rem' }}>Traçabilité et supervision</h3>
                  <ul className="liste-puces" style={{ color: '#B9C7DF', fontSize: '.94rem' }}>
                    <li>Chaque écriture passe par le core-backend</li>
                    <li>Documents : statut d&apos;indexation et nombre de chunks</li>
                    <li>Journaux corrélés par X-Request-Id</li>
                  </ul>
                </div>
              </div>
            </div>
            <aside className="cote" style={{ background: 'rgba(255,255,255,.06)', borderColor: 'rgba(255,255,255,.14)' }}>
              <h4 style={{ color: '#E4A20D' }}>Pipeline de recherche</h4>
              <SchemaRAG />
            </aside>
          </div>
        </div>
      </section>

      {/* ---------------- Groupe NAU ---------------- */}
      <section className="section section--brume" id="groupe">
        <div className="enveloppe">
          <span className="etiquette">Groupe NAU</span>
          <h2 style={{ marginBottom: '.9rem' }}>Un écosystème universitaire à Sfax</h2>
          <p className="intro" style={{ marginBottom: '2.4rem' }}>
            SmartCampus couvre le périmètre IIT et ISB, avec une gouvernance unifiée
            incarnée par le rôle Responsable.
          </p>
          <div className="grille-3">
            <a className="carte-groupe" href="https://www.iit.tn" target="_blank" rel="noopener noreferrer">
              <span className="sigle">IIT</span>
              <span className="nom">Institut International de Technologie</span>
              <span className="url">www.iit.tn ↗</span>
            </a>
            <a className="carte-groupe" href="https://www.isb.tn" target="_blank" rel="noopener noreferrer">
              <span className="sigle">ISB</span>
              <span className="nom">International School of Business</span>
              <span className="url">www.isb.tn ↗</span>
            </a>
            <a className="carte-groupe" href="https://nau.tn" target="_blank" rel="noopener noreferrer">
              <span className="sigle">NAU</span>
              <span className="nom">North American Private University</span>
              <span className="url">nau.tn ↗</span>
            </a>
          </div>
        </div>
      </section>

      {/* ---------------- Appel à l'action ---------------- */}
      <section className="appel">
        <div className="enveloppe">
          <div>
            <span className="etiquette">Rentrée 2026</span>
            <h2>Prêt à construire votre parcours ?</h2>
            <p>
              Une question, un doute, un projet ? L&apos;assistant vous répond immédiatement
              et vous guide jusqu&apos;à la pré-inscription en ligne.
            </p>
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '.85rem' }}>
            <BoutonAssistant>Se pré-inscrire <span className="fleche" aria-hidden="true">→</span></BoutonAssistant>
            <Link href="/connexion" className="btn btn--clair">Déjà candidat ? Se connecter</Link>
          </div>
        </div>
      </section>
    </>
  );
}
