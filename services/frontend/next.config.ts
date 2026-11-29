/**
 * Configuration Next.js du frontend SmartCampus.
 *
 * - `output: 'standalone'` : produit un serveur Node autonome pour l'image Docker
 *   multi-étapes (aucun `next start` avec dépendances de développement).
 * - `images.unoptimized` : le projet n'utilise AUCUNE image distante ni locale
 *   (décors CSS/SVG uniquement) ; on désactive donc toute optimisation réseau.
 * - Les polices ne sont pas chargées par `next/font` : elles sont importées via
 *   une règle CSS `@import` résolue par le navigateur au runtime, avec des
 *   polices système de repli. Le build reste ainsi entièrement hors ligne.
 */
import type { NextConfig } from 'next';

const configurationNext: NextConfig = {
  output: 'standalone',
  reactStrictMode: true,
  poweredByHeader: false,
  images: {
    unoptimized: true,
  },
  // Les avertissements ESLint ne bloquent pas la compilation en environnement
  // déconnecté (aucun plugin ESLint supplémentaire n'est requis au build).
  eslint: {
    ignoreDuringBuilds: true,
  },
};

export default configurationNext;
