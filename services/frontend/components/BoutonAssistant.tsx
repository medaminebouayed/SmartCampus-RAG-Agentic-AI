/**
 * Bouton client léger utilisé dans les pages serveur pour ouvrir l'assistant.
 * Il évite de transformer toute la page d'accueil en composant client.
 */
'use client';

import { ouvrirAssistant } from '@/components/Entete';

export function BoutonAssistant({
  children,
  className = 'btn btn--or',
  libelle,
}: {
  children: React.ReactNode;
  className?: string;
  libelle?: string;
}) {
  return (
    <button type="button" className={className} onClick={ouvrirAssistant} aria-label={libelle}>
      {children}
    </button>
  );
}
