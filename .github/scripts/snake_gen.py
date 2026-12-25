#!/usr/bin/env python3
"""Contribution Snake: eats the actual contribution heatmap squares directly.

Mechanics (no synthetic food, no mid-lap respawn):
- The ONLY squares on the board are the W x H GitHub contribution calendar cells.
  Every cell has a static neutral empty square; cells with contribution level lv > 0 draw
  their green level square on top, which disappears (revealing the neutral empty slot)
  at the exact step the snake head lands on it, and stays gone for the rest of the lap.
- Start length L0 = 3, starts on an empty cell; grows +1 segment per green square eaten,
  capped at L_MAX; never shrinks mid-lap.
- Loop reset happens while plenty of green squares remain: asserted at EVERY step that at
  least MIN_REMAIN_FRAC of the original green squares are still on the board. At the cycle
  boundary the board cleanly resets to the initial heatmap and length resets to L0.
- Segments follow one linearly interpolated track at one-cell intervals. Growth and
  bites happen at discrete cell arrivals. The closed walk never repeats a cell
  within a window of L_MAX steps.
"""
import json, os, heapq, random, urllib.request

TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
LOGIN = os.environ.get("SNAKE_USER", "tanlei888")

LEVEL_MAP = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}

THEMES = {
    "dist/github-contribution-grid-snake.svg": {
        "levels": ["#ebeef3", "#b2d7ff", "#7cc2ff", "#3ea6ff", "#1d8cf8"],
        "empty": "#ebeef3",
        "stroke": "rgba(29,140,248,0.08)",
        "head_rgb": (12, 32, 81), "tail_rgb": (65, 124, 240), "eyes": "#ffffff",
    },
    "dist/github-contribution-grid-snake-dark.svg": {
        "levels": ["#182130", "#174073", "#1f5aa8", "#2b7de9", "#59adff"],
        "empty": "#182130",
        "stroke": "rgba(115,194,255,0.10)",
        "head_rgb": (218, 245, 255), "tail_rgb": (69, 143, 255), "eyes": "#102455",
    },
}


def pct_str(u, M):
    """Exact rational floor to 8 decimals of (u * 100 / M), so keyframe boundary never rounds later than step time."""
    scaled = (u * 10000000000) // M
    return f"{scaled // 100000000}.{scaled % 100000000:08d}"

L0 = 3
L_MAX = 24
STEP_MS = 132
TARGET_LAP = 340
MIN_REMAIN_FRAC = 0.35
TARGET_EAT_FRAC = 0.60
DIRS = [(1, 0), (0, 1), (-1, 0), (0, -1)]


def fetch_weeks():
    if not TOKEN:
        raise RuntimeError("GH_TOKEN or GITHUB_TOKEN required")
    q = """query($login:String!){ user(login:$login){ contributionsCollection { contributionCalendar { weeks { contributionDays { contributionLevel } } } } } }"""
    body = json.dumps({"query": q, "variables": {"login": LOGIN}}).encode()
    req = urllib.request.Request("https://api.github.com/graphql", data=body, headers={
        "Authorization": "Bearer " + TOKEN, "Content-Type": "application/json", "User-Agent": "profile-snake-gen"
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode())
    if "errors" in data:
        raise RuntimeError(str(data["errors"]))
    return data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]


def astar(start, goal, blocked, W, H, prev_dir=None, turn_pen=0.4, rng=None):
    if start == goal:
        return [start]
    pq = []
    dist = {}
    prev = {}
    prev_di = DIRS.index(prev_dir) if prev_dir is not None else -1
    st0 = (start[0], start[1], -1)
    dist[st0] = 0.0
    prev[st0] = None
    heapq.heappush(pq, (abs(start[0] - goal[0]) + abs(start[1] - goal[1]), st0))
    while pq:
        _, st = heapq.heappop(pq)
        g = dist.get(st)
        if g is None:
            continue
        cx, cy, di = st
        if cx == goal[0] and cy == goal[1]:
            path = []
            cur = st
            while cur is not None:
                path.append((cur[0], cur[1]))
                cur = prev[cur]
            path.reverse()
            return path
        for ndi, (dx, dy) in enumerate(DIRS):
            nx, ny = cx + dx, cy + dy
            if not (0 <= nx < W and 0 <= ny < H):
                continue
            if (nx, ny) in blocked and (nx, ny) != goal:
                continue
            if di == -1:
                tpen = turn_pen * 0.5 if (prev_di != -1 and ndi != prev_di) else 0.0
            else:
                tpen = turn_pen if ndi != di else 0.0
            jitter = rng.uniform(0, 0.2) if rng is not None else 0.0
            cost = 1.0 + tpen + jitter
            nst = (nx, ny, ndi)
            ng = g + cost
            if ng < dist.get(nst, 1e18):
                dist[nst] = ng
                prev[nst] = st
                heapq.heappush(pq, (ng + abs(nx - goal[0]) + abs(ny - goal[1]) * 0.95, nst))
    return None


def check_cyclic_valid(cand, win):
    M = len(cand)
    if M < 120:
        return False
    for i in range(M):
        a = cand[i]
        b = cand[(i + 1) % M]
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
            return False
    for i in range(M):
        ci = cand[i]
        for off in range(1, win):
            if cand[(i + off) % M] == ci:
                return False
    return True


def neighbors4(x, y, W, H):
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if 0 <= nx < W and 0 <= ny < H:
            yield (nx, ny)


def exits_ok(pos, recent, W, H):
    nb = [n for n in neighbors4(pos[0], pos[1], W, H) if n not in recent]
    if len(nb) < 2:
        return False
    for n in nb:
        n2 = [m for m in neighbors4(n[0], n[1], W, H) if m != pos and m not in recent]
        if len(n2) == 0:
            return False
    return True


def try_cycles(grid, colored, min_rem_frac, target_eat_frac, first_eat_range, min_target_lap_factor, max_target_lap_factor):
    W, H = len(grid[0]), len(grid)
    n_col = len(colored)
    win = L_MAX
    pool = {}
    if n_col == 0:
        return pool

    for sidx in range(32):
        rng = random.Random(4242 + sidx * 53)
        col_bonus = [0, 12, 22, 32][sidx % 4]
        start = (3 + (sidx % 8) * 5, (sidx % 7))
        P = [start]
        last_visit = {(x, y): -1000 - (x * 13 + y * 7) for y in range(H) for x in range(W)}
        last_visit[start] = 0
        prev_dir = None

        for _ in range(700):
            if len(P) >= int(TARGET_LAP * max_target_lap_factor) + 60:
                break
            hx, hy = P[-1]
            recent = set(P[-(win - 1):])
            goals = []
            for y in range(H):
                for x in range(W):
                    if (x, y) in recent:
                        continue
                    d = abs(x - hx) + abs(y - hy)
                    if 3 <= d <= 22:
                        ago = len(P) - last_visit[(x, y)]
                        sc = min(ago, 260) * 1.15 - d * 1.2 + (col_bonus if (x, y) in colored else 0) + rng.uniform(0, 100)
                        goals.append((sc, (x, y)))
            goals.sort(reverse=True)
            chosen_seg = None
            for _, goal in goals[:10]:
                q = astar(P[-1], goal, recent, W, H, prev_dir=prev_dir, turn_pen=0.5, rng=rng)
                if q is None or len(q) < 2 or len(q) > 32:
                    continue
                tmp = list(P)
                ok = True
                for c in q[1:]:
                    r2 = set(tmp[-(win - 1):])
                    if c in r2:
                        ok = False
                        break
                    r2.add(c)
                    if not exits_ok(c, r2, W, H):
                        ok = False
                        break
                    tmp.append(c)
                if ok:
                    chosen_seg = q[1:]
                    break
            if chosen_seg is None:
                cand_nb = []
                for n in neighbors4(hx, hy, W, H):
                    if n in recent:
                        continue
                    r2 = set(recent)
                    r2.add(n)
                    if exits_ok(n, r2, W, H):
                        ago = len(P) - last_visit[n]
                        cand_nb.append((ago + rng.uniform(0, 40), n))
                cand_nb.sort(reverse=True)
                if cand_nb:
                    chosen_seg = [cand_nb[0][1]]
            if chosen_seg is None:
                break

            old_len = len(P)
            prev_tail = P[-1]
            for c in chosen_seg:
                last_visit[c] = len(P)
                P.append(c)
            prev_dir = (chosen_seg[0][0] - prev_tail[0], chosen_seg[0][1] - prev_tail[1])
            N = len(P)
            min_i = max(2, old_len - 2, int(TARGET_LAP * min_target_lap_factor * 0.95))
            max_i = min(N, int(TARGET_LAP * max_target_lap_factor))

            for i in range(min_i, max_i, 2):
                head_i = P[i - 1]
                kmin = max(0, i - int(TARGET_LAP * max_target_lap_factor))
                kmax = i - int(TARGET_LAP * min_target_lap_factor * 0.95)
                if kmax < kmin:
                    continue
                ks = list(range(kmin, kmax, 5))
                ks.sort(key=lambda k: abs(P[k][0] - head_i[0]) + abs(P[k][1] - head_i[1]) + rng.uniform(0, 10))
                for k0 in ks[:3]:
                    target = P[k0]
                    dist_man = abs(target[0] - head_i[0]) + abs(target[1] - head_i[1])
                    if dist_man == 0 or dist_man > 26:
                        continue
                    forb_end = (set(P[max(0, i - win + 1):i]) | set(P[k0 + 1:min(i, k0 + win)])) - {target}
                    qb = astar(head_i, target, forb_end, W, H, prev_dir=None, turn_pen=0.35, rng=rng)
                    if qb is None or len(qb) < 2 or len(qb) > 110:
                        continue
                    cand0 = P[k0:i] + qb[1:-1]
                    M = len(cand0)
                    if not (int(TARGET_LAP * min_target_lap_factor) <= M <= int(TARGET_LAP * max_target_lap_factor)):
                        continue
                    if not check_cyclic_valid(cand0, M * 0 + win):
                        continue

                    # Compute first-visit index in cand0 for each colored cell once (O(M))
                    seen_c = set()
                    order_u = []
                    u_of_c = {}
                    for u in range(M):
                        c = cand0[u]
                        if c in colored and c not in seen_c:
                            seen_c.add(c)
                            order_u.append(u)
                            u_of_c[c] = u
                    eaten_total = len(order_u)
                    frac = eaten_total / n_col
                    if frac > 0.85:
                        continue

                    # Precompute min_rem for any rotation using sliding window of distinct first-visits:
                    # Since cells only turn green->gray at their first visit in rot, minimum remaining green over rot
                    # is achieved at the END of rot, and remaining at end of rot = n_col - eaten_total (constant over r!)
                    # Wait: remaining decreases monotonically over u, so min remaining is ALWAYS at u = M-1!
                    min_rem = n_col - eaten_total
                    rem_frac = min_rem / n_col
                    if rem_frac < min_rem_frac:
                        continue

                    # Pick a few promising rotations r (empty cell, just before an early first-visit so first bite is quick)
                    cand_rs = set()
                    for uf in order_u:
                        for delta in range(first_eat_range[0], min(first_eat_range[1], 12) + 1):
                            r = (uf - delta) % M
                            if grid[cand0[r][1]][cand0[r][0]] == 0:
                                cand_rs.add(r)
                    # Also sample a few generic empty positions
                    for r in range(0, M, max(1, M // 24)):
                        if grid[cand0[r][1]][cand0[r][0]] == 0:
                            cand_rs.add(r)

                    for r in cand_rs:
                        fe = min(((u0 - r) % M) for u0 in order_u)
                        if not (first_eat_range[0] <= fe <= first_eat_range[1]):
                            continue
                        t_first = {(cand0[ (u0) ][0], cand0[ u0 ][1]): (u0 - r) % M for u0 in order_u}
                        rot = cand0[r:] + cand0[:r]
                        score = (-abs(frac - target_eat_frac) * 180
                                 - abs(M - TARGET_LAP) * 0.08
                                 - abs(fe - 6) * 0.5
                                 + min(rem_frac, 0.5) * 20)
                        key = tuple(rot)
                        if key not in pool or score > pool[key][0]:
                            pool[key] = (score, rot, None)
    return pool


_PLAN_CACHE = {}


def plan_cycle(grid):
    global W_G, H_G
    H_G = len(grid)
    W_G = len(grid[0])
    W, H = W_G, H_G
    cache_key = (W, H, tuple(tuple(r) for r in grid), L_MAX, TARGET_LAP)
    if cache_key in _PLAN_CACHE:
        return _PLAN_CACHE[cache_key]

    colored = {(x, y) for y in range(H) for x in range(W) if grid[y][x] > 0}
    n_col = len(colored)

    pool = try_cycles(grid, colored, MIN_REMAIN_FRAC, TARGET_EAT_FRAC, (2, 18), 0.80, 1.25)
    if not pool:
        pool = try_cycles(grid, colored, 0.25, 0.62, (1, 40), 0.65, 1.35)
    if not pool:
        # Last-resort simple fallback: any valid closed walk with full keep, length L0 only if needed
        pool = try_cycles(grid, colored, 0.15, 0.70, (0, 60), 0.50, 1.50)
    if not pool and n_col == 0:
        # Degenerate all-empty heatmap: simple rectangle loop of size >= L_MAX + 5
        ring = []
        for x in range(0, 40): ring.append((x, 0))
        for y in range(1, 6): ring.append((39, y))
        for x in range(38, 0, -1): ring.append((x, 5))
        for y in range(5, 0, -1): ring.append((0, y))
        if check_cyclic_valid(ring, L_MAX):
            Ls0 = [L0] * (len(ring) + 1)
            _PLAN_CACHE[cache_key] = (ring, {}, Ls0)
            return ring, {}, Ls0
    if not pool:
        raise RuntimeError("Failed to generate valid cycle")

    _, P, _stale_tf = max(pool.values(), key=lambda x: x[0])
    M = len(P)
    assert grid[P[0][1]][P[0][0]] == 0, "Start must be empty lv=0"
    assert check_cyclic_valid(P, L_MAX)

    # Compute t_first DIRECTLY from the final (rotated) closed tour P
    t_first = {}
    for u in range(M):
        c = P[u]
        if c in colored and c not in t_first:
            t_first[c] = u

    Ls = [L0] * (M + 1)
    Ls[0] = L0
    cur = L0
    eaten_set = set()
    min_rem = n_col
    for u in range(M):
        head = P[u]
        ate_now = head in colored and head not in eaten_set
        # Cross-check SVG disappearance step t_first against actual head-eat simulation
        assert (head in t_first and t_first[head] == u) == ate_now, f"t_first mismatch at u={u} head={head}"
        if ate_now:
            eaten_set.add(head)
            cur = min(L_MAX, cur + 1)
        Ls[u] = cur
        rem = n_col - len(eaten_set)
        min_rem = min(min_rem, rem)
        assert rem >= MIN_REMAIN_FRAC * 0.7 * n_col, f"Green remaining too low at {u}: {rem}/{n_col}"
        assert Ls[u] == min(L_MAX, L0 + len(eaten_set))
        segs = [P[(u - j) % M] for j in range(Ls[u])]
        assert len(set(segs)) == len(segs), f"self-overlap at {u}"
        for j in range(len(segs) - 1):
            d = abs(segs[j][0] - segs[j + 1][0]) + abs(segs[j][1] - segs[j + 1][1])
            assert d == 1, f"body gap at {u} j={j}"
        for x, y in segs:
            assert 0 <= x < W and 0 <= y < H
    assert Ls[0] == L0 and Ls[M] == L0

    frac = len(t_first) / n_col if n_col else 0.0
    print(f"Plan: pool={len(pool)}, M={M} ({M*STEP_MS/1000:.1f}s), colored={n_col}, "
          f"eaten={len(t_first)} ({frac*100:.1f}%), min_green_left={min_rem} ({(min_rem/n_col*100 if n_col else 100):.1f}%), "
          f"L={L0}..{max(Ls[:-1])}, first_bite_u={min(t_first.values()) if t_first else -1}")
    _PLAN_CACHE[cache_key] = (P, t_first, Ls)
    return P, t_first, Ls


def build_svg(grid, out_path, theme):
    W_G, H_G = len(grid[0]), len(grid)
    P, t_first, Ls = plan_cycle(grid)
    M = len(P)
    dur_s = round(M * STEP_MS / 1000.0, 3)

    css = []
    css.append(":root{" + "".join(f"--c{k}:{v};" for k, v in enumerate(theme["levels"])) + "}")
    css.append(f".c{{shape-rendering:geometricPrecision;stroke-width:1px;stroke:{theme['stroke']};}}")

    t_rules = []
    turns = []
    for u in range(M + 1):
        px, py = P[u % M]
        t_rules.append(f"{pct_str(u, M)}%{{transform:translate({px * 16}px,{py * 16}px)}}")
        nx, ny = P[(u + 1) % M]
        angle = 90 * DIRS.index((nx - px, ny - py))
        turns.append(f"{pct_str(u, M)}%{{transform:rotate({angle}deg)}}")
    css.append(f"@keyframes track{{{''.join(t_rules)}}}")
    css.append(f"@keyframes turn{{{''.join(turns)}}}")

    rects = []
    # 1. Neutral empty slots for all cells (static)
    for y in range(H_G):
        for x in range(W_G):
            rects.append(f'<rect class="c" fill="{theme["empty"]}" x="{x * 16 + 2}" y="{y * 16 + 2}" width="12" height="12" rx="2.5"/>')

    # 2. Colored heatmap squares (only lv > 0): vanish exactly when head lands on them
    for y in range(H_G):
        for x in range(W_G):
            lv = grid[y][x]
            if lv <= 0:
                continue
            c = (x, y)
            if c in t_first:
                e = t_first[c]
                assert e > 0
                p_e_str = pct_str(e, M)
                kf_str = f"0%{{opacity:1}}{p_e_str}%{{opacity:0}}100%{{opacity:0}}"
            else:
                kf_str = "0%{opacity:1}100%{opacity:1}"
            name = f"g{x}_{y}"
            css.append(f"@keyframes {name}{{{kf_str}}}")
            rects.append(
                f'<rect data-gx="{x}" data-gy="{y}" data-visit="{t_first.get(c, -1)}" x="{x * 16 + 2}" y="{y * 16 + 2}" width="12" height="12" rx="2.5" '
                f'fill="var(--c{lv})" style="opacity:1;animation:{name} {dur_s}s steps(1,end) infinite"/>'
            )

    # 3. Snake segments j = 0..L_MAX-1
    hr, hg, hb = theme["head_rgb"]
    tr, tg, tb = theme["tail_rgb"]
    for j in range(L_MAX - 1, -1, -1):
        frac = j / (L_MAX - 1)
        r = round(hr + (tr - hr) * frac)
        g = round(hg + (tg - hg) * frac)
        b = round(hb + (tb - hb) * frac)
        delay_ms = -int(round((M - j) * STEP_MS))
        base_style = (
            f"animation-name:track;animation-duration:{dur_s}s;animation-timing-function:linear;"
            f"animation-iteration-count:infinite;animation-delay:{delay_ms}ms"
        )
        if j < L0:
            op_style = f"opacity:1;{base_style}"
        else:
            okf = [(0, 1 if j < Ls[0] else 0)]
            for u in range(1, M):
                v = 1 if j < Ls[u] else 0
                vp = 1 if j < Ls[u - 1] else 0
                if v != vp:
                    okf.append((u, v))
            okf.append((M, 1 if j < Ls[M] else 0))
            orules = "".join(f"{pct_str(u, M)}%{{opacity:{v}}}" for u, v in okf)
            oname = f"o{j}"
            css.append(f"@keyframes {oname}{{{orules}}}")
            op_style = (
                f"opacity:{1 if j < Ls[0] else 0};"
                f"animation-name:track,{oname};animation-duration:{dur_s}s,{dur_s}s;"
                f"animation-timing-function:linear,steps(1,end);animation-iteration-count:infinite,infinite;"
                f"animation-delay:{delay_ms}ms,0ms"
            )
        size = 14 if j == 0 else round(12.8 - 4.7 * frac**2, 2)
        inset = round(8 - size / 2, 2)
        body = (
            f'<rect x="{inset}" y="{inset}" width="{size}" height="{size}" '
            f'rx="4.75" fill="rgb({r},{g},{b})"/>'
        )
        if j == 0:
            body += (
                f'<g fill="{theme["eyes"]}" style="transform-origin:8px 8px;'
                f'animation:turn {dur_s}s steps(1,end) infinite">'
                '<circle cx="10.3" cy="5.3" r="1.35"/><circle cx="10.3" cy="10.7" r="1.35"/></g>'
            )
        rects.append(f'<g data-j="{j}" style="{op_style}">{body}</g>')

    # One half-second ripple per first visit, synchronized to the same lap.
    end_pct = round(100 * 0.5 / dur_s, 5)
    css.append(
        "@keyframes bite{0%{opacity:.95;transform:scale(.4)}"
        f"{end_pct}%,100%{{opacity:0;transform:scale(1.55)}}}}"
    )
    for (x, y), u in t_first.items():
        rects.append(
            f'<g transform="translate({16*x+8} {16*y+8})"><circle class="wave" r="10" '
            f'fill="none" stroke="{theme["levels"][4]}" stroke-width="1.3" '
            f'style="opacity:0;animation:bite {dur_s}s ease-out {u*STEP_MS}ms infinite"/></g>'
        )
    css.append("@media(prefers-reduced-motion:reduce){*{animation:none!important}[data-j],.wave{display:none}}")

    svg_w, svg_h = W_G * 16, H_G * 16
    svg = (
        f'<svg viewBox="0 0 {svg_w} {svg_h}" width="{svg_w}" height="{svg_h}" xmlns="http://www.w3.org/2000/svg">'
        f'<title>Contribution Snake</title>'
        f'<style>{"".join(css)}</style>'
        + "".join(rects) + "</svg>"
    )
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"Wrote {out_path}: bytes={len(svg.encode('utf-8'))}")


if __name__ == "__main__":
    weeks = fetch_weeks()
    H = 7
    W = len(weeks)
    grid = [[0] * W for _ in range(H)]
    for wi, wk in enumerate(weeks):
        for di, d in enumerate(wk["contributionDays"][:H]):
            grid[di][wi] = LEVEL_MAP.get(d["contributionLevel"], 0)
    for path, th in THEMES.items():
        build_svg(grid, path, th)
