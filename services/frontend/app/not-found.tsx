/**
 * Page 404. Aucune image : le grand chiffre et le tracé sont en CSS/SVG.
 */
import Link from 'next/link';

export default function Introuvable() {
  return (
    <div className="section">
      <div className="enveloppe" style={{ textAlign: 'center' }}>
        <span className="etiquette">Erreur 404</span>
        <h1 style={{ color: 'var(--encre)' }}>Cette page est introuvable</h1>
        <p className="intro" style={{ margin: '1rem auto 2rem' }}>
          Le lien demandé n&apos;existe pas ou a été déplacé. L&apos;assistant peut vous
          orienter vers la bonne rubrique.
        </p>
        <Link href="/" className="btn btn--or">Retour à l&apos;accueil <span className="fleche" aria-hidden="true">→</span></Link>
      </div>
    </div>
  );
}
