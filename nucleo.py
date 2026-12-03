"""
nucleo.py  -  lógica pura de PAC-RITMO (no depende de pygame)

  * Búsquedas: BFS (patrulla) y A* (huida).
  * Geometría de las formas (plano, cilindro, esfera, cubo) y matrices/cuaterniones de cámara.
  * Paletas de color: las decide la CANCIÓN y la IA (nada de arcoíris que gira solo).
  * Generador de mapas a partir de las características de la canción.
  * SceneAI: en cada compás decide, según la música, el MAPA, la FORMA (2D/3D), los COLORES y la
    FORMA y el COMPORTAMIENTO de los fantasmas.
  * Biblioteca de canciones (JSON): catálogo de canciones y artistas.
"""
import math
import random
import heapq
import json
import os
import colorsys
from collections import deque

GW, GH = 16, 8
DIRS4 = [(1, 0), (-1, 0), (0, 1), (0, -1)]

PLANE, CYL, SPHERE, CUBE = range(4)
NAMES = ["PLANO 2D", "CILINDRO", "ESFERA", "CUBO"]
VNAMES = ["plano", "cilindro", "esfera", "cubo"]
WRAP_V = [True, False, False, False]          # ¿se puede cruzar arriba/abajo?


# =================================================================== VELOCIDAD DE JUEGO
# Pasos de una celda por segundo. No dependen de la música ni del BPM.
def difficulty_motion(mode, skill=.5, perf=.5):
    if mode == "FÁCIL":
        return 3.8, .58
    if mode == "NORMAL":
        return 5.4, .72
    if mode == "DIFÍCIL":
        pressure = .7 * max(0., min(1., skill)) + .3 * max(0., min(1., perf))
        return 6.8 + 1.8 * pressure, .84 + .09 * pressure
    return 4.2, .62  # tutorial


class DifficultyClock:
    """Integra pasos en segundos reales; conserva la fase entre pistas de una playlist."""
    def __init__(self, mode, skill=.5, perf=.5):
        self.rate, _ = difficulty_motion(mode, skill, perf)
        self.phase = 0.

    def advance(self, mode, skill, perf, elapsed):
        elapsed = max(0., min(.5, elapsed))
        target, _ = difficulty_motion(mode, skill, perf)
        # Suavizado solo cuando cambia la habilidad; fácil y normal permanecen fijos.
        k = -math.expm1(-elapsed / .65)
        integral = target * elapsed + (self.rate - target) * .65 * k
        self.rate += (target - self.rate) * k
        self.phase += integral
        steps = int(self.phase + 1e-9)
        self.phase = max(0., self.phase - steps)
        return steps


# =================================================================== BÚSQUEDAS
def neighbors(walls, c, wv=False, seam=True):
    """Celdas libres vecinas. En X siempre se envuelve (si seam); en Y solo si la forma lo permite."""
    x, y = c
    out = []
    for dx, dy in DIRS4:
        nx, ny = x + dx, y + dy
        if nx < 0 or nx >= GW:
            if not seam:
                continue
            nx %= GW
        if ny < 0 or ny >= GH:
            if not wv:
                continue
            ny %= GH
        if not walls[ny][nx]:
            out.append((nx, ny))
    return out


def wdist(a, b, wv=False):
    """Distancia Manhattan con envoltura (heurística admisible para A*)."""
    dx = abs(a[0] - b[0])
    dx = min(dx, GW - dx)
    dy = abs(a[1] - b[1])
    if wv:
        dy = min(dy, GH - dy)
    return dx + dy


def bfs_dist(walls, start, wv=False, seam=True):
    dist = {start: 0}
    q = deque([start])
    while q:
        c = q.popleft()
        for n in neighbors(walls, c, wv, seam):
            if n not in dist:
                dist[n] = dist[c] + 1
                q.append(n)
    return dist


def connected_strict(walls):
    """Conectado SIN usar el borde izq/der: lo está en cualquier forma."""
    floors = [(x, y) for y in range(GH) for x in range(GW) if not walls[y][x]]
    return bool(floors) and len(bfs_dist(walls, floors[0], False, seam=False)) == len(floors)


def bfs_patrullar(walls, inicio, wv, visited, avoid=()):
    """BÚSQUEDA CIEGA (BFS): ruta a la celda NO visitada más cercana; si ya visitó todo,
    olvida y empieza otra ronda (nunca se atasca)."""
    for _ in range(2):
        prev = {inicio: None}
        q = deque([inicio])
        while q:
            c = q.popleft()
            if c != inicio and c not in visited and c not in avoid:
                path = []
                while c != inicio:
                    path.append(c)
                    c = prev[c]
                return path[::-1]
            ns = neighbors(walls, c, wv)
            random.shuffle(ns)
            for n in ns:
                if n not in prev:
                    prev[n] = c
                    q.append(n)
        visited.clear()
        visited.add(inicio)
    return []


def astar(walls, start, goal, wv, extra=None):
    if start == goal:
        return []
    heap = [(wdist(start, goal, wv), 0, start)]
    best = {start: 0}
    prev = {}
    done = set()
    while heap:
        _, gc, c = heapq.heappop(heap)
        if c in done:
            continue
        if c == goal:
            path = []
            while c != start:
                path.append(c)
                c = prev[c]
            return path[::-1]
        done.add(c)
        for n in neighbors(walls, c, wv):
            cost = gc + 1 + (extra(n) if extra else 0)
            if cost < best.get(n, 1e9):
                best[n] = cost
                prev[n] = c
                heapq.heappush(heap, (cost + wdist(n, goal, wv), cost, n))
    return []


def astar_huir(walls, fantasma, jugador, wv, danger=4, dp=None, heat=None, hw=0.0):
    """BÚSQUEDA HEURÍSTICA (A*) para HUIR del jugador:
    1) distancias reales por el laberinto (BFS) del jugador (dp) y del fantasma (dg);
    2) meta = celda lejos del jugador, a la que el fantasma llegue ANTES que él y con salidas;
    3) ruta A* hasta esa meta que evita pasar cerca del jugador.
    APRENDIZAJE: 'heat' es el mapa de calor (0..1) de por dónde suele ir el jugador; con hw>0 los
    fantasmas prefieren huir hacia donde TÚ casi nunca vas."""
    dp = dp or bfs_dist(walls, jugador, wv)
    dg = bfs_dist(walls, fantasma, wv)
    use_h = heat is not None and hw > 0
    mejor, mejor_s = None, -1e9
    for c, dgc in dg.items():
        dpc = dp.get(c, 40)
        s = dpc + 2.0 * min(len(neighbors(walls, c, wv)), 4) - 0.3 * dgc + (0 if dpc > dgc else -8)
        if use_h:
            s -= hw * 4.0 * heat[c[1]][c[0]]
        if s > mejor_s:
            mejor, mejor_s = c, s
    if mejor is None or mejor == fantasma:
        return []
    return astar(walls, fantasma, mejor, wv,
                 extra=lambda c: 3 * max(0, danger - dp.get(c, 99)) + (hw * 2.0 * heat[c[1]][c[0]] if use_h else 0.0))


class PlayerModel:
    """La IA APRENDE de cómo juegas (durante la partida y entre partidas):
       - mapa de calor: por dónde sueles moverte (los fantasmas huyen hacia donde NO vas);
       - nivel (skill 0..1): puntos por segundo, fantasmas atrapados seguidos y qué tan cerca los persigues;
       - con tu nivel adapta velocidad, astucia y errores de los fantasmas, y cuántos ítems de ayuda suelta."""

    def __init__(self, prior=0.5, games=0, strength=1.0):
        self.skill, self.last_skill = prior, prior
        self.games, self.strength = games, strength
        self.heat = [[0.0] * GW for _ in range(GH)]
        self.steps, self.catch_times, self.last_lesson = 0, [], -99.0

    def visit(self, x, y):
        self.heat[y][x] += 1.0
        self.steps += 1

    def on_catch(self, now):
        self.catch_times.append(now)

    def on_bar(self, now, bar_sec, bar_pts, near_dist):
        for row in self.heat:                                   # olvida poco a poco lo antiguo
            for x in range(GW):
                row[x] *= 0.94
        rate = min(1.0, (bar_pts / max(0.1, bar_sec)) / 150.0)
        self.catch_times = [t for t in self.catch_times if now - t < 20.0]
        catch = min(1.0, len(self.catch_times) / 3.0)
        pressure = 1.0 - min(1.0, near_dist / 8.0)
        target = 0.4 * rate + 0.4 * catch + 0.2 * pressure
        self.skill = max(0.0, min(1.0, self.skill + (target - self.skill) * 0.10 * self.strength))

    @property
    def dev(self):
        return (self.skill - 0.5) * 2.0 * self.strength

    @property
    def speed_mult(self):          # <1 = fantasmas más rápidos
        return 1.0 - 0.28 * self.dev

    @property
    def aware_add(self):
        return int(round(3 * self.dev))

    @property
    def error_mult(self):
        return 1.0 - 0.6 * self.dev

    @property
    def danger_add(self):
        return int(round(1.5 * self.dev))

    @property
    def item_mult(self):           # >1 = ítems más espaciados (juegas bien); <1 = más seguidos (apuros)
        return 1.0 + 0.6 * self.dev

    @property
    def density_add(self):
        return 0.05 * self.dev

    @property
    def heat_weight(self):         # cuánto confían los fantasmas en lo que aprendieron de ti
        return min(1.0, self.steps / 120.0) * (0.5 + 0.5 * self.strength)

    def heat_norm(self):
        mx = max(max(r) for r in self.heat)
        if mx <= 0 or self.heat_weight <= 0:
            return None
        return [[v / mx for v in r] for r in self.heat]

    def lesson(self, now):
        """Algo que la IA aprendió de ti (o None). Se muestra en pantalla."""
        if self.steps < 80 or now - self.last_lesson < 40:
            return None
        tot = sum(sum(r) for r in self.heat) + 1e-9
        left = sum(self.heat[y][x] for y in range(GH) for x in range(GW // 2)) / tot
        top = sum(self.heat[y][x] for y in range(GH // 2) for x in range(GW)) / tot
        out = []
        if left > 0.62:
            out.append(("sueles ir por la izquierda", "los fantasmas huirán a la derecha"))
        elif left < 0.38:
            out.append(("sueles ir por la derecha", "los fantasmas huirán a la izquierda"))
        if top > 0.62:
            out.append(("sueles ir por arriba", "los fantasmas huirán hacia abajo"))
        elif top < 0.38:
            out.append(("sueles ir por abajo", "los fantasmas huirán hacia arriba"))
        if self.skill > self.last_skill + 0.08:
            out.append(("estás mejorando", "subo la velocidad y la astucia de los fantasmas"))
        elif self.skill < self.last_skill - 0.08:
            out.append(("te veo en apuros", "los fantasmas se relajan y traigo más ítems"))
        if not out:
            return None
        self.last_lesson, self.last_skill = now, self.skill
        return random.choice(out)


# =================================================================== GEOMETRÍA
def _norm(v):
    l = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
    return (v[0] / l, v[1] / l, v[2] / l)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def surf(shape, uu, vv):
    """Punto 3D y normal exterior de la celda (uu, vv). Convención: e_u x e_v = -normal."""
    a = 2 * math.pi * uu / GW
    if shape == PLANE:
        return ((uu / GW - 0.5) * 13.0, (vv / GH - 0.5) * 6.5, 0.0), (0.0, 0.0, -1.0)
    if shape == CYL:
        R = 2.6
        ca, sa = math.cos(a), math.sin(a)
        return (R * ca, (vv / GH - 0.5) * 6.0, R * sa), (ca, 0.0, sa)
    phi = math.pi * vv / GH
    d = (math.sin(phi) * math.cos(a), -math.cos(phi), math.sin(phi) * math.sin(a))
    if shape == SPHERE:
        return (3.0 * d[0], 3.0 * d[1], 3.0 * d[2]), d
    n = 6                                   # CUBO (superelipsoide)
    k = sum(abs(c) ** n for c in d) ** (1.0 / n) or 1.0
    p = tuple(3.0 * c / k for c in d)
    g = tuple(math.copysign(abs(c) ** (n - 1), c) for c in d)
    return p, _norm(g)


def blend_surf(sa, sb, m, uu, vv):
    pa, na = surf(sa, uu, vv)
    if m <= 0:
        return pa, na
    pb, nb = surf(sb, uu, vv)
    p = tuple(pa[i] + (pb[i] - pa[i]) * m for i in range(3))
    n = tuple(na[i] + (nb[i] - na[i]) * m for i in range(3))
    return p, _norm(n)


def frame_at(sa, sb, m, uu, vv):
    """Base ortonormal de la superficie en (uu, vv): e1=+u, e2=+v, e3=-normal. Como matriz de
    cámara deja +u a la derecha, +v hacia abajo y al jugador de frente."""
    e = 0.05
    p1, _ = blend_surf(sa, sb, m, uu + e, vv)
    p0, _ = blend_surf(sa, sb, m, uu - e, vv)
    q1, _ = blend_surf(sa, sb, m, uu, vv + e)
    q0, _ = blend_surf(sa, sb, m, uu, vv - e)
    e1 = _norm((p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]))
    ev = (q1[0] - q0[0], q1[1] - q0[1], q1[2] - q0[2])
    d = _dot(ev, e1)
    e2 = _norm((ev[0] - d * e1[0], ev[1] - d * e1[1], ev[2] - d * e1[2]))
    return (e1, e2, _cross(e1, e2))


IDENT = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def Rx(a):
    c, s = math.cos(a), math.sin(a)
    return ((1, 0, 0), (0, c, -s), (0, s, c))


def Ry(a):
    c, s = math.cos(a), math.sin(a)
    return ((c, 0, s), (0, 1, 0), (-s, 0, c))


def Rz(a):
    c, s = math.cos(a), math.sin(a)
    return ((c, -s, 0), (s, c, 0), (0, 0, 1))


def mmul(A, B):
    return tuple(tuple(sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def mvec(M, p):
    return (M[0][0] * p[0] + M[0][1] * p[1] + M[0][2] * p[2],
            M[1][0] * p[0] + M[1][1] * p[1] + M[1][2] * p[2],
            M[2][0] * p[0] + M[2][1] * p[1] + M[2][2] * p[2])


def quat_from_mat(m):
    t = m[0][0] + m[1][1] + m[2][2]
    if t > 0:
        s = math.sqrt(t + 1) * 2
        return (0.25 * s, (m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s)
    if m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1 + m[0][0] - m[1][1] - m[2][2]) * 2
        return ((m[2][1] - m[1][2]) / s, 0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s)
    if m[1][1] > m[2][2]:
        s = math.sqrt(1 + m[1][1] - m[0][0] - m[2][2]) * 2
        return ((m[0][2] - m[2][0]) / s, (m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s)
    s = math.sqrt(1 + m[2][2] - m[0][0] - m[1][1]) * 2
    return ((m[1][0] - m[0][1]) / s, (m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s)


def mat_from_quat(q):
    w, x, y, z = q
    return ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
            (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))


def qnlerp(a, b, t):
    if sum(x * y for x, y in zip(a, b)) < 0:
        b = tuple(-x for x in b)
    q = tuple(x + (y - x) * t for x, y in zip(a, b))
    l = math.sqrt(sum(x * x for x in q)) or 1.0
    return tuple(x / l for x in q)


def shade(c, k):
    return (max(0, min(255, int(c[0] * k))), max(0, min(255, int(c[1] * k))), max(0, min(255, int(c[2] * k))))


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# =================================================================== PALETAS (las decide la música)
def _hsv(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return (int(r * 255), int(g * 255), int(b * 255))


def make_palette(h1, h2, sat, val):
    """h1 = color del mundo, h2 = color de los fantasmas (y de los acentos)."""
    line = _hsv(h1, sat, val)
    return dict(bg=_hsv(h1, 0.85, 0.035), floor=_hsv(h1, 0.9, 0.10), line=line, wall=_hsv(h1, sat * 0.55, 1.0),
                line2=_hsv(h2, sat, 1.0), dot=_hsv(h1, 0.30, 1.0), ring=_hsv(h1, sat, 0.55), accent=line,
                player=(255, 236, 90),
                ghosts=[_hsv(h2 + d, 0.85, 1.0) for d in (0, 0.05, -0.05, 0.1, -0.1)])


def lerp_pal(a, b, t):
    out = {}
    for k in a:
        out[k] = [mix(x, y, t) for x, y in zip(a[k], b[k])] if k == "ghosts" else mix(a[k], b[k], t)
    return out


# =================================================================== FANTASMAS (forma y comportamiento)
FAMILIES = {"clásicos": ["classic", "classic", "classic"], "geométricos": ["hex", "diamond", "tri"],
            "espinas": ["square", "star", "star"], "orbes": ["orb", "orb", "orb"]}
# El nivel de intensidad de la canción (0..3) decide cómo actúan: speed = beats por paso.
PROFILES = [dict(name="tranquilos", speed=1.5, aware=6, error=0.20, danger=2),
            dict(name="alertas", speed=1.1, aware=8, error=0.10, danger=3),
            dict(name="veloces", speed=0.85, aware=10, error=0.04, danger=4),
            dict(name="frenéticos", speed=0.70, aware=12, error=0.0, danger=6)]


def pick_family(feats, level, rng):
    lv = level / 3.0
    w = [1.6 - lv, 1.0 + lv * feats["bass"] * 2, 0.3 + lv * 2 * feats["high"], 1.0 + (1 - lv) * (1 - feats["bass"])]
    return rng.choices(list(FAMILIES), weights=w)[0]


# =================================================================== MAPAS
STYLES = ["pilares", "pasillos", "anillos", "diagonales", "caos"]


def ensure_connected(walls, rng):
    free = [[0] * GW for _ in range(GH)]
    for _ in range(300):
        floors = [(x, y) for y in range(GH) for x in range(GW) if not walls[y][x]]
        comp, cid = {}, 0
        for f in floors:
            if f in comp:
                continue
            for c in bfs_dist(walls, f, False, seam=False):
                comp[c] = cid
            cid += 1
        if cid <= 1:
            break
        cand = []
        for y in range(GH):
            for x in range(GW):
                if walls[y][x]:
                    ids = {comp[n] for n in neighbors(free, (x, y), False, False) if n in comp}
                    if len(ids) >= 2:
                        cand.append((x, y))
        if not cand:
            cand = [(x, y) for y in range(GH) for x in range(GW) if walls[y][x]]
        x, y = rng.choice(cand)
        walls[y][x] = 0
    return walls


def gen_map(style, density, rng):
    """Mitad izquierda 8x8 según el estilo + espejo = 16x8, siempre conectado."""
    h = [[0] * 8 for _ in range(GH)]
    d = max(0.05, min(0.5, density))
    if style == "pilares":
        for y in range(1, GH - 1, 2):
            for x in range(1, 8, 2):
                if rng.random() < d * 2.6:
                    h[y][x] = 1
                    if x + 1 < 8 and rng.random() < 0.5:
                        h[y][x + 1] = 1
    elif style == "pasillos":
        for y in range(1, GH - 1, 2):
            x = rng.randrange(0, 3)
            while x < 8:
                ln = rng.randint(2, 4)
                if rng.random() < d * 3.0:
                    for k in range(ln):
                        if x + k < 8:
                            h[y][x + k] = 1
                x += ln + rng.randint(1, 2)
    elif style == "anillos":
        m = rng.choice([1, 2])
        for x in range(m, 8):
            h[m][x] = h[GH - 1 - m][x] = 1
        for y in range(m, GH - m):
            h[y][m] = 1
        ring = [(x, y) for y in range(GH) for x in range(8) if h[y][x]]
        for x, y in rng.sample(ring, min(len(ring), int(3 + (0.5 - d) * 8))):
            h[y][x] = 0
    elif style == "diagonales":
        k, o = rng.choice([3, 4]), rng.randrange(4)
        for y in range(GH):
            for x in range(8):
                if (x + y + o) % k == 0 and rng.random() < 0.45 + d:
                    h[y][x] = 1
    else:
        for y in range(GH):
            for x in range(8):
                if rng.random() < d:
                    h[y][x] = 1
    return ensure_connected([row + row[::-1] for row in h], rng)


def pick_style(feats, intensity, rng):
    w = [1 + 3 * feats["bass"], 1 + 1.5 * feats["bass"] + 0.5 * intensity, 1.2 + (1 - feats["high"]) * 1.5,
         1 + 3 * feats["high"], 0.2 + 1.8 * intensity]
    return rng.choices(STYLES, weights=w)[0]


# =================================================================== IA DE ESCENA
BG_STYLES = ["túnel", "horizonte", "ecualizador", "estrellas", "ondas"]
FX_MODES = ["eco", "mosaico", "espejo", "órbita"]


def seg_feats(seg, song):
    """Rasgos de ESTA sección (no de toda la canción), en la misma escala que song.feats."""
    return dict(bass=min(1.0, seg["bassr"] * 2.0), high=min(1.0, seg["bright"] * 2.0), rate=song.feats["rate"])


def pick_bg(seg, surge, rng):
    """Fondo animado según la sección: graves -> túnel, agudos -> estrellas, calma -> ondas..."""
    lv = seg["level"] / 3.0
    w = [1.0 + 2.0 * seg["bassr"] + 0.5 * lv,
         1.2 + 0.8 * (1 - seg["bright"]) + (0.8 if seg["level"] == 2 else 0.0),
         0.5 + 2.5 * (1.0 if surge else lv) + lv,
         0.7 + 2.2 * seg["bright"],
         0.2 + 1.8 * (1 - lv)]
    return rng.choices(BG_STYLES, weights=w)[0]


def pick_fx(seg, rng):
    """Cómo se MULTIPLICA la escena hacia el fondo en las partes muy movidas."""
    return rng.choices(FX_MODES, weights=[1 + seg["bassr"], 0.8 + seg["bright"], 0.9 + 0.5 * seg["bassr"], 1.0])[0]


class SceneAI:
    """Escucha la canción y, en cada compás (4 beats), decide:
         MAPA, FORMA (2D <-> 3D), COLORES, FONDO, EFECTO DE MULTIPLICAR y FANTASMAS (forma + conducta).
    - Secciones y drops (según el análisis) -> cambios grandes.
    - PARTES MUY MOVIDAS (surges) -> el mapa y la forma cambian sin parar, los colores derivan y la
      escena se multiplica en el fondo; al calmarse todo vuelve a la normalidad."""

    def __init__(self, song, shapes, seed):
        self.song, self.shapes = song, shapes
        self.rng = random.Random(seed + 99)
        self.hue_off = (seed % 997) / 997.0
        self.dir = 1 if seed % 2 else -1
        self.cur_level, self.cur_seg = song.level_at(0.0), song.segment_idx(0.0)
        self.last_shape = self.last_event = self.last_map = 0
        self.surge_on, self.fx_on, self.fx_until, self.fx_mode, self.walk = False, False, 0, "eco", 0.0
        self.biome_rng = random.Random(seed + 177)
        seg = song.segment_at(0.)
        if song.segments:
            weights = [max(.001,x["t1"]-x["t0"]) for x in song.segments]
            seg={k:sum(x[k]*w for x,w in zip(song.segments,weights))/sum(weights) for k in ("bassr","bright","busy","energy","level")}
        self.biome = self.choose_biome(seg, seg["level"])
        self.last_biome = 0
        self.decision, self.reason, self.age = "Escenario: " + self.biome, "según el ritmo y el espectro", 0.0

    def choose_biome(self, seg, level, exclude=None):
        sf = seg_feats(seg, self.song)
        names = ["lava", "hielo", "bosque", "ciudad", "mar", "desierto", "cosmos"]
        weights = [0.4 + 3*sf["bass"] + level*.6, 0.6 + 3*sf["high"], 0.6 + 3*max(0.0, 1-(sf["bass"]+sf["high"])/2) + (3-level)*.4, 1.1 + 2*seg["busy"], 1.2 + 2*(1-sf["bass"]) + sf["high"], .8+2*seg["busy"]+sf["bass"], .9+2*sf["high"]+2*(1-seg["busy"])]
        if exclude in names:
            weights[names.index(exclude)] = 0
        return self.biome_rng.choices(names, weights=weights)[0]

    def tick(self, dt):
        self.age += dt

    def _set(self, d, r):
        self.decision, self.reason, self.age = d, r, 0.0

    def palette_for(self, level, boost=0.0):
        f = self.song.feats
        base = (0.92 + 0.55 * f["high"] - 0.15 * f["bass"] + self.hue_off * 0.6) % 1.0
        h1 = base + (0, 0.07, 0.16, 0.30)[level] * self.dir + boost
        theme = {"lava": (0.04, 0.10), "hielo": (0.56, 0.49), "bosque": (0.34, 0.23), "ciudad": (0.78, 0.60), "mar": (0.53, 0.69), "desierto": (.10,.83), "cosmos": (.72,.52)}[self.biome]
        pal = make_palette(theme[0] + 0.17*math.sin(h1*6.28) + level*.045, theme[1] + boost*.18, 0.68, 0.76 + .06*level)
        pal["accent"] = (202,64,222)
        pal["ghosts"] = [(126,245,166),(255,219,83),(91,192,255),(247,105,180),(194,146,255)]
        return pal

    def initial(self):
        lv = self.cur_level
        sf = seg_feats(self.song.segment_at(0.0), self.song)
        return (pick_style(sf, lv / 3.0, self.rng), self.palette_for(lv),
                pick_family(sf, lv, self.rng))

    def initial_bg(self):
        return pick_bg(self.song.segment_at(0.0), False, self.rng)

    def on_bar(self, beat, t, shape_now, perf, bpm=None):
        s, rng, acts = self.song, self.rng, []
        bpm = s.tempo_at(t) if bpm is None else bpm
        bar = 4 * 60.0 / bpm
        seg, si, lvl = s.segment_at(t), s.segment_idx(t), s.level_at(t)
        sf = seg_feats(seg, s)
        surge = s.in_surge(t)
        drop = s.drop_between(max(0,t-30.0/bpm), t + bar)
        sect = si != self.cur_seg
        went_up = lvl > self.cur_level
        self.cur_seg, self.cur_level = si, lvl
        event = "¡drop!" if drop else ("cambia la sección" if sect else None)
        periodic = beat - self.last_map >= (12 if lvl >= 2 else 16)

        # ---- PARTES MUY MOVIDAS: entrar / salir
        if surge and not self.surge_on:
            self.surge_on = True
            acts += [("note", "Parte muy movida: cambia el mapa, el fondo permanece.")]
            self._set("¡Parte muy movida!", "mapa y forma siguen la energía musical")
        elif not surge and self.surge_on:
            self.surge_on = False
            self._set("Se calma la música", "todo vuelve a la normalidad")
        if drop and not surge:
            self.fx_until = beat + 8                    # el drop multiplica la escena durante 2 compases
        want_fx = surge or beat < self.fx_until
        if want_fx != self.fx_on:
            self.fx_on = want_fx
            if want_fx:
                self.fx_mode = pick_fx(seg, rng)
            acts.append(("fx", want_fx, self.fx_mode, "parte muy movida" if surge else ("¡drop!" if want_fx else "se calma")))

        # ---- MAPA y COLORES
        if surge:
            if beat - self.last_map >= 4:               # un mapa nuevo en cada compás
                style = pick_style(sf, 1.0, rng)
                self.walk = (self.walk + 0.07) % 1.0
                acts += [("map", style, "parte muy movida"),
                         ("palette", self.palette_for(max(lvl, 2), self.walk), "parte muy movida")]
                if beat - self.last_event >= 16:
                    acts.append(("ghosts", pick_family(sf, 3, rng), PROFILES[3]["name"], "parte muy movida"))
                    self.last_event = beat
                self.last_map = beat
        elif (event and beat - self.last_event >= 6) or periodic:
            reason = event or "cambio de compás"
            style = pick_style(sf, min(1., .8*lvl/3. + .2*(bpm-55.)/155.), rng)
            fam = pick_family(sf, lvl, rng)
            acts += [("map", style, reason), ("palette", self.palette_for(lvl, 0.12 if drop else 0.0), reason),
                     ("ghosts", fam, PROFILES[lvl]["name"], reason)]
            self.last_event = self.last_map = beat
            self._set(f"Mapa {style} · fantasmas {fam}", f"{reason} · son {PROFILES[lvl]['name']}")

        # ---- FORMA (2D <-> 3D)
        gap = (12 if perf < .35 else 8) if surge else 12
        if beat - self.last_shape >= gap and len(self.shapes) > 1:
            go3d, why = None, ""
            if surge:
                go3d, why = (shape_now == PLANE) or rng.random() < 0.5, "parte muy movida"
            elif drop or (event and went_up):
                go3d, why = True, "sube la energía"
            elif event and not went_up:
                go3d, why = False, "baja la energía"
            elif shape_now != PLANE and perf < 0.2:
                go3d, why = False, "te veo perdido: vuelvo a 2D"
            elif beat - self.last_shape >= 32:
                go3d, why = (shape_now == PLANE), "cambio rítmico"
            target = None
            if go3d and shape_now == PLANE:
                candidates = [x for x in self.shapes if x != PLANE]
                weights = {CYL:1, SPHERE:1+3*sf["high"], CUBE:1+3*sf["bass"]}
                target = rng.choices(candidates, weights=[weights[x] for x in candidates])[0]
            elif go3d and shape_now != PLANE and beat - self.last_shape >= (8 if surge else 24):
                target = rng.choice([x for x in self.shapes if x not in (PLANE, shape_now)])
            elif go3d is False and shape_now != PLANE:
                target = PLANE
            if target is not None:
                acts.append(("shape", target, why))
                self.last_shape = beat
                if not surge:
                    self._set("Forma: " + NAMES[target], why)
        return acts


# =================================================================== BIBLIOTECA
BASE = os.path.dirname(os.path.abspath(__file__))
LIB_FILE = os.path.join(BASE, "biblioteca_ritmo.json")
SONG_DIR = os.path.join(BASE, "canciones")
COVER_DIR = os.path.join(BASE, "portadas")

DIFFICULTIES = ("FÁCIL", "NORMAL", "DIFÍCIL")
SKINS = ("", "geométricos", "espinas", "orbes")


def _entry(p):
    return dict(path=os.path.abspath(p), best=0, grade="")


def load_lib():
    lib = dict(mi_musica=[], latency=0.0, excluded=[])
    try:
        with open(LIB_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            lib.update(data)
    except (OSError, ValueError):
        pass
    # Migración de bibliotecas anteriores: conservar canciones y puntuaciones,
    # no sus categorías ni sus reglas especiales antiguas.
    old = list(lib.get("mi_musica") or []) + list(lib.pop("circuito", []) or [])
    extra = lib.pop("derezzed", None)
    if extra:
        old.append(extra)
    entries = {}
    for e in old:
        if isinstance(e, dict) and isinstance(e.get("path"), str):
            path = os.path.abspath(os.path.expanduser(e["path"]))
            if os.path.isfile(path):
                if path not in entries or e.get("best", 0) > entries[path].get("best", 0):
                    entries[path] = dict(e, path=path)
    os.makedirs(SONG_DIR, exist_ok=True)
    os.makedirs(COVER_DIR, exist_ok=True)
    excluded = set(lib.get("excluded") or [])
    for folder, dirs, files in os.walk(SONG_DIR):
        dirs.sort(key=str.casefold)
        for fn in sorted(files, key=str.casefold):
            path = os.path.abspath(os.path.join(folder, fn))
            if fn.lower().endswith(".mp3") and path not in excluded:
                entries.setdefault(path, _entry(path))
    lib["mi_musica"] = [e for p, e in entries.items() if p not in excluded]
    return lib


def save_lib(lib):
    try:
        tmp = LIB_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(lib, f, ensure_ascii=False, indent=2)
        os.replace(tmp, LIB_FILE)
    except OSError as e:
        print("No se pudo guardar la biblioteca:", e)


def add_song(lib, path):
    path = os.path.abspath(os.path.expanduser(path))
    if not path.lower().endswith(".mp3") or not os.path.isfile(path):
        return "Elige un archivo .mp3 existente"
    if any(e["path"] == path for e in lib["mi_musica"]):
        return "Esa canción ya está en la lista"
    lib["excluded"] = [p for p in lib.get("excluded", []) if p != path]
    lib["mi_musica"].append(_entry(path))
    save_lib(lib)
    return "Canción añadida"


def remove_song(lib, entry):
    lib["mi_musica"].remove(entry)
    lib.setdefault("excluded", []).append(entry["path"])
    save_lib(lib)


def search_key(text):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", str(text).casefold()) if not unicodedata.combining(c))


def song_info(path):
    """Lee etiquetas reales sin decodificar la canción completa. No inventa créditos."""
    stem = os.path.splitext(os.path.basename(path))[0]
    info = dict(title=stem, artist="Artista desconocido", album="", genre="", duration=None, cover=None, difficulty="", year="", bpm=None, track=0, disc=1, album_artist="")
    try:
        from mutagen.mp3 import MP3
        audio = MP3(path)
        info["duration"] = audio.info.length
        tags = audio.tags
        if tags:
            for key, field in (("TIT2", "title"), ("TPE1", "artist"), ("TALB", "album"), ("TCON", "genre")):
                frame = tags.get(key)
                if frame and str(frame).strip():
                    info[field] = str(frame).strip()
            for tag, field in (("TRCK", "track"), ("TPOS", "disc")):
                try: info[field] = max(0, int(str(tags[tag]).split("/")[0]))
                except (KeyError, ValueError, TypeError): pass
            if tags.get("TPE2"): info["album_artist"] = str(tags["TPE2"]).strip()
            if tags.get("TDRC"):
                info["year"] = str(tags["TDRC"])[:4]
            if tags.get("TBPM"):
                try:
                    bpm = float(str(tags["TBPM"]))
                    if 0 < bpm < 1000: info["bpm"] = bpm
                except (ValueError, TypeError):
                    pass
            covers = tags.getall("APIC")
            if covers:
                info["cover"] = next((c for c in covers if c.type == 3), covers[0]).data
            for frame in tags.getall("TXXX"):
                if search_key(frame.desc) in ("difficulty", "dificultad"):
                    val = search_key(str(frame))
                    info["difficulty"] = {"easy":"FÁCIL", "facil":"FÁCIL", "normal":"NORMAL", "hard":"DIFÍCIL", "dificil":"DIFÍCIL"}.get(val, "")
    except Exception:
        pass
    if info["artist"] == "Artista desconocido" and " - " in stem:
        artist, title = stem.split(" - ", 1)
        if artist.strip() and title.strip():
            info["artist"] = artist.strip()
            if info["title"] == stem:
                info["title"] = title.strip()
    # Archivos externos tienen prioridad sobre la portada incrustada, para personalizarla.
    exts = (".jpg", ".jpeg", ".png", ".webp")
    bases = [os.path.splitext(path)[0]]
    artist, title, album = (info[k] for k in ("artist", "title", "album"))
    safe = lambda x: x.replace("/", "_").replace("\\", "_").strip()
    bases += [os.path.join(COVER_DIR, stem), os.path.join(COVER_DIR, safe(artist), safe(title)),
              os.path.join(COVER_DIR, safe(artist + " - " + title))]
    if album:
        bases.append(os.path.join(COVER_DIR, safe(artist), safe(album)))
    for base in bases:
        match = next((base+ext for ext in exts if os.path.isfile(base+ext)), None)
        if match:
            info["cover"] = match
            break
    return info


def undertale_animation(info):
    """Solo Toby Fox; no activa temas de DELTARUNE u otros álbumes explícitos."""
    if search_key(info.get("artist", "")).strip() != "toby fox":
        return None
    album = search_key(info.get("album", ""))
    if album and "undertale" not in album:
        return None
    title = search_key(info.get("title", ""))
    if "megalovania" in title or "sans" in title or "song that might play" in title: theme = "bones"
    elif "hopes and dreams" in title or "save the world" in title or "last goodbye" in title: theme = "stars"
    elif "snowdin" in title or "snowy" in title: theme = "snow"
    elif "waterfall" in title or "quiet water" in title or "memory" in title: theme = "water"
    elif "spider" in title: theme = "web"
    elif "as gore" in title or "asgore" in title or "bergentruckung" in title or "heartache" in title: theme = "fire"
    elif "death by glamour" in title or "metal crusher" in title: theme = "stage"
    elif "spear" in title or "battle against a true hero" in title: theme = "spears"
    else: theme = "souls"
    return (theme, sum((i+1)*ord(c) for i,c in enumerate(title)))


def catalog_items(lib, metadata, query="", artist=None, difficulty=None, order="artist"):
    rows = []
    q = search_key(query).split()
    for entry in lib["mi_musica"]:
        path = entry["path"]
        if path not in metadata:
            metadata[path] = song_info(path)
        info = metadata[path]
        row = dict(info, entry=entry, difficulty=entry.get("difficulty") or info["difficulty"])
        if artist is not None and search_key(row["artist"]) != search_key(artist):
            continue
        if difficulty is not None and row["difficulty"] != difficulty:
            continue
        if not all(word in search_key(row["title"] + " " + row["artist"] + " " + row["album"]) for word in q):
            continue
        rows.append(row)
    def rank(r):
        return DIFFICULTIES.index(r["difficulty"]) if r["difficulty"] in DIFFICULTIES else 3
    def key(r):
        a, t = search_key(r["artist"]), search_key(r["title"])
        return {"artist": (a, t, rank(r)), "title": (t, a, rank(r)), "difficulty": (rank(r), a, t)}[order]
    return sorted(rows, key=key)


def album_entries(lib, metadata, selected):
    """Álbum por etiquetas; si no hay álbum, usa una subcarpeta de canciones/."""
    info = metadata.get(selected["path"], {})
    album = search_key(info.get("album", "")).strip()
    artist = search_key(info.get("album_artist") or info.get("artist", ""))
    parent = os.path.dirname(selected["path"])
    folder_group = not album and os.path.commonpath([SONG_DIR, parent]) == SONG_DIR and parent != SONG_DIR
    def matches(e):
        i = metadata.get(e["path"], {})
        if album:
            return search_key(i.get("album", "")).strip() == album and search_key(i.get("album_artist") or i.get("artist", "")) == artist
        return folder_group and os.path.dirname(e["path"]) == parent
    rows = [e for e in lib["mi_musica"] if matches(e)]
    def key(e):
        i = metadata.get(e["path"], {})
        import re
        m = re.match(r"(\d+)", os.path.basename(e["path"]))
        track = i.get("track") or (int(m.group(1)) if m else 999999)
        return i.get("disc", 1), track, search_key(i.get("title", e["path"]))
    return (info.get("album") or os.path.basename(parent), sorted(rows, key=key))
