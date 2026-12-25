#!/usr/bin/env python3
"""Contribution-grid Snake (pure Python stdlib).

Classic snake behavior with a single, unbroken, strictly grid-aligned body:
- A* landmark closed tour P on the WxH contribution grid (no cell repeated within any
  BODY_LEN-step cyclic window, so the fixed-length body never self-collides).
- Fixed-length body (BODY_LEN squares of equal size, all opacity=1, zero visibility popping).
- Discrete cell-by-cell stepping via ONE shared @keyframes track with steps(1,end) and
  per-segment negative delays: all segments jump together on the exact same clock tick,
  adjacent segments are always exactly 1 cell apart, never overlap or cut corners diagonally.
- Pellets are round amber berries, pairwise Manhattan distance >= MIN_FOOD_DIST, staggered
  spawns, never overlapped by any body segment while visible, and each pellet disappears
  on the exact step the head lands on its cell (eaten by the snake, never randomly vanishing).
"""
import json, os, heapq, random, urllib.request

TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
LOGIN = os.environ.get("SNAKE_USER", "tanlei888")

LEVEL_MAP = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}

THEMES = {
    "dist/github-contribution-grid-snake.svg": {
        "levels": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
        "stroke": "rgba(15,23,42,0.06)",
        "head_rgb": (30, 64, 175), "tail_rgb": (59, 130, 246),
        "food": "#f59e0b",
    },
    "dist/github-contribution-grid-snake-dark.svg": {
        "levels": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
        "stroke": "rgba(148,163,184,0.08)",
        "head_rgb": (191, 219, 254), "tail_rgb": (59, 130, 246),
        "food": "#fbbf24",
    },
}

BODY_LEN = 12
STEP_MS = 120
TARGET_LEN = 720
TARGET_FOOD = 3
MIN_FOOD_DIST = 5
LIFE_MIN = 42
LIFE_MAX = 96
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


def astar(start, goal, blocked, prev_dir=None, turn_pen=0.5, rng=None):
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
            jitter = rng.uniform(0, 0.2) if rng is not None else 0.0
            cost = 1.0 + tpen + jitter
            nst = (nx, ny, ndi)
            ng = g + cost
            if ng < dist.get(nst, 1e18):
                dist[nst] = ng
                prev[nst] = st
                heapq.heappush(pq, (ng + abs(nx - goal[0]) + abs(ny - goal[1]) * 0.9, nst))
    return None


def check_cyclic_valid(cand, win):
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
        for off in range(1, win):
            if cand[(i + off) % M] == ci:
                return False
    return True


def gen_tour(W, H, colored, win, seed, target_len, turn_base, far_pref):
    rng = random.Random(seed)
    start = (4, H // 2)
    P = [start]
    last_visit = {(x, y): -1000 - (x * 13 + y * 7) for y in range(H) for x in range(W)}
    last_visit[start] = 0
    prev_dir = None

    while len(P) < target_len:
        cand_goals = []
        hx, hy = P[-1]
        recent = set(P[-(win - 1):])
        for y in range(H):
            for x in range(W):
                d = abs(x - hx) + abs(y - hy)
                if 6 <= d <= 24 and (x, y) not in recent:
                    ago = len(P) - last_visit[(x, y)]
                    novelty = min(ago, 300)
                    sc = novelty * (0.6 + far_pref) - d * (3.0 - far_pref * 2) + (30 if (x, y) in colored else 0) + rng.uniform(0, 120)
                    cand_goals.append((sc, (x, y)))
        if not cand_goals:
            break
        cand_goals.sort(reverse=True)
        goal = cand_goals[rng.randrange(min(5, len(cand_goals)))][1]
        forb = set(P[-(win - 1):])
        tp = max(0.05, turn_base + rng.uniform(-0.12, 0.3))
        p = astar(P[-1], goal, forb, prev_dir=prev_dir, turn_pen=tp, rng=rng)
        if p is None or len(p) < 2 or len(p) > 50:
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
            if c in tmp[-(win - 1):]:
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
    for attempt in range(180):
        forb_end = (set(P[-(win - 1):]) | set(P[1:win])) - {start}
        q = astar(P[-1], start, forb_end, prev_dir=prev_dir, turn_pen=0.35 + (attempt % 12) * 0.12,
                  rng=random.Random(seed * 100 + attempt))
        if q is None or len(q) < 2 or len(q) > 120:
            continue
        cand = P + q[1:-1]
        if check_cyclic_valid(cand, win):
            return cand
    return None


def schedule_food(W, H, P, body_len, target_food=TARGET_FOOD, min_dist=MIN_FOOD_DIST,
                  life_min=LIFE_MIN, life_max=LIFE_MAX, seed=20261225):
    """Place non-overlapping-on-ring pellet visibility intervals directly on Z_M.
    Every pellet visible on cell c occupies steps I = [b, e) (mod M) and is eaten at step e
    where head lands on P[e % M] == c. Invariants hold at every ring phase u by construction."""
    M = len(P)
    occ = [set(P[(u - j) % M] for j in range(body_len)) for u in range(M)]
    rng = random.Random(seed)
    count = [0] * M
    food_at = [[] for _ in range(M)]
    cell_vis = {}

    t = 0
    last_place_t = 0
    while t < 10 * M and (t - last_place_t) <= M:
        placed = False
        for _ in range(50):
            life = rng.randint(life_min, life_max)
            b = t + 1
            e = t + life
            L = e - b
            if L <= 0 or L >= M // 3:
                continue
            c = P[e % M]
            I = [(b + k) % M for k in range(L)]
            if any(count[u] >= target_food for u in I):
                continue
            ci = c[1] * W + c[0]
            existing = cell_vis.get(ci)
            if existing is not None and any(existing[u] for u in I):
                continue
            ok = True
            for tt in range(b, e):
                if c in occ[tt % M]:
                    ok = False
                    break
            if not ok:
                continue
            for u in I:
                for c2 in food_at[u]:
                    if abs(c[0] - c2[0]) + abs(c[1] - c2[1]) < min_dist:
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                if ci not in cell_vis:
                    cell_vis[ci] = [0] * M
                for u in I:
                    cell_vis[ci][u] = 1
                    count[u] += 1
                    food_at[u].append(c)
                placed = True
                last_place_t = t
                break
        t += rng.randint(10, 22) if placed else rng.randint(3, 7)

    # Strict verification on the ring for all M phases
    for u in range(M):
        body_occ = set(P[(u - j) % M] for j in range(body_len))
        vcells = [(ci % W, ci // W) for ci, vis in cell_vis.items() if vis[u]]
        assert len(vcells) == count[u] <= target_food, f"count mismatch at step {u}: {count[u]} vs {len(vcells)}"
        for cell in vcells:
            assert cell not in body_occ, f"food {cell} overlaps body at step {u}"
        for i in range(len(vcells)):
            for j in range(i + 1, len(vcells)):
                d = abs(vcells[i][0] - vcells[j][0]) + abs(vcells[i][1] - vcells[j][1])
                assert d >= min_dist, f"pellets too close at {u}: {vcells[i]} {vcells[j]}"

    for ci, vis in cell_vis.items():
        cell = (ci % W, ci // W)
        for u in range(M):
            if vis[(u - 1) % M] == 1 and vis[u] == 0:
                assert P[u % M] == cell, f"pellet {cell} vanished at {u} without being eaten by head {P[u % M]}"

    cell_kf = {}
    for ci, vis in cell_vis.items():
        kfs = [(0, vis[0])]
        for u in range(1, M):
            if vis[u] != vis[u - 1]:
                kfs.append((u, vis[u]))
        if kfs[-1][1] != vis[0]:
            kfs.append((M, vis[0]))
        cell_kf[ci] = kfs
    return cell_kf, count


_PLAN_CACHE = {}


def plan_cycle(grid, colored):
    global W_G, H_G
    H_G = len(grid)
    W_G = len(grid[0])
    cache_key = (W_G, H_G, tuple(tuple(r) for r in grid), tuple(sorted(colored)))
    if cache_key in _PLAN_CACHE:
        return _PLAN_CACHE[cache_key]

    best = None
    cfgs = [(0.45, 0.4), (0.7, 0.45), (1.0, 0.5)]
    for ci_cfg, (tb, fp) in enumerate(cfgs):
        for s in range(1, 25):
            seed = s * 17 + ci_cfg * 1000
            P = gen_tour(W_G, H_G, colored, BODY_LEN, seed, TARGET_LEN, tb, fp)
            if P is None:
                continue
            M = len(P)
            nv = len(set(P))
            runs = []
            cur_run = 1
            for i in range(M):
                d1 = (P[(i + 1) % M][0] - P[i][0], P[(i + 1) % M][1] - P[i][1])
                d0 = (P[i][0] - P[(i - 1) % M][0], P[i][1] - P[(i - 1) % M][1])
                if d1 == d0:
                    cur_run += 1
                else:
                    runs.append(cur_run)
                    cur_run = 1
            avg_run = sum(runs) / max(1, len(runs))
            score = nv * 8.0 - abs(M - TARGET_LEN) * 0.6 + min(avg_run, 8.0) * 30.0
            if best is None or score > best[0]:
                best = (score, P)
    if best is None:
        raise RuntimeError("Failed to generate closed tour")
    P = best[1]
    assert check_cyclic_valid(P, BODY_LEN), "Tour failed BODY_LEN cyclic window check"
    cell_kf, food_count = schedule_food(W_G, H_G, P, BODY_LEN)
    _PLAN_CACHE[cache_key] = (P, cell_kf, food_count)
    return P, cell_kf, food_count


def build_svg(grid, colored, out_path, theme):
    W_G, H_G = len(grid[0]), len(grid)
    P, cell_kf, food_count = plan_cycle(grid, colored)
    M = len(P)
    dur_s = round(M * STEP_MS / 1000.0, 3)

    # Strict position/body trace assertions over the entire cycle
    for u in range(M):
        segs = [P[(u - j) % M] for j in range(BODY_LEN)]
        assert len(set(segs)) == BODY_LEN, f"self-collision at step {u}"
        for j in range(BODY_LEN - 1):
            d = abs(segs[j][0] - segs[j + 1][0]) + abs(segs[j][1] - segs[j + 1][1])
            assert d == 1, f"gap between body segments at step {u}, j={j}"
        for x, y in segs:
            assert 0 <= x < W_G and 0 <= y < H_G

    css = []
    css.append(":root{" + "".join(f"--c{k}:{v};" for k, v in enumerate(theme["levels"])) + "}")
    css.append(f".c{{shape-rendering:geometricPrecision;stroke-width:1px;stroke:{theme['stroke']};}}")

    # Single shared discrete trajectory keyframes (integer steps only, steps(1,end))
    t_rules = []
    for u in range(M + 1):
        px, py = P[u % M]
        t_rules.append(f"{round(u * 100.0 / M, 6):.6f}%{{transform:translate({px * 16}px,{py * 16}px)}}")
    css.append(f"@keyframes track{{{''.join(t_rules)}}}")

    rects = []
    for y in range(H_G):
        for x in range(W_G):
            rects.append(f'<rect class="c" fill="var(--c{grid[y][x]})" x="{x * 16 + 2}" y="{y * 16 + 2}" width="12" height="12" rx="2.5"/>')

    # Round amber food berries
    for ci, kfs in sorted(cell_kf.items()):
        cx, cy = (ci % W_G) * 16 + 8, (ci // W_G) * 16 + 8
        name = f"f{ci}"
        rules = "".join(f"{round(u * 100.0 / M, 6):.6f}%{{opacity:{v}}}" for u, v in kfs)
        css.append(f"@keyframes {name}{{{rules}}}")
        init_op = kfs[0][1]
        rects.append(
            f'<circle data-ci="{ci}" cx="{cx}" cy="{cy}" r="4.2" fill="{theme["food"]}" '
            f'style="opacity:{init_op};animation:{name} {dur_s}s steps(1,end) infinite"/>'
        )

    # Fixed-length body: 12 equal squares, zero opacity popping, negative-delay shared track
    hr, hg, hb = theme["head_rgb"]
    tr, tg, tb = theme["tail_rgb"]
    total_dur_ms = int(round(M * STEP_MS))
    for j in range(BODY_LEN - 1, -1, -1):
        frac = j / (BODY_LEN - 1)
        r = round(hr + (tr - hr) * frac)
        g = round(hg + (tg - hg) * frac)
        b = round(hb + (tb - hb) * frac)
        delay_ms = -int(round((M - j) * STEP_MS))
        rects.append(
            f'<rect data-j="{j}" x="2" y="2" width="12" height="12" rx="2.5" fill="rgb({r},{g},{b})" '
            f'style="opacity:1;animation-name:track;animation-duration:{dur_s}s;animation-timing-function:steps(1,end);'
            f'animation-iteration-count:infinite;animation-delay:{delay_ms}ms"/>'
        )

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
    print(f"Wrote {out_path}: M={M}, dur={dur_s}s, coverage={len(set(P))}/{W_G * H_G}, bytes={len(svg.encode('utf-8'))}, foods={len(cell_kf)}, min_food_on_board={min(food_count)}, avg_food={sum(food_count)/len(food_count):.2f}")
    return {"M": M, "STEP_MS": STEP_MS, "BODY_LEN": BODY_LEN, "MIN_FOOD_DIST": MIN_FOOD_DIST, "W": W_G, "H": H_G}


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
