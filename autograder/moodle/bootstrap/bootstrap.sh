#!/bin/bash
# One-shot init: fetches Moodle + CodeRunner + the adaptive behaviour plugin
# it depends on, runs the CLI installer, and points qtype_coderunner at our
# Jobe container. Idempotent -- safe to re-run (e.g. after `docker compose up`
# on an existing volume), each step checks whether its target already exists.
#
# Adapted from the manual steps in trampgeek/docker_moodle_coderunner's
# README (https://github.com/trampgeek/docker_moodle_coderunner), automated
# so the stack comes up with `docker compose up` alone -- see
# docs/architecture.md section 2 for why CodeRunner + Jobe is
# the recommended integration layer.
set -euo pipefail

MOODLE_DIR=/var/www/html
MOODLE_BRANCH="${MOODLE_BRANCH:-MOODLE_405_STABLE}"
JOBE_HOST="${JOBE_HOST:-docker-moodle-jobe}"
WWWROOT="${WWWROOT:-http://localhost:8088}"
DB_HOST="${DB_HOST:-docker-moodle-db}"
DB_NAME="${DB_NAME:-moodle}"
DB_USER="${DB_USER:-moodledude}"
DB_PASS="${DB_PASS:-mysecretpassword}"
ADMIN_PASS="${ADMIN_PASS:-AdminPass123!}"
CODERUNNER_PATCH_DIR="${CODERUNNER_PATCH_DIR:-/coderunner-patches}"
CODERUNNER_REVISION="$(tr -d '\r\n' < "${CODERUNNER_PATCH_DIR}/coderunner-revision")"

echo "[bootstrap] waiting for database at ${DB_HOST}..."
for i in $(seq 1 60); do
  if php -r "new PDO('mysql:host=${DB_HOST};dbname=${DB_NAME}', '${DB_USER}', '${DB_PASS}');" 2>/dev/null; then
    echo "[bootstrap] database is reachable"
    break
  fi
  sleep 2
  if [ "$i" -eq 60 ]; then
    echo "[bootstrap] ERROR: database never became reachable" >&2
    exit 1
  fi
done

if [ ! -f "${MOODLE_DIR}/version.php" ]; then
  echo "[bootstrap] cloning Moodle (${MOODLE_BRANCH})..."
  git clone --depth 1 --branch "${MOODLE_BRANCH}" https://github.com/moodle/moodle.git /tmp/moodle-src
  cp -a /tmp/moodle-src/. "${MOODLE_DIR}/"
  rm -rf /tmp/moodle-src
else
  echo "[bootstrap] Moodle source already present, skipping clone"
fi

if [ ! -d "${MOODLE_DIR}/question/type/coderunner" ]; then
  echo "[bootstrap] cloning qtype_coderunner..."
  plugin_dir="${MOODLE_DIR}/question/type/coderunner"
  git init "${plugin_dir}"
  git -C "${plugin_dir}" remote add origin https://github.com/trampgeek/moodle-qtype_coderunner.git
  git -C "${plugin_dir}" fetch --depth 1 origin "${CODERUNNER_REVISION}"
  git -C "${plugin_dir}" checkout --detach FETCH_HEAD
fi

bash "${CODERUNNER_PATCH_DIR}/apply.sh" "${MOODLE_DIR}/question/type/coderunner"

if [ ! -d "${MOODLE_DIR}/question/behaviour/adaptive_adapted_for_coderunner" ]; then
  echo "[bootstrap] cloning qbehaviour_adaptive_adapted_for_coderunner..."
  git clone --depth 1 https://github.com/trampgeek/moodle-qbehaviour_adaptive_adapted_for_coderunner.git \
    "${MOODLE_DIR}/question/behaviour/adaptive_adapted_for_coderunner"
fi

mkdir -p /var/www/moodledata
chown -R www-data:www-data "${MOODLE_DIR}" /var/www/moodledata
chmod -R 0777 /var/www/moodledata

cd "${MOODLE_DIR}"

if [ ! -f "${MOODLE_DIR}/config.php" ]; then
  echo "[bootstrap] running Moodle CLI installer..."
  php admin/cli/install.php \
    --non-interactive \
    --lang=en \
    --chmod=2777 \
    --wwwroot="${WWWROOT}" \
    --dataroot=/var/www/moodledata \
    --dbtype=mariadb \
    --dbhost="${DB_HOST}" \
    --dbname="${DB_NAME}" \
    --dbuser="${DB_USER}" \
    --dbpass="${DB_PASS}" \
    --fullname="RISC-V grader development" \
    --shortname="RISCVDEV" \
    --adminuser=admin \
    --adminpass="${ADMIN_PASS}" \
    --adminemail=admin@example.invalid \
    --agree-license
else
  echo "[bootstrap] config.php already present; running upgrade instead (picks up any new plugins)"
  php admin/cli/upgrade.php --non-interactive
fi

# install.php writes config.php (and moodledata/cache files) as whatever
# user this container runs as (root), often with restrictive permissions
# (config.php in particular tends to end up 0600) -- so docker-moodle-app's
# php-fpm workers, which run as www-data, can't read it without this.
chown -R www-data:www-data "${MOODLE_DIR}" /var/www/moodledata
chmod 0644 "${MOODLE_DIR}/config.php"

echo "[bootstrap] pointing qtype_coderunner at Jobe host '${JOBE_HOST}'..."
php admin/cli/cfg.php --component=qtype_coderunner --name=jobe_host --set="${JOBE_HOST}"

echo "[bootstrap] clearing curl security blocklist (Jobe is on a private docker network)..."
php admin/cli/cfg.php --name=curlsecurityblockedhosts --set=""

echo "[bootstrap] done."
