#!/usr/bin/env bash
# Chaîne qualité du module calculatrice : tests + couverture, analyse statique,
# sécurité du code, dépendances vulnérables, scan Trivy (fichiers et image Docker).
# Usage :  ./scan.sh            (depuis le dossier calculatrice)
# Rapports écrits dans reports/.
set -uo pipefail
cd "$(dirname "$0")" || exit 1

TRIVY_IMAGE="aquasec/trivy:0.75.0"
REPORTS="reports"
mkdir -p "$REPORTS"
failures=()

step() { printf '\n========== %s ==========\n' "$1"; }

if [ ! -f app/main.py ]; then
  echo "app/main.py introuvable : générer d'abord le module avec Opencode (voir PROMPTS.md)." >&2
  exit 1
fi

step "Environnement Python"
[ -d .venv ] || python3 -m venv .venv
# shellcheck disable=SC1091
. .venv/bin/activate
pip install -q --upgrade pip
if [ -f requirements.txt ]; then
  pip install -q -r requirements.txt
fi
pip install -q pytest pytest-cov httpx ruff bandit pip-audit

step "1/5 Tests unitaires et couverture (pytest)"
python -m pytest --cov=app --cov-report=term-missing \
  --cov-report=html:"$REPORTS/coverage" --junitxml="$REPORTS/pytest.xml" \
  || failures+=("pytest")

step "2/5 Analyse statique (ruff)"
ruff check app tests --output-format=concise | tee "$REPORTS/ruff.txt"
[ "${PIPESTATUS[0]}" -eq 0 ] || failures+=("ruff")

step "3/5 Sécurité du code (bandit)"
bandit -r app -f html -o "$REPORTS/bandit.html" -q || true
bandit -q -r app || failures+=("bandit")

step "4/5 Dépendances vulnérables (pip-audit)"
if [ -f requirements.txt ]; then
  pip-audit -r requirements.txt | tee "$REPORTS/pip-audit.txt"
  [ "${PIPESTATUS[0]}" -eq 0 ] || failures+=("pip-audit")
else
  echo "requirements.txt absent : étape ignorée"
fi

step "5/5 Trivy : vulnérabilités, secrets et mauvaises configurations"
if docker info >/dev/null 2>&1; then
  docker run --rm -v "$PWD":/src:ro -v trivy-cache:/root/.cache/ "$TRIVY_IMAGE" \
    fs --scanners vuln,secret,misconfig --skip-dirs '**/.venv' --skip-dirs '**/reports' \
    --exit-code 1 /src | tee "$REPORTS/trivy-fs.txt"
  [ "${PIPESTATUS[0]}" -eq 0 ] || failures+=("trivy-fs")

  if [ -f Dockerfile ]; then
    echo ">> Construction de l'image calculatrice:scan"
    if docker build -q -t calculatrice:scan .; then
      docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v trivy-cache:/root/.cache/ \
        "$TRIVY_IMAGE" image --severity HIGH,CRITICAL --exit-code 1 calculatrice:scan \
        | tee "$REPORTS/trivy-image.txt"
      [ "${PIPESTATUS[0]}" -eq 0 ] || failures+=("trivy-image")
    else
      failures+=("docker-build")
    fi
  else
    echo "Pas de Dockerfile : scan d'image ignoré"
  fi
else
  echo "Docker indisponible (absent, arrêté ou droits manquants) : étape Trivy ignorée"
fi

step "Bilan"
echo "Rapports : $REPORTS/ (coverage/index.html, bandit.html, ruff.txt, pip-audit.txt, trivy-*.txt)"
if [ ${#failures[@]} -eq 0 ]; then
  echo "Aucun problème bloquant."
else
  echo "Étapes à corriger : ${failures[*]}"
  exit 1
fi
