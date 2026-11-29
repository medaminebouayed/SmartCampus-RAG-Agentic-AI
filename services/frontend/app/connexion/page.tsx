/**
 * Page de connexion — candidat C, enseignant E, responsable R.
 *
 * Les jetons d'accès sont posés en cookies httpOnly par core-backend ; le
 * frontend ne les lit jamais. Le parcours OTP (demande + vérification) est
 * proposé en deuxième étape, comme le prévoit API_DOCUMENTATION.md §3.1.
 *
 * Le titre « Responsable » remplace partout l'ancien rôle Administrateur.
 */
'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState, type FormEvent } from 'react';
import { ErreurService, normaliserRole } from '@/lib/api';
import { utiliserAuth } from '@/components/AuthProvider';
import type { Role } from '@/lib/types';

/** Les trois acteurs authentifiés (le visiteur reste anonyme sur `/`). */
const ACTEURS: Array<{ code: Exclude<Role, 'V'>; titre: string; description: string }> = [
  { code: 'C', titre: 'Candidat', description: 'Mon dossier, mes recommandations, mon QCM et mon entretien.' },
  { code: 'E', titre: 'Enseignant', description: 'Les candidats qui me sont affectés, les synthèses et les décisions.' },
  { code: 'R', titre: 'Responsable', description: 'Pilotage global IIT & ISB, corpus RAG et supervision.' },
];

/** Destination par rôle après authentification. */
function destination(role: Role | null): string {
  if (role === 'C') return '/candidat';
  if (role === 'E') return '/enseignant';
  if (role === 'R') return '/responsable';
  return '/';
}

export default function PageConnexion() {
  const routeur = useRouter();
  const { connecter, demanderOTP, verifierOTP, role, statut } = utiliserAuth();

  const [acteur, setActeur] = useState<Exclude<Role, 'V'>>('C');
  const [email, setEmail] = useState('');
  const [motDePasse, setMotDePasse] = useState('');
  const [codeOTP, setCodeOTP] = useState('');
  const [etape, setEtape] = useState<'identifiants' | 'otp'>('identifiants');
  const [occupe, setOccupee] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [succes, setSucces] = useState<string | null>(null);

  // Si l'utilisateur est déjà connecté, on l'aiguille vers son espace.
  useEffect(() => {
    if (statut === 'authentifie' && role) routeur.replace(destination(role));
  }, [statut, role, routeur]);

  /** Convertit une erreur applicative en texte lisible. */
  const lireErreur = (cause: unknown): string => {
    if (cause instanceof ErreurService) {
      return `${cause.message}${cause.code ? ` (${cause.code})` : ''}`;
    }
    return 'Une erreur inattendue est survenue.';
  };

  /** Étape 1 : email + mot de passe via POST /auth/login. */
  const surConnexion = async (evenement: FormEvent<HTMLFormElement>) => {
    evenement.preventDefault();
    setErreur(null);
    setOccupee(true);
    try {
      const resultat = await connecter({ email, motDePasse });
      if (resultat.otp_requis) {
        setEtape('otp');
        await demanderOTP({ email });
        setSucces('Un code à six chiffres vous a été envoyé par e-mail.');
      } else {
        // On se base sur la réponse API : l'état React du contexte n'est pas
        // encore rafraîchi au moment où cette fonction se termine.
        const roleReponse = normaliserRole(resultat.role ?? resultat.utilisateur?.role);
        routeur.push(destination(roleReponse ?? acteur));
      }
    } catch (cause) {
      setErreur(lireErreur(cause));
    } finally {
      setOccupee(false);
    }
  };

  /** Demande un nouveau code OTP (lien « Renvoyer le code »). */
  const renvoyerCode = async () => {
    setErreur(null);
    try {
      await demanderOTP({ email });
      setSucces('Un nouveau code a été envoyé à votre adresse e-mail.');
    } catch (cause) {
      setErreur(lireErreur(cause));
    }
  };

  /** Étape 2 : validation du code OTP puis redirection par rôle. */
  const surOTP = async (evenement: FormEvent<HTMLFormElement>) => {
    evenement.preventDefault();
    setErreur(null);
    setOccupee(true);
    try {
      const resultat = await verifierOTP({ email, otp_code: codeOTP });
      if (resultat.valide === false) {
        setErreur('Code invalide ou expiré. Veuillez réessayer.');
      } else {
        const roleReponse = normaliserRole(resultat.utilisateur?.role);
        routeur.push(destination(roleReponse ?? acteur));
      }
    } catch (cause) {
      setErreur(lireErreur(cause));
    } finally {
      setOccupee(false);
    }
  };

  return (
    <div className="section" style={{ background: 'var(--brume)' }}>
      <div className="connexion">
        <div className="formulaire">
          <span className="etiquette">Espace sécurisé</span>
          <h1 style={{ fontSize: '2.1rem', marginBottom: '.8rem' }}>Connexion</h1>
          <p className="aide" style={{ marginBottom: '1.6rem' }}>
            Choisissez votre profil. Les sessions sont protégées par des cookies httpOnly
            et un contrôle d&apos;accès strict par rôle.
          </p>

          {/* Sélection du rôle : trois cartes, aucun libellé « Administrateur ». */}
          <fieldset style={{ border: 0, padding: 0, margin: '0 0 1.4rem' }}>
            <legend className="sr-only">Choisissez votre profil</legend>
            <div style={{ display: 'grid', gap: '.6rem' }}>
              {ACTEURS.map((profil) => (
                <button
                  key={profil.code}
                  type="button"
                  onClick={() => setActeur(profil.code)}
                  aria-pressed={acteur === profil.code}
                  style={{
                    textAlign: 'left', padding: '.75rem .9rem', borderRadius: 'var(--rayon)',
                    border: `1px solid ${acteur === profil.code ? 'var(--or)' : 'var(--trait)'}`,
                    background: acteur === profil.code ? '#FFF6E2' : '#fff',
                  }}
                >
                  <strong style={{ fontFamily: 'var(--display)', color: 'var(--encre)' }}>{profil.titre}</strong>
                  <span style={{ display: 'block', fontSize: '.82rem', color: 'var(--doux)' }}>{profil.description}</span>
                </button>
              ))}
            </div>
          </fieldset>

          {erreur ? <div className="alerte alerte--erreur" role="alert">{erreur}</div> : null}
          {succes ? <div className="alerte alerte--ok" role="status">{succes}</div> : null}

          {etape === 'identifiants' ? (
            <form className="champs" onSubmit={surConnexion}>
              <div className="champ">
                <label htmlFor="email">Adresse e-mail <span className="requis">*</span></label>
                <input id="email" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
              <div className="champ">
                <label htmlFor="mot-de-passe">Mot de passe <span className="requis">*</span></label>
                <input id="mot-de-passe" type="password" required autoComplete="current-password" value={motDePasse} onChange={(e) => setMotDePasse(e.target.value)} />
              </div>
              <p className="aide">Profil sélectionné : <strong>{ACTEURS.find((a) => a.code === acteur)?.titre}</strong></p>
              <button type="submit" className="btn btn--or" disabled={occupe}>
                {occupe ? 'Connexion…' : 'Se connecter'} <span className="fleche" aria-hidden="true">→</span>
              </button>
            </form>
          ) : (
            <form className="champs" onSubmit={surOTP}>
              <span className="badge-langue badge-langue--actif">Vérification en deux étapes</span>
              <div className="champ">
                <label htmlFor="otp">Code reçu par e-mail <span className="requis">*</span></label>
                <input
                  id="otp"
                  inputMode="numeric"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  required
                  placeholder="000000"
                  value={codeOTP}
                  onChange={(e) => setCodeOTP(e.target.value.replace(/\D/g, '').slice(0, 6))}
                />
                <span className="aide">Code à six chiffres envoyé à {email}.</span>
              </div>
              <div style={{ display: 'flex', gap: '.6rem', flexWrap: 'wrap' }}>
                <button type="submit" className="btn btn--or" disabled={occupe}>Vérifier le code</button>
                <button type="button" className="btn btn--ligne btn--petit" onClick={() => void renvoyerCode()}>Renvoyer le code</button>
              </div>
            </form>
          )}

          <hr className="separateur" style={{ margin: '1.8rem 0' }} />
          <p className="aide" style={{ marginBottom: 0 }}>
            Vous n&apos;avez pas encore de compte ?{' '}
            <Link href="/#assistant" style={{ color: 'var(--encre)', textDecoration: 'underline' }}>
              démarrez une pré-inscription avec l&apos;assistant
            </Link>.
          </p>
        </div>
      </div>
    </div>
  );
}
