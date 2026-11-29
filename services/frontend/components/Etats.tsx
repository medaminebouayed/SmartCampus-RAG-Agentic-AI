/**
 * Composants d'état réutilisables : chargement, erreur, vide et pastilles.
 *
 * Centraliser ces états garantit une expérience cohérente sur les quatre
 * tableaux de bord et sur l'assistant, avec des attributs ARIA explicites.
 */
import type { ReactNode } from 'react';
import type { ErreurService } from '@/lib/api';

/** Affiche des lignes de squelette pendant le chargement d'une liste. */
export function EtatChargement({ lignes = 4, libelle = 'Chargement des données' }: {
  lignes?: number;
  libelle?: string;
}) {
  return (
    <div className="etat" role="status" aria-live="polite" aria-label={libelle}>
      <span className="sr-only">{libelle}…</span>
      {Array.from({ length: lignes }).map((_, index) => (
        <div
          key={index}
          className={`squelette ligne-squelette ${index % 3 === 0 ? 'courte' : index % 3 === 1 ? 'moyenne' : ''}`}
        />
      ))}
    </div>
  );
}

/** Affiche une erreur normalisée (code métier + request_id pour corrélation). */
export function EtatErreur({ erreur, surReessayer }: {
  erreur: unknown;
  surReessayer?: () => void;
}) {
  const service = erreur as ErreurService | undefined;
  const code = service?.code ?? 'ERREUR_INCONNUE';
  const message = service?.message ?? 'Une erreur inattendue est survenue.';
  const requestId = service?.requestId;

  return (
    <div className="etat alerte--erreur" role="alert">
      <h3>Impossible d'afficher ces informations</h3>
      <p>{message}</p>
      <p className="code-erreur">
        Code : {code}
        {requestId ? ` · Référence : ${requestId}` : ''}
      </p>
      {surReessayer ? (
        <button type="button" className="btn btn--encre btn--petit" onClick={surReessayer}>
          Réessayer
        </button>
      ) : null}
    </div>
  );
}

/** Affiche un état vide avec appel à l'action facultatif. */
export function EtatVide({ titre, description, action }: {
  titre: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="etat">
      <h3>{titre}</h3>
      <p>{description}</p>
      {action}
    </div>
  );
}

/** Pastille colorée pour les statuts métier. */
export function Pastille({ children, ton = 'neutre' }: {
  children: ReactNode;
  ton?: 'neutre' | 'ok' | 'nouveau' | 'erreur';
}) {
  const classe = ton === 'ok' ? 'pastille--ok'
    : ton === 'nouveau' ? 'pastille--nouveau'
      : ton === 'erreur' ? 'pastille--erreur' : '';
  return <span className={`pastille ${classe}`}>{children}</span>;
}

/** En-tête standard d'une section de tableau de bord. */
export function EnteteSection({ titre, description, action }: {
  titre: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="admin__entete-section">
      <div>
        <h2>{titre}</h2>
        {description ? <p>{description}</p> : null}
      </div>
      {action}
    </div>
  );
}

/** Contrôles de pagination conformes aux tables 24 et 25. */
export function Pagination({ page, totalPages, surChanger }: {
  page: number;
  totalPages: number;
  surChanger: (page: number) => void;
}) {
  return (
    <nav className="pagination" aria-label="Pagination des résultats">
      <button
        type="button"
        className="pagination__lien"
        disabled={page <= 1}
        onClick={() => surChanger(page - 1)}
      >
        ← Précédent
      </button>
      <span className="pagination__etat">Page {page} / {Math.max(totalPages, 1)}</span>
      <button
        type="button"
        className="pagination__lien"
        disabled={page >= totalPages}
        onClick={() => surChanger(page + 1)}
      >
        Suivant →
      </button>
    </nav>
  );
}
