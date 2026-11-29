/**
 * Logo vectoriel SmartCampus (SVG pur, aucune image distante).
 *
 * Le bouclier et le caducée stylisé reprennent la grammaire visuelle 2i2s :
 * bleu encre + or, tracés fins et symétrie. Le composant accepte une variante
 * « claire » pour les fonds sombres (en-tête des tableaux de bord).
 */
export function Logo({ clair = false, taille = 52 }: { clair?: boolean; taille?: number }) {
  const fond = clair ? 'rgba(255,255,255,.1)' : '#001E4B';
  const trait = '#E4A20D';
  const texte = clair ? '#FFFFFF' : '#001E4B';

  return (
    <span className="marque__symbole" style={{ width: taille, height: taille, background: fond }} aria-hidden="true">
      <svg width={taille * 0.66} height={taille * 0.66} viewBox="0 0 48 48" role="presentation" focusable="false">
        {/* Bouclier institutionnel. */}
        <path d="M24 3 6 10v13c0 11 7.4 18.5 18 22 10.6-3.5 18-11 18-22V10L24 3Z" fill="none" stroke={texte} strokeWidth="2" />
        {/* Caducée simplifié : axe + deux serpents symétriques. */}
        <path d="M24 10v27" stroke={trait} strokeWidth="2" strokeLinecap="round" />
        <path d="M24 14c-7-4-11 2-5 6s-2 10-5 6M24 14c7-4 11 2 5 6s2 10 5 6" fill="none" stroke={trait} strokeWidth="1.6" strokeLinecap="round" />
        <path d="M17 13h14M17 36h14" stroke={texte} strokeWidth="1.4" strokeLinecap="round" />
      </svg>
    </span>
  );
}

/** Mot-symbole textuel placé à côté du logo. */
export function MotSymbole() {
  return (
    <span className="marque__texte">
      <strong>SmartCampus</strong>
      <span>Orientation IA · IIT &amp; ISB</span>
    </span>
  );
}
