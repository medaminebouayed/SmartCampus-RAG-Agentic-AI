# =============================================================================
# Frontend SmartCampus — build multi-étapes, image de production non-root.
# Sortie : serveur Next.js « standalone » sur le port 3000.
# Le build est hors ligne : aucune police ni image n'est téléchargée à la
# compilation (import CSS des polices résolu par le navigateur au runtime).
# =============================================================================

# ---------- Étape 1 : dépendances ----------
FROM node:22-alpine AS deps
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
# Copie des manifestes uniquement pour profiter du cache Docker des couches npm.
COPY package.json package-lock.json ./
# Versions exactes épinglées : `npm ci` garantit une installation reproductible
# et échoue si le lockfile et package.json ne sont plus synchronisés.
RUN npm ci --no-audit --no-fund

# ---------- Étape 2 : compilation ----------
FROM node:22-alpine AS builder
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

# ---------- Étape 3 : image d'exécution ----------
FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

# Utilisateur non privilégié dédié (aucun root dans le conteneur final).
RUN addgroup -S nodejs && adduser -S nextjs -G nodejs

# Le dossier public ne contient que des fichiers texte : aucune image distante.
COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs
EXPOSE 3000

# L'URL de l'API est relative (`/api/v1`) et passe par la passerelle Nginx.
# NEXT_PUBLIC_API_BASE_URL est figée au build : la changer avant `docker build`
# uniquement si l'frontend doit parler directement au backend.
CMD ["node", "server.js"]
