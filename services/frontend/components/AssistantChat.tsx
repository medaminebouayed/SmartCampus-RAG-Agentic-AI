/**
 * Assistant conversationnel — interaction principale du site.
 *
 * Reprend le widget flottant « Caducée » de 2i2s (anneau animé, bulle, badge)
 * avec un SVG original en guise de mascotte : aucune image n'est téléchargée.
 *
 * Fonctions :
 *  - saisie texte et saisie vocale (Whisper STT côté backend) ;
 *  - réponses streaming token-par-token consommées via fetch ReadableStream ;
 *  - badge de langue détectée (fr / tn / arabizi) ;
 *  - citations sourcées (titre, URL, page) ;
 *  - cartes de formations suggérées et parcours « Se pré-inscrire ».
 *
 * Le visiteur anonyme utilise automatiquement l'en-tête X-Session-Token et
 * les cookies httpOnly (credentials: 'include') configurés dans lib/api.ts.
 */
'use client';

import Link from 'next/link';
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react';
import { api, ErreurService } from '@/lib/api';
import {
  LIBELLES_LANGUE,
  type CorpsPreinscription,
  type FormationSuggestion,
  type Langue,
  type SourceCitation,
} from '@/lib/types';

/** Message affiché dans le panneau (les messages serveur sont normalisés). */
interface MessageAffiche {
  cle: string;
  role: 'user' | 'assistant' | 'erreur';
  contenu: string;
  sources?: SourceCitation[];
  langue?: Langue;
  enCours?: boolean;
}

/** Catalogue de repli, strictement tiré de la réponse documentée (table 23). */
const FORMATIONS_REPLI: FormationSuggestion[] = [
  { id: 1, nom: 'Cycle Préparatoire', universite: 'IIT', duree: '2 ans' },
  { id: 2, nom: 'Licence Informatique', universite: 'IIT', duree: '3 ans' },
  { id: 3, nom: 'Ingénierie Informatique', universite: 'IIT', duree: '5 ans' },
];

/** Questions proposées quand la conversation est vide. */
const SUGGESTIONS = [
  'Quelles formations propose l’IIT ?',
  'Comment se préinscrire ?',
  'Quelle est la différence entre IIT et ISB ?',
];

/** Mascotte SVG originale : caducée géométrique sur fond clair. */
function Mascotte() {
  return (
    <svg viewBox="0 0 64 64" width="44" height="44" aria-hidden="true" focusable="false">
      <circle cx="32" cy="32" r="30" fill="#FBFBFA" />
      <path d="M32 11v42" stroke="#001E4B" strokeWidth="3" strokeLinecap="round" />
      <path d="M32 15c-9-5-14 3-6 8s-3 13-7 8M32 15c9-5 14 3 6 8s3 13 7 8" fill="none" stroke="#E4A20D" strokeWidth="2.4" strokeLinecap="round" />
      <path d="M22 13h20M22 51h20" stroke="#123A78" strokeWidth="2" strokeLinecap="round" />
      <circle cx="32" cy="11" r="3" fill="#E4A20D" />
    </svg>
  );
}

export function AssistantChat() {
  const [ouvert, setOuvert] = useState(false);
  const [messages, setMessages] = useState<MessageAffiche[]>([]);
  const [texte, setTexte] = useState('');
  const [langue, setLangue] = useState<Langue | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [formations, setFormations] = useState<FormationSuggestion[]>(FORMATIONS_REPLI);
  const [etape, setEtape] = useState<'chat' | 'preinscription' | 'succes'>('chat');
  const [preinscription, setPreinscription] = useState<CorpsPreinscription>({
    nom: '', prenom: '', email: '', niveau_etudes: 'bac', etablissement_vise: 'indifférent',
  });

  const conversationRef = useRef<number | null>(null);
  const enregistreurRef = useRef<MediaRecorder | null>(null);
  const messagesRef = useRef<HTMLDivElement | null>(null);
  const champRef = useRef<HTMLInputElement | null>(null);
  const [enregistre, setEnregistre] = useState(false);

  /** Chargement du catalogue réel ; repli documenté si l'API est indisponible. */
  const chargerFormations = useCallback(async () => {
    try {
      const resultat = await api.formations();
      const elements = Array.isArray(resultat.donnees) ? resultat.donnees : [];
      if (elements.length > 0) {
        setFormations(elements.slice(0, 4).map((formation) => ({
          id: formation.id,
          nom: formation.nom,
          universite: formation.universite,
          duree: formation.duree,
          description: formation.description,
        })));
      }
    } catch {
      // Le catalogue de repli reste affiché : l'assistant reste utilisable.
    }
  }, []);

  /** Crée la conversation anonyme lors de la première ouverture. */
  const initialiserConversation = useCallback(async () => {
    if (conversationRef.current !== null) return;
    try {
      const conversation = await api.creerConversation();
      conversationRef.current = conversation.conversation_id;
    } catch (cause) {
      setErreur(cause instanceof ErreurService ? cause.message : 'Conversation indisponible.');
    }
  }, []);

  // Ouvre le panneau quand un bouton « Se pré-inscrire » est activé.
  useEffect(() => {
    const ouvrir = () => {
      setOuvert(true);
      void initialiserConversation();
      void chargerFormations();
    };
    window.addEventListener('smartcampus:ouvrir-assistant', ouvrir);
    return () => window.removeEventListener('smartcampus:ouvrir-assistant', ouvrir);
  }, [initialiserConversation, chargerFormations]);

  // Focus et scroll automatiques à l'ouverture / à chaque nouvelle réponse.
  useEffect(() => {
    if (ouvert) champRef.current?.focus();
  }, [ouvert, etape]);
  useEffect(() => {
    if (messagesRef.current) messagesRef.current.scrollTop = messagesRef.current.scrollHeight;
  }, [messages]);

  // Échap ferme le panneau (accessibilité clavier).
  useEffect(() => {
    const gestionnaire = (evenement: KeyboardEvent) => {
      if (evenement.key === 'Escape') setOuvert(false);
    };
    window.addEventListener('keydown', gestionnaire);
    return () => window.removeEventListener('keydown', gestionnaire);
  }, []);

  /** Met à jour le dernier message de l'assistant sans écraser les autres. */
  const mettreAJourAssistant = useCallback((maj: (message: MessageAffiche) => MessageAffiche) => {
    setMessages((precedents) => {
      const copie = [...precedents];
      for (let index = copie.length - 1; index >= 0; index -= 1) {
        if (copie[index].role === 'assistant') {
          copie[index] = maj(copie[index]);
          break;
        }
      }
      return copie;
    });
  }, []);

  /** Envoie un message texte et consomme le flux SSE. */
  const envoyer = useCallback(async (contenu: string) => {
    const message = contenu.trim();
    if (!message || occupe) return;
    setErreur(null);
    setTexte('');
    setOccupe(true);

    try {
      await initialiserConversation();
      if (conversationRef.current === null) throw new Error('Conversation indisponible.');
      const identifiant = conversationRef.current;
      const cleUtilisateur = `u-${Date.now()}`;
      const cleAssistant = `a-${Date.now()}`;
      setMessages((precedents) => [
        ...precedents,
        { cle: cleUtilisateur, role: 'user', contenu: message },
        { cle: cleAssistant, role: 'assistant', contenu: '', enCours: true },
      ]);

      const reponse = await api.streamerMessage(identifiant, message, {
        evenement: (evenement) => {
          if (evenement.type === 'token' && evenement.content) {
            mettreAJourAssistant((actuel) => ({ ...actuel, contenu: actuel.contenu + evenement.content }));
          } else if (evenement.type === 'done' && evenement.content) {
            mettreAJourAssistant((actuel) => ({ ...actuel, contenu: evenement.content ?? actuel.contenu }));
          } else if (evenement.type === 'sources' && evenement.sources) {
            mettreAJourAssistant((actuel) => ({ ...actuel, sources: evenement.sources }));
          } else if (evenement.language_detected) {
            setLangue(evenement.language_detected);
            mettreAJourAssistant((actuel) => ({ ...actuel, langue: evenement.language_detected }));
          }
        },
      });

      mettreAJourAssistant((actuel) => ({
        ...actuel,
        contenu: reponse.response || actuel.contenu,
        sources: reponse.sources?.length ? reponse.sources : actuel.sources,
        langue: reponse.language_detected,
        enCours: false,
      }));
      setLangue(reponse.language_detected);
    } catch (cause) {
      const service = cause instanceof ErreurService ? cause : null;
      const detail = service?.code ? ` (${service.code})` : '';
      setErreur(`${service?.message ?? 'Le service d’orientation est momentanément indisponible.'}${detail}`);
      setMessages((precedents) => precedents.map((actuel) => (
        actuel.enCours ? { ...actuel, enCours: false, contenu: actuel.contenu || 'Réponse interrompue.' } : actuel
      )));
    } finally {
      setOccupe(false);
    }
  }, [occupe, initialiserConversation, mettreAJourAssistant]);

  /** Soumet le formulaire texte. */
  const surSoumettre = (evenement: FormEvent<HTMLFormElement>) => {
    evenement.preventDefault();
    void envoyer(texte);
  };

  /** Démarre ou arrête l'enregistrement audio (≤ 2 min, ≤ 10 Mo). */
  const basculerMicro = useCallback(async () => {
    if (enregistre) {
      enregistreurRef.current?.stop();
      return;
    }
    if (typeof MediaRecorder === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
      setErreur('La saisie vocale n’est pas disponible sur cet appareil.');
      return;
    }
    try {
      const flux = await navigator.mediaDevices.getUserMedia({ audio: true });
      const enregistreur = new MediaRecorder(flux);
      const fragments: BlobPart[] = [];
      enregistreur.ondataavailable = (evenement) => { if (evenement.data.size > 0) fragments.push(evenement.data); };
      enregistreur.onstop = async () => {
        flux.getTracks().forEach((piste) => piste.stop());
        setEnregistre(false);
        const fichier = new File(fragments, `vocal-${Date.now()}.webm`, { type: 'audio/webm' });
        if (fichier.size > 10 * 1024 * 1024) {
          setErreur('Le message vocal dépasse la limite de 10 Mo (2 minutes maximum).');
          return;
        }
        try {
          await initialiserConversation();
          if (conversationRef.current === null) return;
          setOccupe(true);
          setMessages((precedents) => [...precedents, {
            cle: `v-${Date.now()}`, role: 'user', contenu: '🎙️ Message vocal (transcription en cours…)',
          }]);
          const reponse = await api.envoyerAudio(conversationRef.current, fichier);
          setMessages((precedents) => [...precedents, {
            cle: `vr-${Date.now()}`, role: 'assistant', contenu: reponse.response,
            sources: reponse.sources, langue: reponse.language_detected,
          }]);
          setLangue(reponse.language_detected);
        } catch (cause) {
          setErreur(cause instanceof ErreurService ? cause.message : 'Transcription vocale impossible.');
        } finally {
          setOccupe(false);
        }
      };
      enregistreur.start();
      enregistreurRef.current = enregistreur;
      setEnregistre(true);
    } catch {
      setErreur('Accès au microphone refusé. Vous pouvez saisir votre question par écrit.');
    }
  }, [enregistre, initialiserConversation]);

  /** Soumet le parcours guidé de préinscription. */
  const surPreinscription = async (evenement: FormEvent<HTMLFormElement>) => {
    evenement.preventDefault();
    setErreur(null);
    setOccupe(true);
    try {
      await api.preinscrire(preinscription);
      setEtape('succes');
      setMessages((precedents) => [...precedents, {
        cle: `p-${Date.now()}`, role: 'assistant',
        contenu: `Pré-inscription enregistrée pour ${preinscription.prenom} ${preinscription.nom}. Un e-mail de confirmation vous sera envoyé.`,
      }]);
    } catch (cause) {
      setErreur(cause instanceof ErreurService ? cause.message : 'Pré-inscription momentanément indisponible.');
    } finally {
      setOccupe(false);
    }
  };

  return (
    <>
      {/* Bouton flottant et bulle d'accueil (style Caducée). */}
      <button
        type="button"
        className="assistant-flottant"
        onClick={() => {
          setOuvert((valeur) => !valeur);
          if (!ouvert) {
            void initialiserConversation();
            void chargerFormations();
          }
        }}
        aria-label={ouvert ? 'Fermer l’assistant' : 'Poser une question à l’assistant SmartCampus'}
        aria-haspopup="dialog"
        aria-controls="assistant-panel"
        aria-expanded={ouvert}
      >
        <span className="assistant-flottant__anneau" aria-hidden="true" />
        <span className="assistant-flottant__corps" aria-hidden="true"><Mascotte /></span>
        <span className="assistant-flottant__badge" aria-hidden="true">✦</span>
      </button>

      {!ouvert ? (
        <div className="assistant-flottant__bulle" aria-hidden="true">
          <span className="assistant-flottant__bulle-label">Assistant SmartCampus</span>
          Une question sur les formations ou l&apos;admission ? Je vous réponds avec ses sources.
        </div>
      ) : null}

      {/* Panneau de discussion */}
      <section
        className="assistant-panel"
        id="assistant-panel"
        role="dialog"
        aria-modal="false"
        aria-labelledby="assistant-titre"
        hidden={!ouvert}
      >
        <div className="assistant-panel__entete">
          <span className="assistant-panel__titre" id="assistant-titre">
            <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              <path d="M12 2 3 6v6c0 5 3.7 9.2 9 11 5.3-1.8 9-6 9-11V6l-9-4Z" fill="none" stroke="#E4A20D" strokeWidth="1.8" />
            </svg>
            Assistant d&apos;orientation
          </span>
          <button
            type="button"
            className="assistant-panel__fermer"
            onClick={() => setOuvert(false)}
            aria-label="Fermer la discussion"
          >
            ✕
          </button>
        </div>

        <div className="assistant-panel__meta">
          <span className={`badge-langue ${langue ? 'badge-langue--actif' : ''}`}>
            Langue : {langue ? LIBELLES_LANGUE[langue] : 'détection automatique'}
          </span>
          {messages.some((message) => message.sources?.length) ? (
            <span className="badge-langue">Réponses sourcées</span>
          ) : null}
        </div>

        {etape === 'chat' ? (
          <>
            <div className="assistant-panel__messages" ref={messagesRef} aria-live="polite" aria-label="Conversation">
              {messages.length === 0 ? (
                <div className="etat" style={{ padding: '1rem' }}>
                  <h3>Bonjour 👋</h3>
                  <p>Je vous oriente parmi les parcours IIT et ISB, avec les sources des documents officiels.</p>
                </div>
              ) : null}

              {messages.map((message) => (
                <div
                  key={message.cle}
                  className={`assistant-panel__msg assistant-panel__msg--${message.role === 'user' ? 'utilisateur' : message.role === 'erreur' ? 'erreur' : 'bot'} ${message.enCours ? 'assistant-panel__curseur' : ''}`}
                >
                  {message.contenu}
                  {message.langue ? (
                    <div style={{ marginTop: '.45rem' }}>
                      <span className="badge-langue">{LIBELLES_LANGUE[message.langue]}</span>
                    </div>
                  ) : null}
                  {message.sources && message.sources.length > 0 ? (
                    <div className="citations">
                      <span className="citations__titre">Sources consultées</span>
                      {message.sources.map((source, index) => (
                        <a
                          key={`${source.document_id}-${index}`}
                          className="citations__lien"
                          href={source.url}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          {source.title}{source.page ? ` · p. ${source.page}` : ''} ↗
                        </a>
                      ))}
                    </div>
                  ) : null}
                </div>
              ))}
            </div>

            {messages.length === 0 ? (
              <div className="suggestions" aria-label="Questions suggérées">
                {SUGGESTIONS.map((suggestion) => (
                  <button
                    key={suggestion}
                    type="button"
                    className="suggestions__bouton"
                    onClick={() => void envoyer(suggestion)}
                    disabled={occupe}
                  >
                    {suggestion}
                  </button>
                ))}
              </div>
            ) : null}

            <div className="cartes-programme" aria-label="Formations suggérées">
              {formations.map((formation) => (
                <div className="carte-programme" key={formation.id}>
                  <div>
                    <strong>{formation.nom}</strong>
                    <span>{formation.universite}{formation.duree ? ` · ${formation.duree}` : ''}</span>
                  </div>
                  <button
                    type="button"
                    className="btn btn--or btn--petit"
                    onClick={() => void envoyer(`Parlez-moi de ${formation.nom} (${formation.universite})`)}
                    disabled={occupe}
                  >
                    Découvrir
                  </button>
                </div>
              ))}
              <button type="button" className="btn btn--ligne btn--petit" onClick={() => setEtape('preinscription')}>
                Se pré-inscrire <span className="fleche" aria-hidden="true">→</span>
              </button>
            </div>

            {erreur ? <p className="alerte alerte--erreur" role="alert" style={{ margin: '.5rem .7rem 0' }}>{erreur}</p> : null}

            <form className="assistant-panel__form" onSubmit={surSoumettre}>
              <label className="sr-only" htmlFor="assistant-input">Votre question</label>
              <input
                id="assistant-input"
                ref={champRef}
                type="text"
                placeholder="Ex. : Comment se préinscrire ?"
                autoComplete="off"
                value={texte}
                onChange={(evenement) => setTexte(evenement.target.value)}
              />
              <button
                type="button"
                className={`bouton-micro ${enregistre ? 'enregistre' : ''}`}
                onClick={() => void basculerMicro()}
                aria-label={enregistre ? 'Arrêter l’enregistrement vocal' : 'Envoyer un message vocal'}
                title="Message vocal (2 min maximum)"
              >
                {enregistre ? '■' : '🎙'}
              </button>
              <button type="submit" disabled={occupe || !texte.trim()} aria-label="Envoyer la question">
                {occupe ? '…' : '➤'}
              </button>
            </form>
          </>
        ) : etape === 'preinscription' ? (
          <div className="assistant-panel__form" style={{ display: 'block', overflowY: 'auto' }}>
            <form onSubmit={surPreinscription} className="champs">
              <span className="etiquette">Pré-inscription</span>
              <div className="champ">
                <label htmlFor="prenom">Prénom <span className="requis">*</span></label>
                <input id="prenom" required value={preinscription.prenom} onChange={(e) => setPreinscription({ ...preinscription, prenom: e.target.value })} />
              </div>
              <div className="champ">
                <label htmlFor="nom">Nom <span className="requis">*</span></label>
                <input id="nom" required value={preinscription.nom} onChange={(e) => setPreinscription({ ...preinscription, nom: e.target.value })} />
              </div>
              <div className="champ">
                <label htmlFor="email">E-mail <span className="requis">*</span></label>
                <input id="email" type="email" required value={preinscription.email} onChange={(e) => setPreinscription({ ...preinscription, email: e.target.value })} />
              </div>
              <div className="champ">
                <label htmlFor="niveau">Niveau d&apos;études</label>
                <select id="niveau" value={preinscription.niveau_etudes} onChange={(e) => setPreinscription({ ...preinscription, niveau_etudes: e.target.value as CorpsPreinscription['niveau_etudes'] })}>
                  <option value="lycéen">Lycéen</option>
                  <option value="bac">Bac</option>
                  <option value="bac+1">Bac+1</option>
                  <option value="bac+2">Bac+2</option>
                  <option value="bac+3">Bac+3</option>
                  <option value="équivalence">Équivalence</option>
                </select>
              </div>
              <div className="champ">
                <label htmlFor="etablissement">Établissement visé</label>
                <select id="etablissement" value={preinscription.etablissement_vise} onChange={(e) => setPreinscription({ ...preinscription, etablissement_vise: e.target.value as CorpsPreinscription['etablissement_vise'] })}>
                  <option value="IIT">IIT</option>
                  <option value="ISB">ISB</option>
                  <option value="indifférent">Indifférent</option>
                </select>
              </div>
              {erreur ? <p className="alerte alerte--erreur" role="alert">{erreur}</p> : null}
              <div style={{ display: 'flex', gap: '.5rem', flexWrap: 'wrap' }}>
                <button type="submit" className="btn btn--or btn--petit" disabled={occupe}>Envoyer ma pré-inscription</button>
                <button type="button" className="btn btn--ligne btn--petit" onClick={() => setEtape('chat')}>Retour</button>
              </div>
            </form>
          </div>
        ) : (
          <div className="assistant-panel__form" style={{ display: 'block' }}>
            <p className="alerte alerte--ok">Votre pré-inscription a bien été enregistrée. Consultez vos e-mails pour la suite du parcours.</p>
            <div style={{ display: 'flex', gap: '.5rem', flexWrap: 'wrap' }}>
              <Link href="/connexion" className="btn btn--encre btn--petit">Se connecter</Link>
              <button type="button" className="btn btn--ligne btn--petit" onClick={() => setEtape('chat')}>Poser une autre question</button>
            </div>
          </div>
        )}
      </section>
    </>
  );
}
