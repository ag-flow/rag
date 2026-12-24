#!/usr/bin/env bash
#
# dev-deploy.sh — Build local + déploiement Docker pour une instance DEV.
#
# Cible : machine de dev (LXC, VM, poste local) avec Docker installé.
# Le script :
#   1. git pull (ou clone si pas encore fait)
#   2. Crée .env depuis .env.example si absent (+ secrets aléatoires)
#   3. Build les images locales (backend ; frontend skippé tant que M5 pas commencé)
#   4. Down de la stack (avec -v si --reset), puis choix du port HTTP de l'IHM :
#      premier libre à partir de RAG_HTTP_PORT (défaut 80), mémorisé dans .env
#   5. Pull images registry (postgres + caddy + pgweb + alloy), démarrage de
#      Postgres seul + réalignement de ses règles de tri, puis up -d complet
#      puis purge du cache Docker, au plus une fois par semaine (non bloquante)
#   Final : attend que /health réponde et affiche /version (timeout 60s)
#
# Usage :
#   ./dev-deploy.sh                       # reste sur la branche courante, pull
#   ./dev-deploy.sh feat/ma-branche       # checkout cette branche, puis pull
#   ./dev-deploy.sh --reset               # DESTRUCTIF : down -v (purge volumes)
#   ./dev-deploy.sh feat/ma-branche --reset
#
# Le flag --reset force un `docker compose down -v` qui purge les volumes
# nommés Docker (`postgres_data`, `caddy_data`, `caddy_config`). La base
# Postgres repart de zéro avec POSTGRES_PASSWORD du .env. Le `.env` est
# conservé.
#
# ─── Réutilisabilité ────────────────────────────────────────────────────────
# Ce script est conçu comme un template. Pour le reprendre dans un autre
# projet, modifier UNIQUEMENT la section « Configuration du projet » ci-dessous
# (PROJECT_NAME et REPO_URL). Tous les noms dérivés — images Docker, env vars,
# répertoires applicatifs — sont calculés à partir de PROJECT_NAME.

set -euo pipefail

# ─── Configuration du projet (À MODIFIER lors d'une réutilisation) ──────────
PROJECT_NAME="rag"
PROJECT_NAME_UPPER="$(echo "$PROJECT_NAME" | tr '[:lower:]' '[:upper:]')"
REPO_URL="${REPO_URL:-git@github.com:ag-flow/rag.git}"


COMPOSE_FILE="docker-compose-dev.yml"

# Parse args : on accepte un mix « branche optionnelle » + « flags --xxx ».
# Tout ce qui commence par `--` est un flag ; le reste est la branche.
TARGET_BRANCH=""
RESET_DATA=0
for arg in "$@"; do
  case "$arg" in
    --reset)
      RESET_DATA=1
      ;;
    --*)
      echo "✗ Flag inconnu : ${arg}" >&2
      echo "  Flags supportés : --reset" >&2
      exit 1
      ;;
    *)
      if [ -n "$TARGET_BRANCH" ]; then
        echo "✗ Plusieurs branches passées en argument : '${TARGET_BRANCH}' et '${arg}'" >&2
        exit 1
      fi
      TARGET_BRANCH="$arg"
      ;;
  esac
done

# ─── 0) Pré-requis : Docker installé ─────────────────────────────────────────

if ! command -v docker >/dev/null 2>&1; then
  cat >&2 <<EOF
✗ Docker n'est pas installé sur ce serveur.

Installer Docker sur Debian/Ubuntu :
    curl -fsSL https://get.docker.com | sh
    sudo systemctl enable --now docker

Puis relancer ./dev-deploy.sh.
EOF
  exit 1
fi

if ! command -v ss >/dev/null 2>&1; then
  echo "✗ Commande 'ss' absente (détection des ports occupés)." >&2
  echo "  Installer iproute2 : sudo apt install iproute2" >&2
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "✗ Docker Compose v2 manquant (commande 'docker compose' absente)." >&2
  echo "  Installer le plugin compose : sudo apt install docker-compose-plugin" >&2
  exit 1
fi

# ─── 1) Positionnement dans le repo ─────────────────────────────────────────

if [ -d ".git" ]; then
  if [ -n "$TARGET_BRANCH" ]; then
    echo "[1/5] Repo détecté dans $(pwd) — switch vers ${TARGET_BRANCH}..."
    git fetch origin
    git checkout "$TARGET_BRANCH"
    git pull --ff-only origin "$TARGET_BRANCH"
  else
    CURRENT_BRANCH="$(git branch --show-current)"
    echo "[1/5] Repo détecté dans $(pwd) — pull branche courante (${CURRENT_BRANCH})..."
    git pull --ff-only
  fi
else
  APP_DIR="${PROJECT_NAME}"
  if [ -d "$APP_DIR/.git" ]; then
    if [ -n "$TARGET_BRANCH" ]; then
      echo "[1/5] Repo dans ./${APP_DIR} — switch vers ${TARGET_BRANCH}..."
      git -C "$APP_DIR" fetch origin
      git -C "$APP_DIR" checkout "$TARGET_BRANCH"
      git -C "$APP_DIR" pull --ff-only origin "$TARGET_BRANCH"
    else
      CURRENT_BRANCH="$(git -C "$APP_DIR" branch --show-current)"
      echo "[1/5] Repo dans ./${APP_DIR} — pull branche courante (${CURRENT_BRANCH})..."
      git -C "$APP_DIR" pull --ff-only
    fi
  else
    # Premier clone : on demande explicitement une branche cible (sinon
    # on ne sait pas laquelle prendre — pas de "branche courante" possible).
    if [ -z "$TARGET_BRANCH" ]; then
      echo "[1/5] Aucun repo trouvé. Premier clone — précise la branche en argument :"
      echo "      ./dev-deploy.sh main"
      exit 1
    fi
    echo "[1/5] Clone du repo dans ./${APP_DIR} (branche ${TARGET_BRANCH})..."
    git clone --branch "$TARGET_BRANCH" "$REPO_URL" "$APP_DIR"
  fi
  cd "$APP_DIR"
fi

# ─── 2) .env ────────────────────────────────────────────────────────────────

# Génère un secret URL-safe de N chars (base64-derived, sans +/=).
# Utilisable directement dans une URL ou un DSN sans escape.
gen_urlsafe() {
  openssl rand -base64 48 | tr '+/' '-_' | tr -d '=' | head -c "${1:-24}"
}

# Substitue la valeur d'une clé `KEY=...` dans un .env.
# Délimiteur sed = `#` pour ne pas être gêné par `/` (présent dans base64).
# Les valeurs générées ne contiennent ni `#` ni `&` (caractères spéciaux sed).
set_env_value() {
  local file="$1" key="$2" value="$3"
  sed -i "s#^${key}=.*#${key}=${value}#" "$file"
}

# Lit la valeur d'une variable depuis .env. Centralisé ici pour éviter de
# coder la regex inline dans une awk single-quoted (où ${PROJECT_NAME_UPPER}
# ne s'expanserait pas).
# Retourne une chaîne vide si .env absent ou clé non trouvée.
read_env_var() {
  local key="$1"
  [ -f ".env" ] || return 0
  awk -F'=' -v k="$key" '$1 == k {print $2; exit}' .env | tr -d '\r'
}

# Détecte l'IPv4 utilisable pour afficher les URLs de smoke. Essaie d'abord
# l'interface de la route par défaut (fonctionne quel que soit son nom :
# eth0, ens18, enp0s3…), puis retombe sur eth0 explicitement si la route
# par défaut n'est pas déterminable. Retourne vide si aucune des deux
# méthodes n'aboutit.
detect_eth0_ip() {
  local iface ip_addr
  iface="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<=NF;i++) if ($i=="dev") print $(i+1)}' | head -1)"
  if [ -n "$iface" ]; then
    ip_addr="$(ip -4 -o addr show dev "$iface" 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -1)"
    [ -n "$ip_addr" ] && { echo "$ip_addr"; return 0; }
  fi
  ip -4 -o addr show dev eth0 2>/dev/null \
    | awk '{print $4}' | cut -d/ -f1 | head -1
}

# Ajoute au .env les clés présentes dans .env.example mais manquantes côté
# local (typiquement : nouvelles variables introduites par un git pull). Les
# valeurs existantes ne sont JAMAIS écrasées — on ajoute seulement les clés
# absentes, avec la valeur par défaut du .env.example. Sans ce sync, une
# nouvelle var Pydantic restera invisible côté container malgré le commit
# repo, jusqu'à ce que l'admin édite manuellement le .env du serveur.
sync_new_vars_from_example() {
  local env_file=".env" example_file=".env.example"
  [ -f "$env_file" ] || return 0
  [ -f "$example_file" ] || return 0
  local added=()
  while IFS= read -r line; do
    case "$line" in
      ''|\#*) continue ;;
    esac
    local key="${line%%=*}"
    [ -z "$key" ] && continue
    if ! grep -qE "^${key}=" "$env_file"; then
      # Premier ajout : on prefixe d'un séparateur lisible.
      if [ ${#added[@]} -eq 0 ]; then
        {
          echo ""
          echo "# Nouvelles variables ajoutées par dev-deploy.sh ($(date -I))"
        } >> "$env_file"
      fi
      echo "$line" >> "$env_file"
      added+=("$key")
    fi
  done < "$example_file"
  if [ ${#added[@]} -gt 0 ]; then
    echo "      + ${#added[@]} nouvelle(s) variable(s) ajoutée(s) au .env :"
    for k in "${added[@]}"; do
      echo "          - ${k}"
    done
  fi
}

# ─── HARPOCRATE_DEK (init si absent) ─────────────────────────
# Passphrase pgcrypto qui chiffre les api_keys des coffres Harpocrate en DB.
# Obligatoire dès qu'un coffre est créé (sinon 500 sur POST /admin/harpocrate-vaults).
ensure_harpocrate_dek() {
  local env_file="$1"
  local current
  current=$(grep -E '^HARPOCRATE_DEK=' "$env_file" 2>/dev/null \
            | head -1 | cut -d= -f2- || true)
  if [[ -n "$current" ]]; then
    echo "  ✓ HARPOCRATE_DEK déjà défini"
    return 0
  fi

  local dek
  dek="$(gen_urlsafe 48)"

  if grep -qE '^HARPOCRATE_DEK=' "$env_file"; then
    sed -i "s|^HARPOCRATE_DEK=.*|HARPOCRATE_DEK=${dek}|" "$env_file"
  else
    echo "HARPOCRATE_DEK=${dek}" >> "$env_file"
  fi

  echo "  ✓ HARPOCRATE_DEK généré (48 chars)"
}


if [ ! -f ".env" ]; then
  if [ -f ".env.example" ]; then
    echo "[2/5] .env absent → création depuis .env.example + génération secrets aléatoires"
    cp .env.example .env

    # Secrets auto-générés (M1) :
    # - POSTGRES_PASSWORD : 32 chars URL-safe — utilisé par DATABASE_URL et
    #   RAG_POSTGRES_ADMIN_URL via interpolation du .env.
    # - RAG_MASTER_KEY    : 48 chars URL-safe — Bearer admin (cf. M2).
    PG_PASS="$(gen_urlsafe 32)"
    MASTER_KEY="$(gen_urlsafe 48)"

    set_env_value .env "POSTGRES_PASSWORD" "$PG_PASS"
    set_env_value .env "${PROJECT_NAME_UPPER}_MASTER_KEY" "$MASTER_KEY"

    # `.env` contient des secrets : restreindre les permissions.
    chmod 600 .env

    echo "      ✓ POSTGRES_PASSWORD              : généré ($(echo -n "$PG_PASS" | wc -c) chars)"
    echo "      ✓ ${PROJECT_NAME_UPPER}_MASTER_KEY                 : généré ($(echo -n "$MASTER_KEY" | wc -c) chars)"
    echo
    echo "      ⚠  Configurer les coffres Harpocrate via l'IHM /ui/settings/harpocrate-vaults"
    echo "         après le premier démarrage (HARPOCRATE_DEK requis)."
  else
    echo "[2/5] ✗ .env absent et .env.example introuvable — config requise pour démarrer" >&2
    exit 1
  fi
else
  echo "[2/5] .env déjà présent (secrets non régénérés)."
  sync_new_vars_from_example
fi

if [ -f ".env" ]; then
  ensure_harpocrate_dek ".env"
fi

# ─── 3) Build images locales ────────────────────────────────────────────────

echo "[3/5] Build de ${PROJECT_NAME}-backend:dev..."
if [ -f backend/Dockerfile ]; then
  # Tag :dev pour la trace de build + :latest pour que docker-compose tire l'image
  # qui vient d'être construite (le compose référence rag-backend:latest).
  docker build -t "${PROJECT_NAME}-backend:dev" -t "${PROJECT_NAME}-backend:latest" backend/
else
  echo "      backend/Dockerfile absent — build skippé (phase d'amorçage)."
fi

echo "      Build de ${PROJECT_NAME}-frontend:dev..."
if [ -f frontend/Dockerfile ]; then
  docker build -t "${PROJECT_NAME}-frontend:dev" -t "${PROJECT_NAME}-frontend:latest" frontend/
else
  echo "      frontend/Dockerfile absent — build skippé (jalon M5 pas encore commencé)."
fi

# ─── 4) Stop + cleanup orphelins ────────────────────────────────────────────

echo "[4/5] Arrêt de la stack (incl. orphelins)..."
if [ "$RESET_DATA" = "1" ]; then
  # `down -v` purge les volumes nommés Docker : `postgres_data` (base
  # complète réinit au prochain up avec POSTGRES_PASSWORD du .env),
  # `caddy_data`, `caddy_config`. Le .env est conservé.
  echo "      ⚠  --reset : down -v (purge postgres_data + caddy_data + caddy_config)"
  if ! docker compose -f "$COMPOSE_FILE" down -v --remove-orphans; then
    echo "✗ --reset demandé mais 'docker compose down -v' a échoué — les volumes n'ont PAS été purgés." >&2
    echo "  Corriger la cause (ex: .env manquant/invalide) avant de relancer, sous peine de repartir sur l'ancienne base." >&2
    exit 1
  fi
else
  docker compose -f "$COMPOSE_FILE" down --remove-orphans || true
fi

# ─── 4b) Port HTTP de l'IHM : premier libre à partir du port souhaité ───────
# APRÈS l'arrêt de notre stack : avant, le 80 serait vu occupé par notre
# propre Caddy et on dériverait d'un port à chaque déploiement. Le port
# souhaité vient de RAG_HTTP_PORT dans .env (défaut 80) ; s'il est pris par une
# autre stack (ex. docflow sur la même machine), on prend le suivant libre au
# lieu de lui voler le port ou d'échouer au `up`.
# shellcheck source=scripts/ports.sh
source scripts/ports.sh
HTTP_PORT_WANTED="$(read_env_var RAG_HTTP_PORT)"
HTTP_PORT_WANTED="${HTTP_PORT_WANTED:-80}"
if ! [[ "$HTTP_PORT_WANTED" =~ ^[0-9]+$ ]] || [ "$HTTP_PORT_WANTED" -lt 1 ] || [ "$HTTP_PORT_WANTED" -gt 65435 ]; then
  echo "✗ RAG_HTTP_PORT invalide dans .env : '${HTTP_PORT_WANTED}'" >&2
  exit 1
fi
if ! RAG_HTTP_PORT="$(first_free_port "$HTTP_PORT_WANTED" 100)"; then
  echo "✗ Aucun port libre entre ${HTTP_PORT_WANTED} et $((HTTP_PORT_WANTED + 100)) pour l'IHM." >&2
  exit 1
fi
export RAG_HTTP_PORT
# Mémorisé dans .env, que compose lit seul : sans ça, un `docker compose up`
# lancé à la main (cf. conseils plus bas) recréerait Caddy sur le 80 et
# reprendrait le port de l'autre stack. Exception assumée à la règle « le sync
# n'écrase jamais une clé » : cette valeur est un état calculé par le script,
# pas un réglage saisi par l'admin.
if [ -z "$(read_env_var RAG_HTTP_PORT)" ]; then
  echo "RAG_HTTP_PORT=${RAG_HTTP_PORT}" >> .env
elif [ "$(read_env_var RAG_HTTP_PORT)" != "$RAG_HTTP_PORT" ]; then
  set_env_value .env RAG_HTTP_PORT "$RAG_HTTP_PORT"
fi
if [ "$RAG_HTTP_PORT" != "$HTTP_PORT_WANTED" ]; then
  echo "      ⚠  Port ${HTTP_PORT_WANTED} déjà utilisé sur ce host — IHM publiée sur le port ${RAG_HTTP_PORT}."
  echo "         Si l'accès passe par une URL publique ou un client OIDC, y reporter ce port."
else
  echo "      Port HTTP de l'IHM : ${RAG_HTTP_PORT}"
fi

# ─── 5) Pull images registry restantes (postgres) puis up ──────────────────

echo "[5/5] Pull images registry (postgres + caddy + pgweb + alloy)..."
# On pull SEULEMENT les services tiers (services avec `image:` pur, sans `build:`).
# Les services rag-backend et rag-frontend ont à la fois `image:` et `build:` :
# `docker compose pull` SANS argument tente quand même de les pull depuis le
# registry (qui n'existe pas — images custom buildées localement en étape [3/5])
# et affiche des erreurs « pull access denied » qui polluent la sortie sans
# bloquer le déploiement. On préfère lister explicitement les services tiers.
docker compose -f "$COMPOSE_FILE" pull postgres caddy pgweb alloy || true

echo "      Démarrage de la stack..."
# Expose le SHA git courant au compose (variable interpolée dans
# docker-compose-dev.yml → backend.environment.GIT_SHA). Fallback "unknown"
# si jamais on est hors d'un repo git (cas du clone fraîchement créé plus haut,
# qui a forcément un .git, mais on garde le filet).
export GIT_SHA="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
# Postgres d'abord, seul : ses règles de tri se réalignent avant que le backend
# n'écrive (cf. scripts/pg-collation-repair.sh). Un échec arrête le déploiement :
# servir avec des index de texte faux est pire que ne pas servir.
docker compose -f "$COMPOSE_FILE" up -d --pull never --wait --wait-timeout 120 postgres
bash scripts/pg-collation-repair.sh "$COMPOSE_FILE"
docker compose -f "$COMPOSE_FILE" up -d --remove-orphans --pull never

# ─── Purge hebdomadaire du cache Docker (non bloquante) ─────────────────────
# Juste après le up : l'image courante est en service, donc protégée, et la
# purge passe même si le smoke /health échoue plus bas — sans quoi un disque
# plein ne serait jamais soulagé. Le témoin vit dans .git/ : non versionné,
# jamais en conflit avec un pull, et conservé d'un déploiement à l'autre.
bash scripts/docker-cache-prune.sh ".git/dev-deploy-last-prune" 7 || true

echo
echo "✓ Stack lancée. Services :"
docker compose -f "$COMPOSE_FILE" ps
echo
echo "Logs en direct :"
echo "  docker compose -f ${COMPOSE_FILE} logs -f backend"
echo

# ─── Contrôle collecte logs (non bloquant) ──────────────────────────────────
# Le collecteur Alloy pousse SILENCIEUSEMENT vers un LOKI_URL périmé (le sync
# .env ne réécrit jamais une clé existante) : une adresse Loki obsolète a déjà
# coûté une semaine de logs perdus sans le moindre signal. On teste ici la
# joignabilité de l'endpoint /ready dérivé de LOKI_URL et on ALERTE si KO —
# jamais d'échec du déploiement.
LOKI_URL_VAL="$(read_env_var LOKI_URL)"
if [ -n "$LOKI_URL_VAL" ]; then
  LOKI_READY="${LOKI_URL_VAL%/loki/api/v1/push}/ready"
  if curl -sf -m 5 "$LOKI_READY" >/dev/null 2>&1; then
    echo "✓ Loki joignable ($LOKI_READY) — collecte des logs active."
  else
    echo "⚠  Loki INJOIGNABLE depuis ce host : $LOKI_READY" >&2
    echo "   Les logs ne remonteront PAS. Vérifier LOKI_URL dans .env puis :" >&2
    echo "     docker compose -f ${COMPOSE_FILE} up -d alloy" >&2
  fi
else
  echo "ℹ  LOKI_URL non défini — collecteur Alloy inactif (pas de logs centralisés)."
fi
echo

# ─── Contrôle collecte métriques (non bloquant) ─────────────────────────────
# Même piège que pour Loki : un METRICS_URL périmé fait pousser Alloy dans le
# vide sans signal. On teste /-/ready sur l'endpoint remote-write dérivé.
METRICS_URL_VAL="$(read_env_var METRICS_URL)"
if [ -n "$METRICS_URL_VAL" ]; then
  METRICS_READY="${METRICS_URL_VAL%/api/v1/write}/-/ready"
  if curl -sf -m 5 "$METRICS_READY" >/dev/null 2>&1; then
    echo "✓ Backend métriques joignable ($METRICS_READY) — CPU/mémoire/disque collectés."
  else
    echo "⚠  Backend métriques INJOIGNABLE depuis ce host : $METRICS_READY" >&2
    echo "   CPU/mémoire/disque ne seront PAS historisés. Vérifier METRICS_URL" >&2
    echo "   dans .env puis :" >&2
    echo "     docker compose -f ${COMPOSE_FILE} up -d alloy" >&2
  fi
else
  echo "ℹ  METRICS_URL non défini — pas d'historisation CPU/mémoire/disque."
fi
echo

# ─── Affichage final : URL d'accès ──────────────────────────────────────────
# Pour le smoke (URLs affichées à l'admin local), on utilise TOUJOURS l'IP
# détectée localement (route par défaut, quel que soit le nom de
# l'interface) — pas RAG_PUBLIC_URL, qui peut contenir une valeur héritée
# non pertinente en dev (ex: `http://localhost` par défaut dans
# .env.example, ou une URL Cloudflare configurée pour la prod). Les URLs
# doivent être copiables tel quel depuis le poste de dev.
IP="$(detect_eth0_ip)"
if [ -z "$IP" ]; then
  echo "✗ Impossible de détecter une IPv4 (ni route par défaut, ni interface eth0)." >&2
  echo "  Le smoke ne peut pas afficher d'URL utilisable. Adapter detect_eth0_ip si besoin." >&2
  exit 1
fi
# Le port n'apparaît dans l'URL que s'il diffère du 80 (cf. étape 4b).
if [ "$RAG_HTTP_PORT" = "80" ]; then
  APP_URL="http://${IP}"
else
  APP_URL="http://${IP}:${RAG_HTTP_PORT}"
fi

# ─── Smoke /health : on attend que le backend réponde ─────────────────────
# Timeout 60s (12 × 5s). Le boot inclut : pool DB + migrations idempotentes
# + resolver. En cas d'échec on remonte un exit code non-zero pour que les
# scripts d'orchestration (ex : CI) puissent déclencher une alerte.
# Le smoke tape directement le backend sur eth0:8000 (bypass Caddy) pour
# isoler un éventuel souci de proxy d'un souci backend.

echo "Smoke /health (timeout 60s)..."
SMOKE_OK=0
for _ in $(seq 1 12); do
  if curl -sf -m 3 "http://${IP}:8000/health" >/dev/null 2>&1; then
    SMOKE_OK=1
    break
  fi
  sleep 5
done

if [ "$SMOKE_OK" = "1" ]; then
  VERSION_JSON="$(curl -sf -m 3 "http://${IP}:8000/version" 2>/dev/null || echo '{}')"
  cat <<EOF
═════════════════════════════════════════════════════════════════
  ✓ /health     ${APP_URL}/health → ok
  ✓ /version    ${VERSION_JSON}

  Endpoints exposés (cf. docker compose ps) :
  → IHM (frontend)   : ${APP_URL}/ui/
  → API admin        : ${APP_URL}/api/admin/  (auth Bearer ${PROJECT_NAME_UPPER}_MASTER_KEY)
  → API MCP          : ${APP_URL}/mcp         (auth Bearer api_key workspace)
  → Backend direct   : http://${IP}:8000/     (bypass Caddy, debug)
  → pgweb (DB UI)    : http://${IP}:8081/
  → Postgres CLI     : psql postgresql://rag:<POSTGRES_PASSWORD>@${IP}:5432/rag_config
EOF
echo "  → Compte admin     : créer via ${APP_URL}/ui/login (wizard premier accès)"
cat <<EOF
═════════════════════════════════════════════════════════════════
EOF
else
  cat >&2 <<EOF
═════════════════════════════════════════════════════════════════
  ✗ /health n'a pas répondu en 60s — vérifier les logs :
      docker compose -f ${COMPOSE_FILE} logs --tail=80 backend
═════════════════════════════════════════════════════════════════
EOF
  exit 1
fi
