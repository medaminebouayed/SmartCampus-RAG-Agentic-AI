/**
 * Coquille commune des trois tableaux de bord (candidat, enseignant,
 * responsable) et garde de routage par rôle.
 *
 * La protection est effectuée côté client à partir de GET /auth/me : aucun
 * jeton n'est stocké dans le navigateur. Le backend applique en plus son RBAC
 * Casbin : cette garde améliore l'ergonomie mais ne remplace pas la sécurité
 * serveur (notamment la règle CANDIDATE_003 pour les enseignants).
 */
'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState, type ReactNode } from 'react';
import { Logo } from '@/components/Logo';
import { utiliserAuth } from '@/components/AuthProvider';
import { EtatChargement } from '@/components/Etats';
import type { Role } from '@/lib/types';

/** Lien interne du menu latéral (ancre de section du tableau de bord). */
export interface LienTableau {
  href: string;
  libelle: string;
}

export function CoquilleTableau({
  role,
  titre,
  sousTitre,
  liens,
  children,
}: {
  role: Exclude<Role, 'V'>;
  titre: string;
  sousTitre: string;
  liens: LienTableau[];
  children: ReactNode;
}) {
  const routeur = useRouter();
  const { role: roleCourant, statut, utilisateur, deconnecter } = utiliserAuth();
  const [menuOuvert, setMenuOuvert] = useState(false);

  // Redirection immédiate si le rôle connecté ne correspond pas à la page.
  useEffect(() => {
    if (statut === 'visiteur' || (statut === 'authentifie' && roleCourant !== role)) {
      routeur.replace('/connexion');
    }
  }, [statut, roleCourant, role, routeur]);

  if (statut === 'chargement') {
    return (
      <div style={{ padding: '4rem 1rem' }}>
        <EtatChargement lignes={5} libelle="Vérification de votre accès" />
      </div>
    );
  }

  if (roleCourant !== role) {
    return (
      <div className="etat" role="alert" style={{ margin: '4rem auto', maxWidth: '560px' }}>
        <h3>Accès réservé</h3>
        <p>Cette page est réservée au rôle demandé. Redirection vers la connexion…</p>
        <Link href="/connexion" className="btn btn--encre btn--petit">Aller à la connexion</Link>
      </div>
    );
  }

  return (
    <div className="admin__coquille">
      <input
        type="checkbox"
        className="admin__interrupteur"
        id="menu-tableau"
        checked={menuOuvert}
        onChange={(evenement) => setMenuOuvert(evenement.target.checked)}
        aria-label="Afficher le menu latéral"
        style={{ position: 'absolute', opacity: 0, pointerEvents: 'none' }}
      />
      <aside className={`admin__barre ${menuOuvert ? 'ouverte' : ''}`} aria-label="Navigation du tableau de bord">
        <div className="admin__marque">
          <Logo clair taille={42} />
          <div>
            <strong>SmartCampus</strong>
            <span>{role === 'C' ? 'Espace candidat' : role === 'E' ? 'Espace enseignant' : 'Pilotage IIT · ISB'}</span>
          </div>
        </div>

        <nav className="admin__nav">
          <div className="admin__nav-groupe">
            <span className="admin__nav-titre">Mon espace</span>
            {liens.map((lien) => (
              <a key={lien.href} href={lien.href} className="admin__nav-lien" onClick={() => setMenuOuvert(false)}>
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
                  <path d="M4 4h7v7H4V4Zm9 0h7v7h-7V4ZM4 13h7v7H4v-7Zm9 0h7v7h-7v-7Z" fill="currentColor" />
                </svg>
                {lien.libelle}
              </a>
            ))}
          </div>
          <div className="admin__nav-groupe">
            <span className="admin__nav-titre">Navigation</span>
            <Link href="/" className="admin__nav-lien" onClick={() => setMenuOuvert(false)}>← Retour au site</Link>
          </div>
        </nav>

        <div className="admin__pied-barre">
          <span className="admin__nav-titre" style={{ margin: '0 .6rem .4rem' }}>
            {utilisateur ? `${utilisateur.prenom ?? ''} ${utilisateur.nom}`.trim() : 'Session'}
          </span>
          <button
            type="button"
            className="admin__nav-lien admin__deconnexion"
            onClick={() => void deconnecter().then(() => routeur.push('/'))}
          >
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
              <path d="M10 3v12H4V3h6Zm2 2h7v14h-7v-2h5V7h-5V5ZM7 8v2h3V8H7Z" fill="currentColor" />
            </svg>
            Se déconnecter
          </button>
        </div>
      </aside>

      {/* Voile mobile : ferme le menu au clic. */}
      <button
        type="button"
        className="admin__voile"
        aria-label="Fermer le menu latéral"
        onClick={() => setMenuOuvert(false)}
      />

      <div className="admin__contenu">
        <header className="admin__entete-page">
          <button
            type="button"
            className="admin__hamburger"
            aria-label={menuOuvert ? 'Fermer le menu' : 'Ouvrir le menu'}
            aria-expanded={menuOuvert}
            onClick={() => setMenuOuvert((ouvert) => !ouvert)}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M3 6h18v2H3V6Zm0 5h18v2H3v-2Zm0 5h18v2H3v-2Z" fill="currentColor" /></svg>
          </button>
          <h1 className="admin__titre-page">{titre}</h1>
          <span className="badge-langue" style={{ marginLeft: 'auto' }}>
            Rôle {role === 'C' ? 'Candidat' : role === 'E' ? 'Enseignant' : 'Responsable'}
          </span>
        </header>

        <main className="admin__corps">
          <p className="intro" style={{ marginBottom: '1.8rem' }}>{sousTitre}</p>
          {children}
        </main>
      </div>
    </div>
  );
}
