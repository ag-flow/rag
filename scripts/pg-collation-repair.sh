#!/usr/bin/env bash
#
# pg-collation-repair.sh — réaligne les bases Postgres sur les règles de tri du
# système de l'image. Appelé par dev-deploy.sh et deploy/prod/deploy.sh.
#
# Usage : scripts/pg-collation-repair.sh <fichier_compose>
#   Préalable : service `postgres` démarré et sain, backend ARRÊTÉ (REINDEX
#   verrouille les tables, et une écriture concurrente passerait par un index
#   encore faux).
#
# Quand l'image Postgres change de version de glibc, l'ordre de tri des textes
# change : Postgres refuse alors tout CREATE DATABASE (template1 périmée), et les
# index de texte existants peuvent rater des lignes ou laisser passer des
# doublons. Un REFRESH COLLATION VERSION seul ferait taire l'erreur en gardant
# ces index faux : on reconstruit donc d'abord, on enregistre la version ensuite.
#
# Idempotent : une base n'est marquée à jour qu'après la reconstruction réussie
# de ses index. Sort en erreur à la première base qui échoue ; relancer reprend
# à cette base.

set -euo pipefail

COMPOSE_FILE="${1:?usage: $0 <fichier_compose>}"

# Lit TOUJOURS son SQL sur stdin : sans redirection, `exec -T` avalerait la suite
# d'un script appelant lancé par `curl … | bash`.
run_psql() {
  # shellcheck disable=SC2016  # POSTGRES_USER est résolu DANS le conteneur.
  docker compose -f "$COMPOSE_FILE" exec -T postgres \
    sh -c 'exec psql -X -q -U "$POSTGRES_USER" -v ON_ERROR_STOP=1 "$@"' psql "$@"
}

# template0 est exclue d'office : elle n'accepte pas de connexion et ne porte pas
# de version. Une base en locale C n'en porte pas non plus (NULL).
list_stale_databases() {
  run_psql -At -d postgres <<'SQL'
SELECT datname FROM pg_database
WHERE datallowconn
  AND datcollversion <> pg_database_collation_actual_version(oid)
ORDER BY datname;
SQL
}

# Seulement les index qui trient du texte : REINDEX DATABASE reconstruirait aussi
# les index vectoriels, longs et insensibles aux règles de tri. 950 et 951 sont
# les collations "C" et "POSIX", dont l'ordre ne dépend pas du système.
repair_database() {
  local dbname="$1"
  run_psql -d "$dbname" -v dbname="$dbname" <<'SQL'
SELECT format('REINDEX INDEX %I.%I', n.nspname, c.relname)
FROM pg_index i
JOIN pg_class c ON c.oid = i.indexrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'i'
  AND EXISTS (
    SELECT 1 FROM unnest(i.indcollation::oid[]) AS coll
    WHERE coll NOT IN (0, 950, 951)
  )
ORDER BY 1
\gexec
ALTER DATABASE :"dbname" REFRESH COLLATION VERSION;
SQL
}

STALE_DATABASES="$(list_stale_databases)"
if [ -z "$STALE_DATABASES" ]; then
  echo "      ✓ Règles de tri Postgres : toutes les bases sont à jour."
  exit 0
fi

echo "      ⚠  Règles de tri Postgres changées : $(wc -l <<<"$STALE_DATABASES") base(s) à réaligner."
while IFS= read -r dbname; do
  if ! repair_database "$dbname"; then
    echo "✗ Base '${dbname}' : reconstruction des index de texte échouée (détail ci-dessus)." >&2
    echo "  Un message « could not create unique index » signale des doublons à dédoublonner." >&2
    echo "  Aucune donnée n'a été modifiée. Corriger la cause puis relancer le déploiement." >&2
    exit 1
  fi
  echo "        - ${dbname} : index de texte reconstruits"
done <<<"$STALE_DATABASES"
echo "      ✓ Règles de tri Postgres réalignées."
