#!/usr/bin/env bash
# Trae a este fork los cambios de upstream entre la base actual y un tag nuevo de rustdesk/rustdesk.
# Uso: insist/sync-upstream.sh <tag-nuevo>      (ej. insist/sync-upstream.sh 1.5.4)
# Deja el resultado en la rama sync/<tag> sin hacer commit. No hace push.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
NEW="${1:?uso: insist/sync-upstream.sh <tag-nuevo>}"
# shellcheck disable=SC1091
. insist/UPSTREAM_BASE
UPSTREAM_URL="${UPSTREAM_URL:-https://github.com/rustdesk/rustdesk}"
HBB_URL="${HBB_URL:-https://github.com/rustdesk/hbb_common}"
MOVED="ci flutter-ci fdroid flutter-nightly flutter-tag update-webpki-roots playground clear-cache pr-evidence-check"

git diff --quiet && git diff --cached --quiet || { echo "Hay cambios sin commit; guárdalos antes."; exit 1; }
[ "$NEW" != "$RUSTDESK_TAG" ] || { echo "La base ya es $NEW."; exit 0; }

echo "== Descargando upstream $RUSTDESK_TAG y $NEW"
git fetch -q --depth 1 "$UPSTREAM_URL" "refs/tags/$RUSTDESK_TAG:refs/insist/old" "refs/tags/$NEW:refs/insist/new"
OLD_C=$(git rev-parse refs/insist/old^{commit}); NEW_C=$(git rev-parse refs/insist/new^{commit})
[ "$OLD_C" = "$RUSTDESK_COMMIT" ] || { echo "El tag $RUSTDESK_TAG ya no apunta a $RUSTDESK_COMMIT (ahora $OLD_C). Revisar a mano."; exit 1; }
NEW_HBB=$(git ls-tree "$NEW_C" libs/hbb_common | awk '{print $3}')
git checkout -q -b "sync/$NEW"

EXCLUDES=(':(exclude)libs/hbb_common' ':(exclude).gitmodules')
for f in $MOVED; do EXCLUDES+=(":(exclude).github/workflows/$f.yml"); done
TMP=$(mktemp -d)
git diff --binary --full-index "$OLD_C" "$NEW_C" -- . "${EXCLUDES[@]}" > "$TMP/main.patch"
STATUS=0
echo "== Aplicando cambios del repo principal ($(grep -c '^diff --git' "$TMP/main.patch" || true) archivos)"
[ -s "$TMP/main.patch" ] && { git apply --3way --index "$TMP/main.patch" || STATUS=1; }

if [ "$NEW_HBB" != "$HBB_COMMON_COMMIT" ]; then
  echo "== Aplicando cambios de hbb_common ($HBB_COMMON_COMMIT -> $NEW_HBB)"
  git fetch -q --depth 1 "$HBB_URL" "$HBB_COMMON_COMMIT" && OLD_H=$(git rev-parse FETCH_HEAD)
  git fetch -q --depth 1 "$HBB_URL" "$NEW_HBB" && NEW_H=$(git rev-parse FETCH_HEAD)
  git diff --binary --full-index "$OLD_H" "$NEW_H" > "$TMP/hbb.patch"
  [ -s "$TMP/hbb.patch" ] && { git apply --3way --index --directory=libs/hbb_common "$TMP/hbb.patch" || STATUS=1; }
  echo "hbb_common vendored from $HBB_URL @ $NEW_HBB" > libs/hbb_common/UPSTREAM.txt
fi

# Los workflows automáticos de upstream se guardan desactivados, sin modificar.
for f in $MOVED; do
  if git cat-file -e "$NEW_C:.github/workflows/$f.yml" 2>/dev/null; then
    git show "$NEW_C:.github/workflows/$f.yml" > ".github/workflows-upstream/$f.yml"
  fi
done

cat > insist/UPSTREAM_BASE <<BASE
# Base de upstream sobre la que está aplicado el fork. Lo actualiza insist/sync-upstream.sh.
RUSTDESK_TAG=$NEW
RUSTDESK_COMMIT=$NEW_C
HBB_COMMON_COMMIT=$NEW_HBB
BASE
git add -A insist libs/hbb_common/UPSTREAM.txt .github/workflows-upstream
git update-ref -d refs/insist/old; git update-ref -d refs/insist/new; rm -rf "$TMP"

echo
if [ "$STATUS" -ne 0 ] || [ -n "$(git diff --name-only --diff-filter=U)" ]; then
  echo "CONFLICTOS en:"; git diff --name-only --diff-filter=U | sed 's/^/  /'
  echo "Resuélvelos conservando los cambios de Insist (ver INSIST.md) y ejecuta: python3 insist/check_patches.py"
  echo "Si el conflicto está en un archivo que gestiona apply.py (lista en INSIST.md, sección Marcas), quédate con el lado de upstream y ejecuta: python3 insist/branding/apply.py insist"
  exit 2
fi
python3 insist/check_patches.py
echo "Listo en la rama sync/$NEW (sin commit). Revisa 'git diff --cached --stat', haz commit y compila."
