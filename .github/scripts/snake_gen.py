#!/usr/bin/env python3
"""Contribution-grid Snake AI (pure Python stdlib).

Algorithm:
- Builds a non-mechanical closed tour via landmark-seeking A* with turn penalties,
  local tabu memory (no cell revisited within L_MAX steps so the body never self-collides),
  and a smooth A* closure back to the start.
- Schedules real food pellets along the tour: pellets stay visible without overlapping
  the body and vanish exactly when the head arrives; new pellets spawn elsewhere.
- Body length grows on food and digests on a fixed cadence, iterated to a fixed point
  so the entire state (positions, lengths, pellet visibility) repeats with exact period.
"""
import json, math, os, heapq, random, urllib.request

TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
LOGIN = os.environ.get("SNAKE_USER", "tanlei888")

LEVEL_MAP = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}

THEMES = {
    "dist/github-contribution-grid-snake.svg": {
        "levels": ["rgb(235 237 240)", "rgb(219 234 254)", "rgb(147 197 253)", "rgb(96 165 250)", "rgb(37 99 235)"],
        "stroke": "rgba(15,23,42,0.06)",
        "head_rgb": (30, 64, 175), "tail_rgb": (96, 165, 250),
        "food": "rgb(14,165,233)",
    },
    "dist/github-contribution-grid-snake-dark.svg": {
        "levels": ["rgb(22 27 34)", "rgb(30 58 138)", "rgb(29 78 216)", "rgb(59 130 246)", "rgb(96 165 250)"],
        "stroke": "rgba(148,163,184,0.08)",
        "head_rgb": (147, 197, 253), "tail_rgb": (37, 99, 235),
        "food": "rgb(56,189,248)",
    },
}

L_MAX = 14
L_MIN = 7
STEP_MS = 72
DIGEST_MOD = 7
TARGET_FOOD = 8
LIFE_MIN = 38
LIFE_MAX = 80
TARGET_LEN = 1080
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


def astar(start, goal, blocked, prev_dir=None, turn_pen=0.2, rng=None):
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
            if not (0 <= nx < W_G and 0 <= ny < H_G):
                continue
            if (nx, ny) in blocked and (nx, ny) != goal:
                continue
            if di == -1:
                tpen = turn_pen * 0.5 if (prev_di != -1 and ndi != prev_di) else 0.0
            else:
                tpen = turn_pen if ndi != di else 0.0
            jitter = rng.uniform(0, 0.25) if rng is not None else 0.0
            cost = 1.0 + tpen + jitter
            nst = (nx, ny, ndi)
            ng = g + cost
            if ng < dist.get(nst, 1e18):
                dist[nst] = ng
                prev[nst] = st
                heapq.heappush(pq, (ng + abs(nx - goal[0]) + abs(ny - goal[1]) * 0.9, nst))
    return None


def check_cyclic_valid(cand, l_max):
    M = len(cand)
    if M < 200:
        return False
    for i in range(M):
        a = cand[i]
        b = cand[(i + 1) % M]
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
            return False
    for i in range(M):
        ci = cand[i]
        for off in range(1, l_max):
            if cand[(i + off) % M] == ci:
                return False
    return True


def gen_tour(W, H, colored, L_MAX, seed, target_len, turn_base, far_pref):
    rng = random.Random(seed)
    start = (4, H // 2)
    P = [start]
    last_visit = { (x, y): -1000 - (x * 13 + y * 7) for y in range(H) for x in range(W) }
    last_visit[start] = 0
    prev_dir = None

    while len(P) < target_len:
        cand_goals = []
        hx, hy = P[-1]
        recent = set(P[-(L_MAX - 1):])
        for y in range(H):
            for x in range(W):
                d = abs(x - hx) + abs(y - hy)
                if 4 <= d <= 18 and (x, y) not in recent:
                    ago = len(P) - last_visit[(x, y)]
                    novelty = min(ago, 300)
                    sc = novelty * (0.6 + far_pref) - d * (3.0 - far_pref * 2) + (45 if (x, y) in colored else 0) + rng.uniform(0, 120)
                    cand_goals.append((sc, (x, y)))
        if not cand_goals:
            break
        cand_goals.sort(reverse=True)
        goal = cand_goals[rng.randrange(min(5, len(cand_goals)))][1]
        forb = set(P[-(L_MAX - 1):])
        tp = max(-0.1, turn_base + rng.uniform(-0.15, 0.35))
        p = astar(P[-1], goal, forb, prev_dir=prev_dir, turn_pen=tp, rng=rng)
        if p is None or len(p) < 2 or len(p) > 38:
            fallback = None
            dirs_shuf = DIRS[:]
            rng.shuffle(dirs_shuf)
            for dx, dy in dirs_shuf:
                nx, ny = P[-1][0] + dx, P[-1][1] + dy
                if 0 <= nx < W and 0 <= ny < H and (nx, ny) not in forb:
                    fallback = (nx, ny)
                    break
            if fallback is None:
                return None
            seg = [P[-1], fallback]
        else:
            seg = p

        tmp = list(P)
        ok = True
        for c in seg[1:]:
            if c in tmp[-(L_MAX - 1):]:
                ok = False
                break
            tmp.append(c)
        if not ok:
            continue
        for idx, c in enumerate(seg[1:], start=len(P)):
            last_visit[c] = idx
        if len(seg) >= 2:
            prev_dir = (seg[-1][0] - seg[-2][0], seg[-1][1] - seg[-2][1])
        P = tmp

    start = P[0]
    for attempt in range(150):
        forb_end = (set(P[-(L_MAX - 1):]) | set(P[1:L_MAX])) - {start}
        q = astar(P[-1], start, forb_end, prev_dir=prev_dir, turn_pen=0.15 + (attempt % 10) * 0.08,
                  rng=random.Random(seed * 100 + attempt))
        if q is None or len(q) < 2 or len(q) > 90:
            continue
        cand = P + q[1:-1]
        if check_cyclic_valid(cand, L_MAX):
            return cand
    return None


def schedule_food(W, H, P, l_max, target_food=TARGET_FOOD, life_min=LIFE_MIN, life_max=LIFE_MAX):
    """Schedule food lifetimes on cyclic path P.
    Each pellet appears at step b and is eaten by head at step e; never overlaps body while visible."""
    M = len(P)
    occ = [set(P[(u - j) % M] for j in range(l_max)) for u in range(M)]
    rng = random.Random(20261225)
    active = {}
    intervals = []

    def can_place(cell, b, e):
        for tt in range(b, e):
            if cell in occ[tt % M] or P[tt % M] == cell:
                return False
        return True

    T_START, T_END = -400, 2 * M + 10
    for life_try in range(300, 800, 23):
        if len(active) >= target_food:
            break
        e = T_START + life_try
        c = P[e % M]
        if c not in active and can_place(c, T_START, e):
            active[c] = e
            intervals.append((c, T_START, e))

    for t in range(T_START + 1, T_END):
        for c in [c for c, te in active.items() if te <= t]:
            del active[c]
        while len(active) < target_food:
            placed = False
            b = t + 1
            for _ in range(40):
                life = rng.randint(life_min, life_max)
                e = t + life
                c = P[e % M]
                if c not in active and can_place(c, b, e):
                    active[c] = e
                    intervals.append((c, b, e))
                    placed = True
                    break
            if not placed:
                break

    by_cell = {}
    for c, b, e in intervals:
        if b < M and e > 0:
            by_cell.setdefault(c, []).append((b, e))

    cell_kf, eat_steps = {}, set()
    for c, segs in by_cell.items():
        ci = c[1] * W + c[0]
        vis = [0] * (M + 1)
        for u in range(M):
            for b, e in segs:
                if (b <= u < e) or (b <= u + M < e):
                    vis[u] = 1
                    break
        vis[M] = vis[0]
        kfs = [(0, vis[0])]
        for u in range(1, M + 1):
            if vis[u] != vis[u - 1]:
                kfs.append((u, vis[u]))
        for idx in range(1, len(kfs)):
            if kfs[idx - 1][1] == 1 and kfs[idx][1] == 0:
                eu = kfs[idx][0] % M
                if eu < M:
                    eat_steps.add(eu)
        cell_kf[ci] = kfs
    return cell_kf, eat_steps


def compute_lengths(M, eat_steps_set, digest_mod):
    L = 10
    for _ in range(40):
        Ls = [0] * (M + 1)
        cur = L
        Ls[0] = cur
        for u in range(1, M + 1):
            if u in eat_steps_set:
                cur = min(L_MAX, cur + 1)
            elif u % digest_mod == 0 and cur > L_MIN:
                cur -= 1
            Ls[u] = cur
        if cur == L:
            return Ls
        L = cur
    return Ls

def plan_cycle(grid, colored):
    global W_G, H_G
    H_G = len(grid)
    W_G = len(grid[0])
    cache_key = (W_G, H_G, tuple(tuple(r) for r in grid), tuple(sorted(colored)))
    if cache_key in _PLAN_CACHE:
        return _PLAN_CACHE[cache_key]

    best = None
    cfgs = [(0.12, 0.4), (0.2, 0.4), (0.06, 0.25)]
    for ci_cfg, (tb, fp) in enumerate(cfgs):
        for s in range(1, 31):
            seed = s * 17 + ci_cfg * 1000
            P = gen_tour(W_G, H_G, colored, L_MAX, seed, TARGET_LEN, tb, fp)
            if P is None:
                continue
            M = len(P)
            nv = len(set(P))
            tr = sum(
                1 for i in range(M)
                if (P[(i + 1) % M][0] - P[i][0], P[(i + 1) % M][1] - P[i][1])
                != (P[(i + 2) % M][0] - P[(i + 1) % M][0], P[(i + 2) % M][1] - P[(i + 1) % M][1])
            ) / M
            score = nv * 10 - abs(M - TARGET_LEN) * 0.4 - abs(tr - 0.25) * 400
            if best is None or score > best[0]:
                best = (score, P)
    if best is None:
        raise RuntimeError("Failed to generate closed tour")
    P = best[1]
    M = len(P)
    corner = []
    for i in range(M):
        a, b, c = P[(i - 1) % M], P[i], P[(i + 1) % M]
        corner.append((b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1]))

    cell_kf, eat_steps = schedule_food(W_G, H_G, P, L_MAX)
    Ls = compute_lengths(M, eat_steps, DIGEST_MOD)
    _PLAN_CACHE[cache_key] = (P, corner, cell_kf, Ls)
    return P, corner, cell_kf, Ls


_PLAN_CACHE = {}


def build_svg(grid, colored, out_path, theme):
    W_G, H_G = len(grid[0]), len(grid)
    P, corner, cell_kf, Ls = plan_cycle(grid, colored)
    M = len(P)
    DUR_MS = M * STEP_MS

    # Sanity assertions on positions & lengths
    for u in range(M + 1):
        assert 1 <= Ls[u] <= L_MAX
    assert Ls[0] == Ls[M]
    for j in range(L_MAX):
        for u in range(M):
            if j < Ls[u]:
                x, y = P[(u - j) % M]
                assert 0 <= x < W_G and 0 <= y < H_G

    dur_s = round(DUR_MS / 1000.0, 3)
    css = []
    css.append(":root{" + "".join(f"--c{k}:{v};" for k, v in enumerate(theme["levels"])) + "}")
    css.append(f".c{{shape-rendering:geometricPrecision;stroke-width:1px;stroke:{theme['stroke']};width:12px;height:12px;}}")

    # Base contribution grid squares (all static, clean)
    rects = []
    for y in range(H_G):
        for x in range(W_G):
            lv = grid[y][x]
            rects.append(f'<rect class="c" fill="var(--c{lv})" x="{x * 16 + 2}" y="{y * 16 + 2}" rx="2.5"/>')

    # Food pellets (only cells that ever host food)
    for ci, kfs in sorted(cell_kf.items()):
        x, y = ci % W_G, ci // W_G
        name = f"f{ci}"
        rules = "".join(f"{round(u * 100.0 / M, 4):.4f}%{{opacity:{v}}}" for u, v in kfs)
        css.append(f"@keyframes {name}{{{rules}}}")
        rects.append(
            f'<rect data-ci="{ci}" x="{x * 16 + 2.5}" y="{y * 16 + 2.5}" width="11" height="11" rx="3" fill="{theme["food"]}" '
            f'style="opacity:0;animation:{name} {dur_s}s steps(1,end) infinite"/>'
        )

    # Snake segments: segment 0 (head) rendered last so it stays on top
    hr, hg, hb = theme["head_rgb"]
    tr, tg, tb = theme["tail_rgb"]
    for j in range(L_MAX - 1, -1, -1):
        frac = j / (L_MAX - 1)
        r = round(hr + (tr - hr) * frac)
        g = round(hg + (tg - hg) * frac)
        b = round(hb + (tb - hb) * frac)
        mname = f"m{j}"
        oname = f"o{j}"

        # transform keyframes at 0, M, and corners of segment trajectory
        us = {0, M}
        for u in range(1, M):
            if corner[(u - j) % M]:
                us.add(u)
        rules = []
        for u in sorted(us):
            px, py = P[(u - j) % M]
            rules.append(f"{round(u * 100.0 / M, 4):.4f}%{{transform:translate({px * 16}px,{py * 16}px)}}")
        css.append(f"@keyframes {mname}{{{''.join(rules)}}}")

        # opacity keyframes from length Ls
        okf = [(0, 1 if j < Ls[0] else 0)]
        for u in range(1, M + 1):
            v = 1 if j < Ls[u] else 0
            vp = 1 if j < Ls[u - 1] else 0
            if v != vp:
                okf.append((u, v))
        if okf[-1][0] != M:
            okf.append((M, 1 if j < Ls[M] else 0))
        orules = "".join(f"{round(u * 100.0 / M, 4):.4f}%{{opacity:{v}}}" for u, v in okf)
        css.append(f"@keyframes {oname}{{{orules}}}")

        w = round(13.6 - j * 0.30, 2)
        off = round((16.0 - w) / 2.0, 2)
        rx = round(min(4.8, w * 0.34), 2)
        init_x, init_y = P[(-j) % M]
        rects.append(
            f'<rect data-j="{j}" x="{off}" y="{off}" width="{w}" height="{w}" rx="{rx}" fill="rgb({r},{g},{b})" '
            f'style="opacity:{1 if j < Ls[0] else 0};animation:{mname} {dur_s}s linear infinite,{oname} {dur_s}s steps(1,end) infinite"/>'
        )

    svg_w, svg_h = W_G * 16, H_G * 16
    svg = (
        f'<svg viewBox="0 0 {svg_w} {svg_h}" width="{svg_w}" height="{svg_h}" xmlns="http://www.w3.org/2000/svg">'
        f'<title>Contribution Snake</title>'
        f'<style>{"".join(css)}</style>'
        + "".join(rects) + "</svg>"
    )
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg)
    lens_vals = Ls[:-1]
    stats = {
        "M": M, "dur_s": dur_s, "W": W_G, "H": H_G,
        "eat_events": len(set(u for u in range(M) if Ls[u + 1] > Ls[u])),
        "L_min": min(lens_vals), "L_max": max(lens_vals),
        "coverage": len(set(P)), "bytes": len(svg.encode("utf-8")),
    }
    print(f"Wrote {out_path}: {stats}")


if __name__ == "__main__":
    weeks = fetch_weeks()
    H = 7
    W = len(weeks)
    grid = [[0] * W for _ in range(H)]
    colored = set()
    for wi, wk in enumerate(weeks):
        for di, d in enumerate(wk["contributionDays"][:H]):
            lv = LEVEL_MAP.get(d["contributionLevel"], 0)
            grid[di][wi] = lv
            if lv > 0:
                colored.add((wi, di))
    for path, th in THEMES.items():
        build_svg(grid, colored, path, th)
