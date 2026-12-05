#!/usr/bin/env python3
"""Báo tiến trình NGOÀI devqueue dùng nhiều CPU trong lúc một job devq chạy.

Dùng: python3 scripts/outside_monitor.py [SESSION [NGƯỠNG_%]]   (mặc định xt-gate, 30)

Mỗi 10 giây đo CPU thật (delta utime+stime trong /proc) của mọi tiến trình không thuộc
devqueue.slice, devqueue-job-*.scope hay devqueue.service, gộp theo tên tiến trình.
In một dòng khi tập tiến trình ồn thay đổi, và dòng tổng kết khi job kết thúc.
Log đầy đủ: <state-dir>/outside-monitor.log (đổi bằng DEVQ_OUTSIDE_LOG; state-dir bằng DEVQ_STATE_DIR).
Chỉ ghi tên tiến trình và 90 ký tự đầu của dòng lệnh; không ghi môi trường.
"""
import json, os, sys, time

SESSION = sys.argv[1] if len(sys.argv) > 1 else "xt-gate"
THRESH = float(sys.argv[2]) if len(sys.argv) > 2 else 30.0
INTERVAL = 10.0
STATE = os.environ.get("DEVQ_STATE_DIR") or os.path.expanduser("~/.local/state/devqueue")
JOBS = os.path.join(STATE, "jobs.json")
LOG = os.environ.get("DEVQ_OUTSIDE_LOG") or os.path.join(STATE, "outside-monitor.log")
HZ = os.sysconf("SC_CLK_TCK")


def job_state():
    try:
        d = json.load(open(JOBS))
        j = [x for x in d["jobs"] if x["session"] == SESSION][-1]
        return j["state"], j.get("exit_code")
    except Exception:
        return "?", None


def snap():
    out = {}
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            st = open(f"/proc/{p}/stat").read()
            rest = st[st.rindex(")") + 2:].split()
            cpu = int(rest[11]) + int(rest[12])
            cg = open(f"/proc/{p}/cgroup").read().strip()
            name = open(f"/proc/{p}/comm").read().strip()
            cmd = open(f"/proc/{p}/cmdline").read().replace("\0", " ")[:90]
            out[int(p)] = (cpu, cg, name, cmd)
        except Exception:
            pass
    return out


def main():
    prev, t0 = snap(), time.time()
    last_key, worst, noisy_secs, samples = None, 0.0, 0.0, 0
    seen = {}
    log = os.fdopen(os.open(LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a")
    print(f"monitor bắt đầu: session={SESSION} ngưỡng={THRESH}% (ngoài devqueue.slice)", flush=True)
    while True:
        time.sleep(INTERVAL)
        cur, t1 = snap(), time.time()
        dt = t1 - t0
        groups = {}
        for pid, (c, cg, name, cmd) in cur.items():
            if pid in prev and "devqueue.slice" not in cg and "devqueue-job-" not in cg and "devqueue.service" not in cg:
                pc = (c - prev[pid][0]) / HZ / dt * 100
                if pc > 0:
                    g = groups.setdefault(name, [0.0, 0, cg.rsplit("/", 1)[-1] or "/", cmd])
                    g[0] += pc
                    g[1] += 1
        total = sum(g[0] for g in groups.values())
        noisy = {n: g for n, g in groups.items() if g[0] >= THRESH}
        samples += 1
        if noisy:
            noisy_secs += dt
        worst = max(worst, total)
        stamp = time.strftime("%H:%M:%S")
        log.write(f"{stamp} total_out={total:.0f}% " + json.dumps(
            {n: [round(g[0]), g[1], g[3]] for n, g in sorted(groups.items(), key=lambda x: -x[1][0])[:6]},
            ensure_ascii=False) + "\n")
        log.flush()
        key = tuple(sorted(noisy))
        if key != last_key:
            if noisy:
                top = ", ".join(f"{n}×{g[1]}={g[0]:.0f}% [{g[2]}]" for n, g in
                                sorted(noisy.items(), key=lambda x: -x[1][0])[:4])
                print(f"{stamp} LẪN TẢI ngoài devq {total:.0f}% CPU: {top}", flush=True)
            elif last_key is not None:
                print(f"{stamp} sạch trở lại (ngoài devq {total:.0f}%)", flush=True)
            last_key = key
        prev, t0 = cur, t1
        state, code = job_state()
        if state not in ("queued", "running", "?"):
            print(f"{stamp} {SESSION} {state} exit={code}; {samples} mẫu, "
                  f"lẫn tải {noisy_secs:.0f}s, đỉnh ngoài devq {worst:.0f}% CPU. Log: {LOG}", flush=True)
            return


if __name__ == "__main__":
    main()
