#!/usr/bin/env bash
# Real-kernel checks for disposable GitHub-hosted Ubuntu runners. No test backend.
set -Eeuo pipefail

if [[ "${GITHUB_ACTIONS:-}" != true || -z "${RUNNER_TEMP:-}" ]]; then
    echo "This harness is for a disposable GitHub Actions runner. Use verify_wsl.py locally." >&2
    exit 2
fi

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
diagnostics="$RUNNER_TEMP/devqueue-systemd-diagnostics"
mkdir -p -- "$diagnostics"
exec > >(tee -a "$diagnostics/ci.log") 2>&1

runner_uid="$(id -u)"
python_bin="$(command -v python)"
work_dir="$(mktemp -d "$RUNNER_TEMP/devqueue-ci.XXXXXXXX")"
state_dir="$work_dir/state"
checks_dir="$work_dir/checks"
devq="$work_dir/install/bin/devq"
harness_unit="devqueue-ci-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}.service"
owned_service=0
owned_harness=0
user_manager_ready=0
mkdir -p -- "$checks_dir"

collect_diagnostics() {
    if [[ "$user_manager_ready" == 1 ]]; then
        "$devq" --state-dir "$state_dir" status --json > "$diagnostics/status.json" 2>&1 || true
        journalctl --user --unit=devqueue.service --no-pager --lines=250 \
            > "$diagnostics/devqueue-journal.txt" 2>&1 || true
        systemctl --user show devqueue.service "$harness_unit" \
            --property=ActiveState,SubState,Result,ExecMainStatus,ControlGroup \
            > "$diagnostics/units.txt" 2>&1 || true
        for slice in devqueue-common.slice devqueue-heavy.slice; do
            group="$(systemctl --user show --property=ControlGroup --value -- "$slice" 2>/dev/null)"
            if [[ -n "$group" && "$group" == /* && "$group" != *..* ]]; then
                for metric in cpu.max cpu.stat memory.max memory.high memory.current cgroup.events; do
                    if [[ -r "/sys/fs/cgroup$group/$metric" ]]; then
                        { printf '%s: ' "$metric"; cat -- "/sys/fs/cgroup$group/$metric"; } \
                            >> "$diagnostics/$slice.txt"
                    fi
                done
            fi
        done
    fi
    # Never copy the queue database: submitted environments may contain CI credentials.
    for report in enforcement.json owned-units.txt; do
        if [[ -f "$checks_dir/$report" ]]; then
            cp -- "$checks_dir/$report" "$diagnostics/$report"
        fi
    done
    for session in a b; do
        for report in cli.log common.json started.json finished.json; do
            if [[ -f "$checks_dir/$session/$report" ]]; then
                cp -- "$checks_dir/$session/$report" "$diagnostics/$session-$report"
            fi
        done
    done
    if [[ -d "$checks_dir/auto" ]]; then
        mkdir -p -- "$diagnostics/auto"
        for report in auto-report.json enable.log disable.log existing.bashrc; do
            if [[ -f "$checks_dir/auto/$report" ]]; then
                cp -- "$checks_dir/auto/$report" "$diagnostics/auto/$report"
            fi
        done
        for session in a b git-success git-failure disabled; do
            for report in shell.log common.json hook-common.json started.json finished.json nested.json nested-exit.json shell-exit.json; do
                if [[ -f "$checks_dir/auto/$session/$report" ]]; then
                    cp -- "$checks_dir/auto/$session/$report" "$diagnostics/auto/$session-$report"
                fi
            done
        done
    fi
}

cleanup() {
    result=$?
    trap - EXIT INT TERM
    set +e
    collect_diagnostics
    [[ -z "${owned_config:-}" ]] || rm -f -- "$owned_config"
    if [[ "$owned_service" == 1 && -x "$devq" ]]; then
        "$devq" --state-dir "$state_dir" service-uninstall
        if [[ $? != 0 && "$result" == 0 ]]; then result=1; fi
    fi
    if [[ -f "$checks_dir/owned-units.txt" ]]; then
        while IFS= read -r unit; do
            if [[ "$unit" =~ ^devqueue-(job|session)-[a-f0-9]{32}\.scope$ ]]; then
                load_state="$(systemctl --user show --property=LoadState --value -- "$unit" 2>/dev/null)"
                if [[ -n "$load_state" && "$load_state" != not-found ]]; then
                    systemctl --user stop -- "$unit"
                    if [[ $? != 0 && "$result" == 0 ]]; then result=1; fi
                fi
            fi
        done < "$checks_dir/owned-units.txt"
    fi
    if [[ "$owned_harness" == 1 ]]; then
        load_state="$(systemctl --user show --property=LoadState --value -- "$harness_unit" 2>/dev/null)"
        if [[ -n "$load_state" && "$load_state" != not-found ]]; then
            systemctl --user stop -- "$harness_unit"
            if [[ $? != 0 && "$result" == 0 ]]; then result=1; fi
        fi
    fi
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

[[ -d /run/systemd/system ]] || { echo "PID 1 must be systemd." >&2; exit 1; }
[[ -f /sys/fs/cgroup/cgroup.controllers ]] || { echo "cgroup v2 is required." >&2; exit 1; }
{
    uname -a
    systemctl --version
    cat /sys/fs/cgroup/cgroup.controllers
} > "$diagnostics/platform.txt"

# Starting this one instance also starts its user-runtime-dir@ dependency.
# Keep the runner UID and existing user-manager policy; do not enable lingering,
# replace its delegation settings, or disable unrelated services.
if ! systemctl is-active --quiet "user@$runner_uid.service"; then
    sudo -n systemctl start "user@$runner_uid.service"
fi
export XDG_RUNTIME_DIR="/run/user/$runner_uid"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
systemctl --user show --property=ControlGroup --value -- -.slice
user_manager_ready=1

existing_service="$(systemctl --user show --property=LoadState --value -- devqueue.service || true)"
if [[ "$existing_service" != not-found ]]; then
    echo "Refusing to replace an existing devqueue.service on the runner." >&2
    exit 1
fi
owned_service=1
# The acceptance flows below assert strictly sequential heavy jobs, so pin the
# daemon to one slot here; the default of two is covered by unit tests.
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/devqueue"
if [[ ! -e "$config_dir/config.json" ]]; then
    mkdir -p "$config_dir"
    printf '{"max_heavy_jobs": 1}\n' > "$config_dir/config.json"
    owned_config="$config_dir/config.json"
fi
# Exercise the actual deployment path, including its doctor, user service,
# readiness check, and verify_wsl.py kernel checks. A repeat setup must reuse
# the idle deployment without restarting the daemon.
"$python_bin" "$project_dir/scripts/setup_wsl.py" --prefix "$work_dir/install" \
    --state-dir "$state_dir" --wait-seconds 30 --no-auto | tee "$diagnostics/setup-first.txt"
"$devq" --state-dir "$state_dir" doctor | tee "$diagnostics/doctor.json"
"$devq" --state-dir "$state_dir" status --json > "$diagnostics/startup-status.json"
first_pid="$(systemctl --user show --property=MainPID --value -- devqueue.service)"
[[ "$first_pid" =~ ^[1-9][0-9]*$ ]] || { echo "The service has no main PID." >&2; exit 1; }
"$python_bin" "$project_dir/scripts/setup_wsl.py" --prefix "$work_dir/install" \
    --state-dir "$state_dir" --wait-seconds 30 --no-auto | tee "$diagnostics/setup-repeat.txt"
repeat_pid="$(systemctl --user show --property=MainPID --value -- devqueue.service)"
[[ "$repeat_pid" == "$first_pid" ]] || { echo "Repeat setup restarted the daemon." >&2; exit 1; }
printf 'First setup PID: %s\nRepeat setup PID: %s\n' "$first_pid" "$repeat_pid" \
    > "$diagnostics/setup-idempotence.txt"

# A transient service places the harness under the user's delegated cgroup root.
# Its common-session children can then be moved into sibling user scopes without
# granting the test additional privileges or moving the Actions runner itself.
owned_harness=1
systemd-run --user --quiet --wait --pipe --collect --unit="$harness_unit" \
    --property=Type=exec --property=RuntimeMaxSec=180 \
    --working-directory="$project_dir" \
    --setenv="XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR" \
    --setenv="DBUS_SESSION_BUS_ADDRESS=$DBUS_SESSION_BUS_ADDRESS" \
    -- "$python_bin" "$project_dir/scripts/verify_systemd.py" \
    --devq "$devq" --state-dir "$state_dir" --work-dir "$checks_dir"

# Exercise actual Bash startup and ordinary tool commands directly from the
# caller, with a private rc file/config. The runner's real .bashrc is untouched.
timeout --signal=TERM --kill-after=10 180 \
    "$python_bin" "$project_dir/scripts/verify_auto.py" \
    --devq "$devq" --state-dir "$state_dir" --work-dir "$checks_dir/auto"

echo "Real systemd/cgroup and automatic-routing checks passed; no fallback backend or skipped checks."
