/**
 * Bandeau + en-tête collant + navigation + menu mobile.
 *
 * La structure reprend exactement les classes du site 2i2s (bandeau, entete,
 * marque, nav, btn btn--or, burger, menu-mobile). Les liens sont adaptés aux
 * trois acteurs connectés et au visiteur ; le rôle est lu dans AuthProvider.
 */
'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';
import { Logo, MotSymbole } from '@/components/Logo';
import { utiliserAuth } from '@/components/AuthProvider';

/** Ouvre le panneau de l'assistant depuis n'importe quel élément de page. */
export function ouvrirAssistant(): void {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent('smartcampus:ouvrir-assistant'));
}

/** Définition d'un lien de navigation, avec éventuel rôle requis. */
interface LienNavigation {
  href: string;
  libelle: string;
  roles?: Array<'C' | 'E' | 'R'>;
}

const LIENS: LienNavigation[] = [
  { href: '/', libelle: 'Accueil' },
  { href: '/candidat', libelle: 'Espace candidat', roles: ['C'] },
  { href: '/enseignant', libelle: 'Espace enseignant', roles: ['E'] },
  { href: '/responsable', libelle: 'Pilotage', roles: ['R'] },
  { href: '/connexion', libelle: 'Connexion' },
];

export function Entete() {
  const chemin = usePathname();
  const { role } = utiliserAuth();
  const [menuOuvert, setMenuOuvert] = useState(false);

  // Ferme le menu mobile à chaque changement de route.
  useEffect(() => { setMenuOuvert(false); }, [chemin]);

  /** Filtre les liens réservés aux acteurs connectés. */
  const liensVisibles = LIENS.filter((lien) => {
    if (!lien.roles) return true;
    // Le visiteur `V` ne peut accéder à aucun espace réservé.
    return role !== null && role !== 'V' && lien.roles.includes(role);
  });

  return (
    <>
      <div className="bandeau">
        <div className="enveloppe">
          <span>Sfax, Tunisie · IIT &amp; ISB — Groupe NAU</span>
          <div className="bandeau__liens">
            <a href="mailto:contact@smartcampus.tn">contact@smartcampus.tn</a>
            <a href="https://nau.tn" target="_blank" rel="noopener noreferrer">Groupe NAU ↗</a>
          </div>
        </div>
      </div>

      <header className="entete">
        <div className="enveloppe">
          <Link href="/" className="marque" aria-label="SmartCampus — retour à l'accueil">
            <Logo />
            <MotSymbole />
          </Link>

          <nav className="nav" aria-label="Navigation principale">
            {liensVisibles.map((lien) => (
              <Link
                key={lien.href}
                href={lien.href}
                className={`nav__lien ${chemin === lien.href ? 'actif' : ''}`}
                aria-current={chemin === lien.href ? 'page' : undefined}
              >
                {lien.libelle}
              </Link>
            ))}
          </nav>

          <button
            type="button"
            className="btn btn--or"
            onClick={ouvrirAssistant}
            aria-label="Ouvrir l'assistant d'orientation et se pré-inscrire"
          >
            Se pré-inscrire <span className="fleche" aria-hidden="true">→</span>
          </button>

          <button
            type="button"
            id="burger"
            className="burger"
            aria-expanded={menuOuvert}
            aria-controls="menu-mobile"
            aria-label={menuOuvert ? 'Fermer le menu' : 'Ouvrir le menu'}
            onClick={() => setMenuOuvert((ouvert) => !ouvert)}
          >
            <span /><span /><span />
          </button>
        </div>

        <div className={`menu-mobile ${menuOuvert ? 'ouvert' : ''}`} id="menu-mobile">
          {liensVisibles.map((lien) => (
            <Link
              key={lien.href}
              href={lien.href}
              aria-current={chemin === lien.href ? 'page' : undefined}
            >
              {lien.libelle}
            </Link>
          ))}
          <button type="button" className="btn btn--or" onClick={ouvrirAssistant}>
            Se pré-inscrire →
          </button>
        </div>
      </header>
    </>
  );
}
