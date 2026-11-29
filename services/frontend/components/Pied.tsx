/**
 * Pied de page détaillé, calqué sur la structure du site 2i2s :
 * identité + réseaux (SVG inline), formation, université, admission,
 * groupe NAU et contact. Aucune image n'est utilisée.
 */
import Link from 'next/link';
import { Logo } from '@/components/Logo';

/** Icônes sociales vectorielles (tracés/remplis, sans ressource externe). */
const RESEAUX = [
  { nom: 'Facebook', chemin: 'M14 9h3V6h-3c-2.2 0-4 1.8-4 4v2H8v3h2v7h3v-7h3l1-3h-4v-2c0-.6.4-1 1-1z' },
  { nom: 'Instagram', chemin: 'M12 2c2.7 0 3.1 0 4.1.1 1.1 0 1.8.2 2.4.5.6.2 1.1.6 1.6 1.1s.8 1 1.1 1.6c.2.6.4 1.3.5 2.4 0 1 .1 1.4.1 4.1s0 3.1-.1 4.1c0 1.1-.2 1.8-.5 2.4-.2.6-.6 1.1-1.1 1.6s-1 .8-1.6 1.1c-.6.2-1.3.4-2.4.5-1 0-1.4.1-4.1.1s-3.1 0-4.1-.1c-1.1 0-1.8-.2-2.4-.5-.6-.2-1.1-.6-1.6-1.1s-.8-1-1.1-1.6c-.2-.6-.4-1.3-.5-2.4C2 15.1 2 14.7 2 12s0-3.1.1-4.1c0-1.1.2-1.8.5-2.4.2-.6.6-1.1 1.1-1.6S4.7 3.1 5.3 2.9c.6-.2 1.3-.4 2.4-.5C8.9 2 9.3 2 12 2zm0 5a5 5 0 100 10 5 5 0 000-10zm0 2.2a2.8 2.8 0 110 5.6 2.8 2.8 0 010-5.6zM17.5 5.9a1.2 1.2 0 100 2.4 1.2 1.2 0 000-2.4z' },
  { nom: 'LinkedIn', chemin: 'M6.9 8.5v11H3.5v-11h3.4zM5.2 3a2 2 0 110 4 2 2 0 010-4zM20.5 19.5h-3.4v-5.8c0-1.4-.5-2.3-1.7-2.3-.9 0-1.5.6-1.7 1.2-.1.2-.1.5-.1.9v6H10s.1-10 0-11h3.4v1.6c.5-.7 1.3-1.8 3.1-1.8 2.3 0 4 1.5 4 4.7v6.5z' },
];

export function Pied() {
  return (
    <footer className="pied">
      <div className="enveloppe">
        <div className="pied__grille">
          {/* Identité */}
          <div>
            <span className="pied__logo"><Logo taille={56} /></span>
            <p>
              Plateforme d&apos;orientation intelligente des établissements IIT et ISB
              (Groupe NAU). Un parcours sourcé, accessible en français, en tunisien
              et en arabizi.
            </p>
            <div className="reseaux">
              {RESEAUX.map((reseau) => (
                <a key={reseau.nom} href={`https://www.${reseau.nom.toLowerCase()}.com/`} aria-label={reseau.nom} target="_blank" rel="noopener noreferrer">
                  <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d={reseau.chemin} /></svg>
                </a>
              ))}
            </div>
          </div>

          {/* Formation */}
          <div>
            <h4>Formation</h4>
            <ul>
              <li><Link href="/#formations">Formations IIT</Link></li>
              <li><Link href="/#formations">Formations ISB</Link></li>
              <li><Link href="/#assistant">Assistant d&apos;orientation</Link></li>
            </ul>
            <h4 style={{ marginTop: '1.8rem' }}>Université</h4>
            <ul>
              <li><Link href="/#approche">Notre approche</Link></li>
              <li><Link href="/#groupe">Groupe NAU</Link></li>
            </ul>
          </div>

          {/* Admission */}
          <div>
            <h4>Admission</h4>
            <ul>
              <li><Link href="/connexion">Connexion candidat</Link></li>
              <li><Link href="/#assistant">Pré-inscription en ligne</Link></li>
              <li><Link href="/#parcours">QCM d&apos;orientation</Link></li>
              <li><Link href="/#parcours">Entretien individuel</Link></li>
            </ul>
          </div>

          {/* Groupe et contact */}
          <div>
            <h4>Groupe NAU</h4>
            <ul>
              <li><a href="https://www.iit.tn" target="_blank" rel="noopener noreferrer">IIT — Institut International de Technologie</a></li>
              <li><a href="https://www.isb.tn" target="_blank" rel="noopener noreferrer">ISB — International School of Business</a></li>
              <li><a href="https://nau.tn" target="_blank" rel="noopener noreferrer">NAU — North American Private University</a></li>
            </ul>
            <h4 style={{ marginTop: '1.8rem' }}>Contact</h4>
            <ul>
              <li>Campus Groupe NAU, Route de Tunis, Sfax, Tunisie</li>
              <li><a href="tel:+21674000000">+216 74 000 000</a></li>
              <li><a href="mailto:contact@smartcampus.tn">contact@smartcampus.tn</a></li>
            </ul>
          </div>
        </div>

        <div className="pied__bas">
          <span>© 2026 SmartCampus AI — IIT &amp; ISB, Groupe NAU</span>
          <span>S’orienter · Comprendre · Réussir</span>
        </div>
      </div>
    </footer>
  );
}
