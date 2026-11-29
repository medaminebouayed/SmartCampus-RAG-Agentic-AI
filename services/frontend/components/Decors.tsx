/**
 * Décorations vectorielles pures (SVG), sans aucune image ni vidéo.
 *
 * Elles remplacent les visuels photographiques du site 2i2s, volontairement
 * exclus du projet. Les tracés reprennent la signature « ligne de vie » et
 * les codes graphiques bleu encre / or.
 */

/** Tracé ECG animé placé sous le héros. */
export function LigneVie() {
  return (
    <svg className="ligne-vie" viewBox="0 0 1200 64" preserveAspectRatio="none" role="presentation" aria-hidden="true" focusable="false">
      <path d="M0 32 H180 l14 0 8 -22 10 44 9 -30 11 8 H420 l16 0 7 -16 9 32 8 -22 10 6 H700 l14 0 8 -22 10 44 9 -30 11 8 H1000 l12 0 7 -14 8 28 8 -14 H1200" />
    </svg>
  );
}

/** Visuel abstrait d'une carte de formation (grille + nœuds + parcours). */
export function VisuelFormation({ variante = 0 }: { variante?: number }) {
  const couleurs = [['#E4A20D', '#123A78'], ['#F3C351', '#E4A20D'], ['#123A78', '#E4A20D']];
  const [primaire, secondaire] = couleurs[variante % couleurs.length];
  return (
    <svg viewBox="0 0 640 320" preserveAspectRatio="xMidYMid slice" role="presentation" aria-hidden="true" focusable="false">
      {/* Trame technique. */}
      <defs>
        <pattern id={`grille-${variante}`} width="32" height="32" patternUnits="userSpaceOnUse">
          <path d="M32 0H0V32" fill="none" stroke="rgba(255,255,255,.08)" strokeWidth="1" />
        </pattern>
      </defs>
      <rect width="640" height="320" fill={`url(#grille-${variante})`} />
      {/* Parcours potentiel : points reliés. */}
      <path
        d={`M40 ${230 - variante * 30} L170 ${150 + variante * 20} L300 ${190 - variante * 10} L430 ${100 + variante * 15} L600 ${140}`}
        fill="none" stroke={primaire} strokeWidth="2" strokeDasharray="6 8"
      />
      {[[40, 230 - variante * 30], [170, 150 + variante * 20], [300, 190 - variante * 10], [430, 100 + variante * 15], [600, 140]].map(([x, y], index) => (
        <g key={index}>
          <circle cx={x} cy={y} r={index === 2 ? 12 : 7} fill={index === 2 ? primaire : secondaire} opacity={index === 2 ? 1 : .75} />
          {index === 2 ? <circle cx={x} cy={y} r="22" fill="none" stroke={primaire} strokeWidth="1" opacity=".5" /> : null}
        </g>
      ))}
      {/* Cadre d'interface en filigrane. */}
      <rect x="472" y="34" width="132" height="86" rx="4" fill="none" stroke="rgba(255,255,255,.25)" />
      <path d="M486 58h54M486 72h98M486 86h72" stroke={secondaire} strokeWidth="2" opacity=".8" />
    </svg>
  );
}

/** Petit diagramme RAG : requête → sources → réponse (section technique). */
export function SchemaRAG() {
  return (
    <svg viewBox="0 0 420 260" width="100%" height="auto" role="img" aria-label="Schéma du parcours de recherche documentaire : question, retrieval, synthèse, réponse sourcée">
      <defs>
        <marker id="fleche-or" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M0 0 10 5 0 10z" fill="#E4A20D" />
        </marker>
      </defs>
      {[
        { y: 18, titre: 'Question', texte: 'fr · tn · arabizi' },
        { y: 82, titre: 'Retrieval', texte: 'vectoriel + BM25 + graphe' },
        { y: 146, titre: 'Synthèse', texte: 'réponse vérifiée' },
        { y: 210, titre: 'Réponse', texte: 'citations + pages' },
      ].map((etape, index) => (
        <g key={etape.titre}>
          <rect x="40" y={etape.y} width="340" height="50" rx="4" fill={index === 3 ? '#041531' : '#001E4B'} stroke="#E4A20D" strokeWidth="1" />
          <text x="60" y={etape.y + 22} fill="#FFFFFF" fontFamily="Archivo, sans-serif" fontSize="15" fontWeight="700">{etape.titre}</text>
          <text x="60" y={etape.y + 39} fill="#A9BAD6" fontFamily="IBM Plex Mono, monospace" fontSize="10">{etape.texte}</text>
          {index < 3 ? <path d={`M210 ${etape.y + 50} V${etape.y + 64}`} stroke="#E4A20D" strokeWidth="1.5" markerEnd="url(#fleche-or)" /> : null}
        </g>
      ))}
    </svg>
  );
}
