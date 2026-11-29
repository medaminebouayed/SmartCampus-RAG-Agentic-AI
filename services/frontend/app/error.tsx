/**
 * Frontière d'erreur globale (doit être un composant client dans App Router).
 * Affiche le message comprehensible et l'éventuel identifiant de requête.
 */
'use client';

import { useEffect } from 'react';
import Link from 'next/link';

export default function ErreurRoute({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    // Trace locale : les journaux serveur restent la source de vérité.
    console.error('[SmartCampus] Erreur de rendu :', error);
  }, [error]);

  return (
    <div className="section">
      <div className="enveloppe">
        <div className="etat" role="alert">
          <span className="etiquette">Incident</span>
          <h3>Cette page n&apos;a pas pu être affichée</h3>
          <p>Veuillez réessayer ou revenir à l&apos;accueil. Si le problème persiste, mentionnez la référence ci-dessous.</p>
          {error.digest ? <p className="code-erreur">Référence : {error.digest}</p> : null}
          <div style={{ display: 'flex', gap: '.6rem', justifyContent: 'center', flexWrap: 'wrap' }}>
            <button type="button" className="btn btn--encre btn--petit" onClick={reset}>Réessayer</button>
            <Link href="/" className="btn btn--ligne btn--petit">Retour à l&apos;accueil</Link>
          </div>
        </div>
      </div>
    </div>
  );
}
