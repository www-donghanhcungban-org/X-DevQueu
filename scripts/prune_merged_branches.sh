#!/usr/bin/env bash
# Xóa nhánh đã merge (squash) khỏi remote và máy cục bộ.
#
# Dùng: bash scripts/prune_merged_branches.sh [--apply] [--remote TÊN]
# Mặc định chỉ liệt kê (dry-run). Thêm --apply mới xóa thật.
#
# An toàn:
#  - Chỉ xét nhánh có PR đã MERGED. `git branch --merged` không dùng được vì squash merge không để lại tổ tiên chung.
#  - Chỉ xóa khi đầu nhánh trùng đúng SHA đã merge. Nếu nhánh có commit mới sau lúc merge thì giữ lại và báo.
#  - Không bao giờ xóa nhánh mặc định, nhánh đang checkout, hoặc nhánh còn PR mở.
set -uo pipefail
CDPATH='' cd -- "$(dirname "$0")/.." || exit 1

GH="${GH:-gh}"
remote=origin
apply=0
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) apply=1 ;;
    --remote) shift; remote="${1:?--remote cần tên remote}" ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "Tham số lạ: $1" >&2; exit 2 ;;
  esac
  shift
done

default_branch="$("$GH" repo view --json defaultBranchRef --jq .defaultBranchRef.name)" || exit 1
[ -n "$default_branch" ] || { echo "Không xác định được nhánh mặc định." >&2; exit 1; }
current="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || true)"

merged="$("$GH" pr list --state merged --limit 300 --json headRefName,headRefOid \
  --jq '.[] | [.headRefName, .headRefOid] | @tsv')" || exit 1

deleted=0 kept=0
act() {  # act <mô tả> <lệnh...>
  local label="$1"; shift
  if [ "$apply" = 1 ]; then
    if "$@" >/dev/null 2>&1; then echo "đã xóa  $label"; deleted=$((deleted + 1))
    else echo "LỖI    $label" >&2; kept=$((kept + 1)); fi
  else
    echo "sẽ xóa  $label"; deleted=$((deleted + 1))
  fi
}

while IFS=$'\t' read -r branch merged_sha; do
  [ -n "$branch" ] || continue
  [ "$branch" = "$default_branch" ] && continue
  [ "$branch" = "$current" ] && { echo "giữ     $branch (đang checkout)"; kept=$((kept + 1)); continue; }
  if [ -n "$("$GH" pr list --state open --head "$branch" --json number --jq '.[].number')" ]; then
    echo "giữ     $branch (còn PR mở)"; kept=$((kept + 1)); continue
  fi

  remote_sha="$(git ls-remote --heads "$remote" "refs/heads/$branch" | cut -f1)"
  if [ -n "$remote_sha" ]; then
    if [ "$remote_sha" = "$merged_sha" ]; then act "$remote/$branch" git push "$remote" --delete "$branch"
    else echo "giữ     $remote/$branch (có commit sau khi merge)"; kept=$((kept + 1)); fi
  fi

  local_sha="$(git rev-parse --verify --quiet "refs/heads/$branch" || true)"
  if [ -n "$local_sha" ]; then
    if [ "$local_sha" = "$merged_sha" ]; then act "$branch (cục bộ)" git branch -D "$branch"
    else echo "giữ     $branch (cục bộ, có commit sau khi merge)"; kept=$((kept + 1)); fi
  fi
done <<< "$merged"

git remote prune "$remote" >/dev/null 2>&1 || true
if [ "$apply" = 1 ]; then echo "Xong: xóa $deleted, giữ $kept."
else echo "Dry-run: $deleted mục sẽ xóa, $kept giữ. Chạy lại với --apply để xóa thật."; fi
