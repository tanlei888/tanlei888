#!/usr/bin/env python3
"""Custom contribution-grid snake: closed Hamiltonian loop, never leaves the grid."""
import json, os, sys, urllib.request

TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
LOGIN = os.environ.get("SNAKE_USER", "tanlei888")

THEMES = {
    "dist/github-contribution-grid-snake.svg": {
        "bg": "rgb(235 237 240)", "bg_var": "--c0",
        "levels": ["rgb(235 237 240)", "rgb(219 234 254)", "rgb(147 197 253)", "rgb(96 165 250)", "rgb(37 99 235)"],
        "snake": "rgb(37,99,235)", "stroke": "rgba(15,23,42,0.06)",
    },
    "dist/github-contribution-grid-snake-dark.svg": {
        "bg": "rgb(22 27 34)", "bg_var": "--c0",
        "levels": ["rgb(22 27 34)", "rgb(30 58 138)", "rgb(29 78 216)", "rgb(59 130 246)", "rgb(96 165 250)"],
        "snake": "rgb(96,165,250)", "stroke": "rgba(148,163,184,0.08)",
    },
}
LEVEL_MAP = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}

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

def hamiltonian_cycle(W, H):
    # W even, H odd -> closed cycle visiting every cell once, step = Manhattan distance 1
    path = [(c, 0) for c in range(W)]
    for idx, c in enumerate(range(W - 1, 0, -1)):
        rows = range(1, H) if idx % 2 == 0 else range(H - 1, 0, -1)
        for r in rows:
            path.append((c, r))
    for r in range(H - 1, 0, -1):
        path.append((0, r))
    assert len(path) == W * H, (len(path), W * H)
    assert len(set(path)) == W * H
    for i in range(len(path)):
        x1, y1 = path[i]
        x2, y2 = path[(i + 1) % len(path)]
        assert abs(x1 - x2) + abs(y1 - y2) == 1, (path[i], path[(i + 1) % len(path)])
    return path

def dot_keyframes(index_map, f_eat, bg, color):
    # Circle events: at f_eat -> bg (eaten); at (f_eat+0.22)%1 -> color (reappears)
    f_re = (f_eat + 0.22) % 1.0
    evs = sorted([(f_eat, bg), (f_re, color)])
    # Determine color active at t=0 (interval containing 0)
    cur = evs[-1][1]
    for t, col in evs:
        if t <= 0:
            cur = col
    # Build step-function stops using steps(1,end)
    stops = [(0.0, cur)]
    for t, col in evs:
        if t == 0.0:
            cur = col
            stops[0] = (0.0, col)
        else:
            stops.append((t, col))
    stops.sort(key=lambda x: x[0])
    # Merge with clean rounding, last stop at 100%
    rules = ",".join(f"{round(t*100,4):.4f}%{{fill:{col}}}" for t, col in stops)
    # Ensure animation covers to 100%
    last_col = stops[-1][1]
    if stops[-1][0] < 99.999:
        rules += f",100%{{fill:{last_col}}}"
    return rules, ("animation-timing-function:steps(1,end);")

def build_svg(weeks, out_path, theme):
    H = 7
    real_w = len(weeks)
    W = real_w if real_w % 2 == 0 else real_w + 1
    grid = [[0] * W for _ in range(H)]
    for wi, wk in enumerate(weeks):
        for di, d in enumerate(wk["contributionDays"][:H]):
            grid[di][wi] = LEVEL_MAP.get(d["contributionLevel"], 0)

    cyc = hamiltonian_cycle(W, H)
    N = len(cyc)
    idx_of = {pos: i for i, pos in enumerate(cyc)}
    L = 6
    DUR = round(N * 0.095, 1)  # ~10.5 cells/sec

    css_vars = f"--c0:{theme['levels'][0]};" + "".join(f"--c{k}:{v};" for k, v in enumerate(theme["levels"]))
    style = f":root{{{css_vars}--cs:{theme['snake']};--cb:{theme['stroke']}}}"
    style += f".c{{shape-rendering:geometricPrecision;stroke-width:1px;stroke:var(--cb);width:12px;height:12px;animation-duration:{DUR}s;animation-iteration-count:infinite;animation-timing-function:linear;}}"
    style += f".s{{fill:var(--cs);animation:{DUR}s linear infinite;}}"

    # Dot styles & rects (all dots use level fill default or keyframes if eaten on head path)
    rects = []
    anim_idx = 0
    level_positions = {}
    for r in range(H):
        for c in range(W):
            lv = grid[r][c]
            level_positions.setdefault(lv, []).append((c, r))

    # Assign keyframes per unique (level, eat_pos) pair
    kf_map = {}
    for lv in range(0, 5):
        color = theme["levels"][lv]
        bg = theme["levels"][0]
        for (c, r) in level_positions.get(lv, []):
            if lv == 0:
                rects.append(f'<rect class="c" style="fill:{color}" x="{c*16+2}" y="{r*16+2}" rx="2" ry="2"/>')
            else:
                key = (lv, idx_of[(c, r)])
                if key not in kf_map:
                    rules, extra = dot_keyframes(idx_of, key[1] / N, bg, color)
                    kf_map[key] = (f"kf{len(kf_map)}", rules, extra)
                name = kf_map[key][0]
                rects.append(f'<rect class="c" style="fill:{color};animation-name:{name}" x="{c*16+2}" y="{r*16+2}" rx="2" ry="2"/>')

    kf_css = []
    for key, (name, rules, extra) in kf_map.items():
        kf_css.append(f"@keyframes {name}{{{rules}}}")
    # Apply timing function via class
    style += f".c{{animation-timing-function:steps(1,end);}}"

    # Snake segments: seg j is j steps behind head along cycle; interpolate smoothly step to step
    seg_sizes = [(14.6, 0.7, 4.6), (13.4, 1.3, 4.2), (12.2, 1.9, 3.8), (11.2, 2.4, 3.5), (10.2, 2.9, 3.2), (9.2, 3.4, 2.9)]
    for j in range(L):
        rules = []
        for k in range(N + 1):
            x, y = cyc[(k - j) % N]
            t_pct = round(k * 100.0 / N, 4)
            rules.append(f"{t_pct:.4f}%{{transform:translate({x*16}px,{y*16}px)}}")
        style += f"@keyframes s{j}{{{','.join(rules)}}}"
        w, off, rx = seg_sizes[j]
        op = round(1.0 - j * 0.09, 2)
        rects.append(f'<rect class="s" style="animation-name:s{j};opacity:{op}" x="{off}" y="{off}" width="{w}" height="{w}" rx="{rx}"/>')

    svg_w, svg_h = W * 16, H * 16
    svg = (f'<svg viewBox="0 0 {svg_w} {svg_h}" width="{svg_w}" height="{svg_h}" xmlns="http://www.w3.org/2000/svg">'
           f'<desc>Generated with custom closed-loop snake generator</desc>'
           f'<style>{style}{"".join(kf_css)}</style>'
           + "".join(rects) + '</svg>')
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"Wrote {out_path}: grid {W}x{H}, cycle {N} cells, {L} segments, dur {DUR}s, {len(svg)} bytes")

if __name__ == "__main__":
    weeks = fetch_weeks()
    for path, th in THEMES.items():
        build_svg(weeks, path, th)