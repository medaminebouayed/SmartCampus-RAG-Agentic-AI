/**
 * État de chargement global (App Router) affiché pendant la préparation d'une
 * route. Reprend les squelettes animés du système de design.
 */
export default function Chargement() {
  return (
    <div style={{ paddingBlock: '5rem' }} aria-busy="true">
      <div className="enveloppe">
        <span className="etiquette">Chargement</span>
        <div className="squelette ligne-squelette courte" />
        <div className="squelette ligne-squelette moyenne" />
        <div className="squelette ligne-squelette" />
        <div className="grille-3" style={{ marginTop: '2rem' }}>
          {[0, 1, 2].map((index) => (
            <div key={index} className="carte">
              <div className="squelette ligne-squelette courte" />
              <div className="squelette ligne-squelette moyenne" />
              <div className="squelette ligne-squelette" />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
