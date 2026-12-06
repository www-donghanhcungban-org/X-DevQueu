#!/usr/bin/env bash
# Xóa nhánh đã merge (squash) khỏi remote và máy cục bộ.
#
# Dùng: bash scripts/prune_merged_branches.sh [--apply] [--remote TÊN]
# Mặc định chỉ liệt kê (dry-run), không đổi ref nào. Thêm --apply mới xóa thật và chạy `git remote prune`.
#
# An toàn:
#  - Chỉ xét nhánh có PR đã MERGED. `git branch --merged` không dùng được vì squash merge không để lại tổ tiên chung.
#  - Chỉ xóa khi đầu nhánh trùng một SHA đã merge của nhánh đó. Nhánh có commit mới sau lúc merge thì giữ lại và báo.
#  - Không bao giờ xóa nhánh mặc định, nhánh đang checkout, nhánh còn PR mở (làm head, hoặc làm base của PR xếp chồng).
#  - Lệnh gh hoặc git ls-remote lỗi thì giữ nhánh và báo. Có bước lỗi thì thoát mã 1.
set -uo pipefail

GH="${GH:-gh}"
LIMIT=300
remote=origin
apply=0
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) apply=1 ;;
    --remote) shift; remote="${1:?--remote cần tên remote}" ;;
    -h|--help) awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"; exit 0 ;;
    *) echo "Tham số lạ: $1" >&2; exit 2 ;;
  esac
  shift
done
CDPATH='' cd -- "$(dirname "$0")/.." || exit 1

# Hỏi gh đúng repo của remote đã chọn (dạng HOST/OWNER/REPO); URL lạ thì để gh tự chọn.
url="$(git remote get-url "$remote" 2>/dev/null)" || { echo "Không có remote '$remote'." >&2; exit 1; }
view_args=() pr_args=()
if [[ "$url" =~ ^(https://|ssh://)?([^@/]+@)?([A-Za-z0-9][^/:]*)[:/]([^/]+)/([^/]+)$ ]]; then
  repo="${BASH_REMATCH[3]}/${BASH_REMATCH[4]}/${BASH_REMATCH[5]%.git}"
  view_args=("$repo") pr_args=(--repo "$repo")
fi

default_branch="$("$GH" repo view "${view_args[@]}" --json defaultBranchRef --jq .defaultBranchRef.name)" || exit 1
[ -n "$default_branch" ] || { echo "Không xác định được nhánh mặc định." >&2; exit 1; }
current="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || true)"

merged="$("$GH" pr list "${pr_args[@]}" --state merged --limit "$LIMIT" --json headRefName,headRefOid \
  --jq '.[] | [.headRefName, .headRefOid] | @tsv')" || exit 1
count="$(grep -c . <<< "$merged" || true)"
[ "$count" -lt "$LIMIT" ] || echo "CẢNH BÁO: gh trả đủ $LIMIT PR đã merge; PR cũ hơn chưa được xét." >&2

# Gom theo tên nhánh: một nhánh có nhiều PR đã merge chỉ xét một lần, với mọi SHA đã merge của nó.
declare -A shas=()
branches=()
while IFS=$'\t' read -r branch sha; do
  [ -n "$branch" ] || continue
  [ -n "${shas[$branch]+x}" ] || branches+=("$branch")
  shas[$branch]+=" $sha "
done <<< "$merged"

deleted=0 kept=0 errors=0
keep() { echo "giữ     $1"; kept=$((kept + 1)); }
fail() { echo "LỖI    $1" >&2; errors=$((errors + 1)); }
act() {  # act <mô tả> <lệnh...>
  local label="$1"; shift
  if [ "$apply" = 1 ]; then
    if "$@" >/dev/null 2>&1; then echo "đã xóa  $label"; deleted=$((deleted + 1))
    else fail "$label"; kept=$((kept + 1)); fi
  else
    echo "sẽ xóa  $label"; deleted=$((deleted + 1))
  fi
}

for branch in "${branches[@]}"; do
  [ "$branch" = "$default_branch" ] && continue
  [ "$branch" = "$current" ] && { keep "$branch (đang checkout)"; continue; }
  if ! open_head="$("$GH" pr list "${pr_args[@]}" --state open --head "$branch" --json number --jq '.[].number')" ||
     ! open_base="$("$GH" pr list "${pr_args[@]}" --state open --base "$branch" --json number --jq '.[].number')"; then
    fail "$branch (gh lỗi khi kiểm PR mở, giữ nhánh)"; kept=$((kept + 1)); continue
  fi
  [ -z "$open_head" ] || { keep "$branch (còn PR mở)"; continue; }
  [ -z "$open_base" ] || { keep "$branch (là base của PR mở)"; continue; }

  if ! remote_sha="$(git ls-remote --heads "$remote" "refs/heads/$branch" | cut -f1)"; then
    fail "$remote/$branch (git ls-remote lỗi, giữ nhánh)"; kept=$((kept + 1)); continue
  fi
  if [ -n "$remote_sha" ]; then
    if [[ "${shas[$branch]}" == *" $remote_sha "* ]]; then act "$remote/$branch" git push "$remote" --delete "$branch"
    else keep "$remote/$branch (có commit sau khi merge)"; fi
  fi

  local_sha="$(git rev-parse --verify --quiet "refs/heads/$branch" || true)"
  if [ -n "$local_sha" ]; then
    if [[ "${shas[$branch]}" == *" $local_sha "* ]]; then act "$branch (cục bộ)" git branch -D "$branch"
    else keep "$branch (cục bộ, có commit sau khi merge)"; fi
  fi
done

if [ "$apply" = 1 ]; then
  git remote prune "$remote" >/dev/null 2>&1 || fail "git remote prune $remote"
  echo "Xong: xóa $deleted, giữ $kept, lỗi $errors."
else
  echo "Dry-run: $deleted mục sẽ xóa, $kept giữ, lỗi $errors. Chạy lại với --apply để xóa thật."
fi
[ "$errors" = 0 ]
