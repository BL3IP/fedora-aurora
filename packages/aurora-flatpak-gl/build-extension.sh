#!/bin/bash
# build-extension.sh BRANCH REPO [WORKDIR]
#
# Builds org.freedesktop.Platform.GL.aurora//BRANCH for aarch64 from the Mesa
# commit pinned for mesa-aurora in sources.json and exports it to the local
# OSTree repository REPO. Needs flatpak and flatpak-builder, and the aarch64
# org.freedesktop.Sdk//BRANCH plus org.freedesktop.Sdk.Extension.llvm22//BRANCH
# installed for the user. On an x86_64 host, qemu-user binfmt runs the build.
#
# The extension is exported with ExtensionOf priority 10, above GL.default.
# Flatpak lists GL drivers in priority order, and the first driver to provide a
# merged file name (aurora_icd.aarch64.json, or asahi_icd.aarch64.json before
# Mesa's rename, 50_mesa.json, asahi_dri.so, ...)
# keeps it, so with both drivers enabled the Aurora files are the ones apps see.
set -euo pipefail
branch=${1:?runtime branch, e.g. 25.08}
repo=${2:?OSTree repository path}
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root=$(cd -- "$here/../.." && pwd)
work=${3:-$PWD/gl-aurora-$branch}
read -r commit sha256 libva_commit libva_sha256 < <(python3 - "$root/sources.json" <<'PY'
import json, sys
sources = json.load(open(sys.argv[1]))
m = sources['mesa-aurora']
v = sources['libva-v4l2-request-avd']
print(m['commit'], m['sha256'], v['commit'], v['sha256'])
PY
)
commit=${AURORA_MESA_COMMIT:-$commit}
sha256=${AURORA_MESA_SHA256:-$sha256}
libva_commit=${AURORA_LIBVA_COMMIT:-$libva_commit}
libva_sha256=${AURORA_LIBVA_SHA256:-$libva_sha256}
mkdir -p "$work"
manifest=$work/org.freedesktop.Platform.GL.aurora.yml
sed -e "s/@BRANCH@/$branch/g" -e "s/@COMMIT@/$commit/g" -e "s/@SHA256@/$sha256/g" \
  -e "s/@LIBVA_COMMIT@/$libva_commit/g" -e "s/@LIBVA_SHA256@/$libva_sha256/g" \
  "$here/org.freedesktop.Platform.GL.aurora.yml.in" > "$manifest"
flatpak-builder --arch=aarch64 --disable-rofiles-fuse --force-clean \
  --state-dir="$work/state" "$work/build" "$manifest"
# The F45 candidate uses Mesa's DRIL loader names. Preserve Aurora's
# compatibility entry point as an in-payload alias to that same Asahi loader.
if [[ ${AURORA_FEDORA_RELEASE:-44} == 45 ]]; then
  dri_payload=$work/build/files/lib/dri
  if [[ ! -e $dri_payload/aurora_dri.so ]]; then
    test -f "$dri_payload/asahi_dri.so"
    ln -s asahi_dri.so "$dri_payload/aurora_dri.so"
  fi
fi
python3 - "$work/build/metadata" <<'PY'
import sys
path = sys.argv[1]
text = open(path).read()
if '[ExtensionOf]' not in text:
    raise SystemExit('metadata has no [ExtensionOf] group')
lines = [l for l in text.splitlines() if not l.startswith('priority=')]
out = []
for l in lines:
    out.append(l)
    if l == '[ExtensionOf]':
        out.append('priority=10')
open(path, 'w').write('\n'.join(out) + '\n')
PY
# Extension builds install into files/, even though the ref is a runtime.
# Validate actual libraries before export, and validate the committed tree too.
echo "$commit" > "$work/build/files/.aurora-mesa-commit"
python3 "$here/validate-repo.py" --payload "$work/build/files" "$commit"
flatpak build-export --runtime --files=files --arch=aarch64 \
  --subject="Aurora Mesa $commit for $branch" "$repo" "$work/build" "$branch"
flatpak build-update-repo "$repo"
# aurora-flatpak-gl.spec checks these against its Mesa commit.
echo "$commit" > "$repo/aurora-mesa-commit.$branch"
python3 "$here/validate-repo.py" "$repo" "$commit" "$branch"
echo "exported org.freedesktop.Platform.GL.aurora/aarch64/$branch from $commit"
