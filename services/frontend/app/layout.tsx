/**
 * Layout racine de l'application Next.js (App Router).
 *
 * - structure commune : bandeau/en-tête, contenu, pied, assistant flottant ;
 * - AuthProvider centralise cookies httpOnly / session visiteur / rôle ;
 * - la feuille de style contient l'intégralité du système de design 2i2s ;
 * - aucune police n'est chargée au build (import CSS runtime + fallbacks).
 */
import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import '@/styles/globals.css';
import { AuthProvider } from '@/components/AuthProvider';
import { Entete } from '@/components/Entete';
import { Pied } from '@/components/Pied';
import { AssistantChat } from '@/components/AssistantChat';

export const metadata: Metadata = {
  title: {
    default: 'SmartCampus AI — Orientation IIT & ISB',
    template: '%s — SmartCampus AI',
  },
  description:
    'Assistant d’orientation intelligent des établissements IIT et ISB : formations, préinscription, QCM et entretiens, avec réponses sourcées.',
  robots: { index: true, follow: true },
};

export default function LayoutRacine({ children }: { children: ReactNode }) {
  return (
    <html lang="fr">
      <body>
        {/* Lien d'évitement pour la navigation clavier (accessibilité). */}
        <a href="#contenu" className="sr-only">Aller au contenu principal</a>
        <AuthProvider>
          <Entete />
          {/* `<div>` et non `<main>` : les tableaux de bord portent leur propre
              balise <main>, ce qui évite d'imbriquer deux landmarks. */}
          <div id="contenu">{children}</div>
          <Pied />
          <AssistantChat />
        </AuthProvider>
      </body>
    </html>
  );
}
