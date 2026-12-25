#!/usr/bin/env python3
"""A continuous contribution snake. Each day fades back independently after a bite.
The head and tail share a closed track. Growth happens only on the initial pass.
"""
import json
import os
import random
import urllib.request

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
REST_STEPS = L_MAX + 20  # Wait until the tail is well clear.
FADE_STEPS = 16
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


def sweep(width, height, seams, skip):
    """Join two-column loops at different heights, returning along the other side."""
    upper, lower = [], []
    pairs = set(range(0, skip, 2)) | set(range(skip + 1, height, 2))
    for i in range(width // 2):
        x = 2 * i
        left = seams[i - 1] if i else height - 1
        right = seams[i] if i < len(seams) else height - 1
        upper.extend((x, y) for y in range(left, -1, -1))
        for y in range(right + 1):
            upper.append((x + 1, y))
            # On odd boards the last column is covered by adjacent pairs.
            # Insert a two-cell detour in place of each paired vertical edge.
            if x + 2 == width - 1 and y in pairs:
                upper.extend(((x + 2, y), (x + 2, y + 1)))
        lower.extend((x, y) for y in range(left + 1, height))
        lower.extend((x + 1, y) for y in range(height - 1, right, -1))
    return upper + lower[::-1]


def plan_cycle(grid):
    """Cover every active day, including on a fully occupied odd-by-odd board."""
    width, height = len(grid[0]), len(grid)
    # Vary the turns without changing the route randomly on each daily rebuild.
    rng = random.Random(4242)
    seams = [rng.randrange(height - 1) for _ in range(width // 2 - 1)]
    skips = [height]
    mirror = False
    if width % 2 and height % 2:
        # A four-neighbour cycle always has even length. Skip an empty day
        # on either edge, or alternate two different omissions on dense grids.
        options = [(x, y) for x in (width - 1, 0) for y in range(0, height, 2)
                   if not grid[y][x]]
        if options:
            x, y = options[0]
            mirror = x == 0
            skips = [y]
        else:
            skips = [0, height - 1]

    path = []
    for skip in skips:
        path.extend(sweep(width, height, seams, skip))
    if mirror:
        path = [(width - 1 - x, y) for x, y in path]

    # Prefer a short approach to the first bite. Empty and full grids also loop.
    def active(step):
        x, y = path[step % len(path)]
        return bool(grid[y][x])

    start = next((i for i in range(len(path)) if active(i + 2)
                  and not any(active(t) for t in range(i - L0 + 1, i + 2))), 0)
    path = path[start:] + path[:start]
    visits = {}
    for i, (x, y) in enumerate(path):
        px, py = path[i - 1]
        assert abs(x - px) + abs(y - py) == 1
        assert all(path[i - j] != (x, y) for j in range(1, L_MAX))
        if grid[y][x]:
            visits.setdefault((x, y), []).append(i)
    assert len(visits) == sum(bool(level) for row in grid for level in row)
    for times in visits.values():
        # Include the interval from the last bite to the first one next lap.
        for a, b in zip(times, times[1:] + [times[0] + len(path)]):
            assert b - a > REST_STEPS + FADE_STEPS
    return path, visits


def food_frames(offsets, steps):
    """Run a cell's clock from its first bite. Only another bite can clear it."""
    frames = []
    for offset in offsets:
        bite = pct_str(offset, steps)
        cleared = pct_str(offset + REST_STEPS, steps)
        restored = pct_str(offset + REST_STEPS + FADE_STEPS, steps)
        frames.append(f"{bite}%,{cleared}%{{opacity:0}}"
                      f"{restored}%{{opacity:1;animation-timing-function:step-end}}")
    return "".join(frames) + "100%{opacity:1}"


def build_svg(grid, out_path, theme):
    W_G, H_G = len(grid[0]), len(grid)
    P, visits = plan_cycle(grid)
    bites = sorted(t for times in visits.values() for t in times)
    M = len(P)
    dur_s = round(M * STEP_MS / 1000.0, 3)

    print(f"Loop: {M} steps, {dur_s}s, {len(visits)} active days, {len(bites)} bites")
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
    # Neutral empty slots for all cells (static)
    for y in range(H_G):
        for x in range(W_G):
            rects.append(f'<rect class="c" fill="{theme["empty"]}" x="{x * 16 + 2}" y="{y * 16 + 2}" width="12" height="12" rx="2.5"/>')

    # All ordinary cells share the same fade. The delay sets each local clock.
    # For two sweeps, group cells with the same interval between visits.
    clocks = {}
    for (x, y), times in visits.items():
        offsets = tuple(t - times[0] for t in times)
        if offsets not in clocks:
            name = f"food{len(clocks)}"
            clocks[offsets] = name
            css.append(f"@keyframes {name}{{{food_frames(offsets, M)}}}")
        rects.append(
            f'<rect data-gx="{x}" data-gy="{y}" data-visit="{times[0]}" '
            f'x="{x*16+2}" y="{y*16+2}" width="12" height="12" rx="2.5" '
            f'fill="var(--c{grid[y][x]})" style="animation:{clocks[offsets]} '
            f'{dur_s}s ease-in-out {times[0]*STEP_MS}ms infinite"/>'
        )

    # Reveal one extra segment per bite until the snake is full length.
    hr, hg, hb = theme["head_rgb"]
    tr, tg, tb = theme["tail_rgb"]
    css.append("@keyframes grow{from{opacity:0}to{opacity:1}}")
    length = min(L_MAX, L0 + len(bites))
    for j in reversed(range(length)):
        frac = j / (L_MAX - 1)
        r = round(hr + (tr - hr) * frac)
        g = round(hg + (tg - hg) * frac)
        b = round(hb + (tb - hb) * frac)
        # Start each segment at the matching point on the previous lap.
        # Only the position repeats. Once revealed, a segment stays visible.
        delay_ms = (j - M) * STEP_MS
        motion = f"track {dur_s}s linear {delay_ms}ms infinite"
        if j >= L0:
            motion += f",grow {STEP_MS}ms linear {bites[j - L0]*STEP_MS}ms both"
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
        rects.append(f'<g data-j="{j}" style="animation:{motion}">{body}</g>')

    # One half-second ripple per visit, synchronized to the same lap.
    end_pct = round(100 * 0.5 / dur_s, 5)
    css.append(
        "@keyframes bite{0%{opacity:.95;transform:scale(.4)}"
        f"{end_pct}%,100%{{opacity:0;transform:scale(1.55)}}}}"
    )
    for u in bites:
        x, y = P[u]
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
