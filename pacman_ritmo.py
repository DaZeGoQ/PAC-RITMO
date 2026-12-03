"""
PAC-RITMO  -  Pac-Man inverso dirigido por TU música (.mp3)

Tú persigues a los fantasmas y ELLOS HUYEN de ti. La canción y la IA deciden cómo es el mapa, los
colores, la forma de los fantasmas y cómo actúan, siempre pegados al ritmo.

Requisitos:  pip install pygame numpy mutagen
Archivos:    pacman_ritmo.py (este) + nucleo.py + sonido.py, en la misma carpeta.
Ejecutar:    python pacman_ritmo.py            (pantalla completa)
             python pacman_ritmo.py --ventana  (en ventana)

Subir canciones: tecla U, arrastrar MP3 o copiarlos a canciones/ (incluidas subcarpetas).
                 Los audios no vienen incluidos. Usa tus propias copias.

Controles:  Flechas / WASD mover | ENTER aceptar | ESC pausa / atrás | F11 pantalla completa
            , y . ajustan la sincronía | F2 música | F4 efectos suaves (menos destellos) | F1 depuración
"""
import os
import io
import sys
import math
import random
import string
import threading
import traceback
import zlib
import numpy as np
import pygame

from nucleo import *
from sonido import *
from pantalla_carga import run_loading
from escenarios import draw_biome, draw_undertale, prepare_biomes, reset_biomes

# ------------------------------------------------------------------ constantes
DESIGN_H, DESIGN_W = 740.0, 1300.0           # el HUD se diseña en estas unidades y se escala a la pantalla
CAM_D = 10.0
WALL_H = 0.55
PAR_RATE = 500.0                              # puntos/seg "de referencia" para el rango (x multiplicador)
ATTRACT = ("intro", "songs", "browser", "analyzing", "difficulty", "results", "playlists", "settings")
PLAYING = ("countdown", "play", "pause", "tutorial")
GHOST_START = [(7, 3), (8, 3), (7, 6), (8, 6), (4, 3)]
KEYDIRS = {
    pygame.K_UP: (0, -1), pygame.K_w: (0, -1), pygame.K_DOWN: (0, 1), pygame.K_s: (0, 1),
    pygame.K_LEFT: (-1, 0), pygame.K_a: (-1, 0), pygame.K_RIGHT: (1, 0), pygame.K_d: (1, 0),
}
GRADE_COL = {"S": (255, 215, 80), "A": (110, 235, 140), "B": (100, 175, 255), "C": (255, 175, 70), "D": (255, 100, 110)}
UI_ACC = (202, 64, 222)
UI_FG = (239, 242, 252)
UI_MUTED = (145, 155, 192)
ITEM_COLORS = {"freeze": (190, 240, 255), "slow": (190, 150, 255), "dark": (238, 118, 223)}
PAL_GROOVE = make_palette(0.72, 0.87, 0.65, 0.85)
PAL_GROOVE.update(line=(107, 92, 222), wall=(165, 146, 250), line2=(153, 110, 205), accent=UI_ACC, floor=(12, 12, 35), ghosts=[(126,245,166),(255,219,83),(91,192,255),(247,105,180),(194,146,255)])

DIFFS = [
    dict(name="FÁCIL", color=(90, 230, 140), ghosts=3, speed=1.25, aware=-2, error=2.0, mult=1.0,
         desc=["3 fantasmas", "más lentos y torpes", "puntos x1"]),
    dict(name="NORMAL", color=(90, 170, 255), ghosts=4, speed=1.0, aware=0, error=1.0, mult=1.5,
         desc=["4 fantasmas", "ritmo medio", "puntos x1.5"]),
    dict(name="DIFÍCIL", color=(255, 90, 110), ghosts=5, speed=0.85, aware=2, error=0.5, mult=2.0,
         desc=["5 fantasmas", "más rápidos y listos", "puntos x2"]),
]
TUT_CFG = dict(name="TUTORIAL", ghosts=2, speed=1.0, aware=0, error=1.0, mult=1.0)
for _d, _f in zip(DIFFS, (0.45, 0.75, 1.0)):      # cuántos efectos visuales: más en DIFÍCIL
    _d["fx"] = _f
TUT_CFG["fx"] = 0.3
# transparencia del mundo (1 = opaco): FÁCIL y NORMAL menos transparentes; DIFÍCIL cambia según cómo juegas
for _d, _o, _i, _fz, _ln, _t in zip(DIFFS, (0.85, 0.70, None), (0.8, 1.0, 1.3), ((6.0, 9.0), (5.0, 8.0), (3.5, 6.0)),
                                    (0.7, 1.0, 1.3), ("transparencia baja", "ataque de oscuridad IA", "ataque de oscuridad IA")):
    _d.update(opa=_o, item=_i, fz=_fz, learn=_ln)         # item: frecuencia de ítems | fz: (congelar, ralentizar) en s
    _d["desc"].append(_t)
TUT_CFG.update(opa=0.85, item=1.0, fz=(5.0, 8.0), learn=1.0)
TUT_STEPS = [
    ("1 · MUÉVETE", "Usa las FLECHAS o WASD y come 6 puntos. Tu velocidad depende del modo de dificultad.",
     "Muévete con las flechas y come seis puntos."),
    ("2 · ATRÁPALOS", "Tú persigues a los fantasmas y ellos HUYEN de ti (A*). Si estás lejos, patrullan (BFS). Atrapa uno.",
     "Ahora persigue a un fantasma. Ellos huyen de ti."),
    ("3 · LA MÚSICA MANDA", "La canción y la IA deciden el mapa, los colores, el fondo y los fantasmas. En las partes muy movidas multiplican el escenario. Mira.",
     "Mira: la música cambia el mapa, los colores y a los fantasmas."),
    ("4 · 2D Y 3D", "En los cambios de sección y los drops, la IA pasa de 2D a 3D siguiendo el ritmo.",
     "Mira cómo cambio de dos D a tres D, al ritmo de la música."),
    ("5 · ¡LISTO!", "Recoge el ítem de HIELO: congela a los fantasmas (el RELOJ los ralentiza). La IA aprende de cómo juegas y se adapta.   ENTER para continuar.",
     "Muy bien. Recoge el ítem de hielo para congelar a los fantasmas. Cuando termines, pulsa enter."),
]


# ------------------------------------------------------------------ utilidades
class Entity:
    def __init__(self, x, y):
        self.x, self.y, self.vx, self.vy = x, y, float(x), float(y)
        self.dir = (1, 0)


class Ghost(Entity):
    def __init__(self, x, y, idx):
        super().__init__(x, y)
        self.idx, self.band = idx, idx % 3
        self.mode, self.path, self.goal, self.visited, self.fear, self.prev = "patrol", [], None, set(), 0.0, (x, y)


class Job:
    """Analiza una canción en un hilo para que la ventana no se congele."""

    def __init__(self, path):
        self.progress, self.song, self.error = 0.0, None, None
        threading.Thread(target=self._run, args=(path,), daemon=True).start()

    def _run(self, path):
        try:
            self.song = analyze_song(path, self._cb)
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            traceback.print_exc()

    def _cb(self, p):
        self.progress = p


class AlbumJob:
    def __init__(self, entries, title):
        self.entries, self.title = entries, title
        self.progress, self.error, self.result = 0.0, None, None
        self.cancelled = threading.Event()
        self.lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            songs = []
            for i, entry in enumerate(self.entries):
                if self.cancelled.is_set(): return
                songs.append(analyze_song(entry["path"], lambda p: setattr(self, "progress", .8*(i+p)/len(self.entries))))
            if self.cancelled.is_set(): return
            mix = build_album_mix([e["path"] for e in self.entries], lambda p: setattr(self, "progress", .8+.2*p), self.cancelled.is_set)
            with self.lock:
                if self.cancelled.is_set(): os.unlink(mix[0])
                else: self.result = (songs, *mix)
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            traceback.print_exc()

    def cancel(self):
        with self.lock:
            self.cancelled.set()
            if self.result:
                try: os.unlink(self.result[1])
                except OSError: pass
                self.result = None


def title_of(path):
    return os.path.basename(path).rsplit(".", 1)[0]


def mmss(t):
    t = max(0, int(t))
    return f"{t // 60}:{t % 60:02d}"


def chaikin(pts, it=2, r=0.25):
    """Redondea un polígono (corte de esquinas de Chaikin): quita lo geométrico de los bordes."""
    for _ in range(it):
        out, n = [], len(pts)
        for i in range(n):
            a, b = pts[i], pts[(i + 1) % n]
            out.append(((1 - r) * a[0] + r * b[0], (1 - r) * a[1] + r * b[1]))
            out.append((r * a[0] + (1 - r) * b[0], r * a[1] + (1 - r) * b[1]))
        pts = out
    return pts


def inset(pts, k):
    cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    return [(cx + (x - cx) * k, cy + (y - cy) * k) for x, y in pts]


def convex_hull(points):
    pts = sorted(set((int(x), int(y)) for x, y in points))
    if len(pts) < 3:
        return pts
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p_ in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p_) <= 0:
            lo.pop()
        lo.append(p_)
    for p_ in reversed(pts):
        while len(up) >= 2 and cross(up[-2], up[-1], p_) <= 0:
            up.pop()
        up.append(p_)
    return lo[:-1] + up[:-1]


def make_vignette(W, H):
    ys, xs = np.linspace(-1, 1, H)[None, :], np.linspace(-1, 1, W)[:, None]
    r = np.sqrt(0.8 * xs ** 2 + ys ** 2)
    v = np.clip(1.12 - 0.55 * r ** 2.2, 0.35, 1.0)
    return pygame.surfarray.make_surface((np.stack([v, v, v], -1) * 255).astype(np.uint8))


# =================================================================== JUEGO
class Game:
    def __init__(self, fullscreen=True, size=None):
        pygame.init()
        pygame.display.set_caption("PAC-RITMO")
        self.clock = pygame.time.Clock()
        self.fullscreen = fullscreen
        self.quality = 2                  # 2 = máxima; baja sola si el equipo va justo
        self.apply_display(fullscreen, size)
        loaded = {}
        def library_task():
            loaded["lib"] = load_lib()
        def metadata_task():
            loaded["meta"] = {e["path"]: song_info(e["path"]) for e in loaded["lib"]["mi_musica"]}
        run_loading(self.screen, [("Leyendo biblioteca", library_task), ("Organizando canciones", metadata_task), ("Cargando mundos", prepare_biomes)])
        self.lib, self.metadata = loaded["lib"], loaded["meta"]
        self.audio = Audio()
        self.audio.music_volume = max(0.,min(1.,float(self.lib.get("music_volume",.8))))
        self.audio.effects_volume = max(0.,min(1.,float(self.lib.get("effects_volume",.8))))
        self.settings_return="intro"; self.setting_sel=0; self.ui_hits=[]
        self.playlists=self.lib.setdefault("playlists",[])
        if not self.playlists:
            self.playlists.append(dict(name="Mi playlist", paths=list(self.lib.pop("album_queue",[]) or [])))
        self.pl_index=max(0,min(len(self.playlists)-1,int(self.lib.get("active_playlist",0))))
        self.pl_track=0; self.pl_focus=0; self.pl_edit=None; self.pl_text=""; self.pl_return=False
        self.persist_playlists()
        self.cover_cache = {}
        self.latency = float(self.lib.get("latency", 0.0))
        self.cache, self.job, self.pick, self.cur_song = {}, None, None, None
        self.sel, self.scroll, self.sel_diff = 0, 0, 1
        self.query, self.searching, self.artist_filter, self.diff_filter, self.order = "", False, None, None, "artist"
        self.song_hits = []
        self.preview_job, self.preview_path = None, None
        self.preview_target, self.preview_since = None, 0.0
        self.preview_song, self.preview_data, self.preview_errors = None, {}, {}
        self.analysis_signatures = {}
        self.preview_audio_path = None
        self.album_queue = self.playlists[self.pl_index]["paths"]
        self.album_job, self.album = None, None
        self.album_index = 0
        pygame.key.stop_text_input()
        self.msg, self.caption, self.banner = ("", 0.0), ("", 0.0), ("", 0.0)
        self.final = {}
        self.t = 0.0
        self.debug = self.show_paths = False
        self.quality, self.soft, self.fps_acc, self.fps_n, self.up = 2, False, 0.0, 0, 0
        self.tut_step, self.tut_t = 0, 0.0
        self.br_path, self.br_items, self.br_sel, self.br_scroll = "", [], 0, 0
        self.reset_world(DIFFS[1], builtin_song())
        self.enter_attract("intro")

    # ---------- pantalla
    def set_render_scale(self):
        """El mundo se dibuja a una resolución interna (tope según la calidad) y se escala a la pantalla;
        el HUD se dibuja encima a resolución nativa. Así 1440p/4K no hunden los FPS."""
        self.RH = int(min(self.H, (600, 810, 1080)[self.quality]))
        self.RW = int(self.W * self.RH / self.H)
        self.rK = self.K * self.RH / self.H
        self.RW2, self.RH2 = self.RW // 2, self.RH // 2
        self.RCX, self.RCY = self.RW // 2, int(self.RH * 0.5 + 8 * self.rK)
        self.focal0 = 700.0 * self.rK
        self.focal = self.focal0
        self.w1, self.w2 = max(1, int(self.rK)), max(2, int(2 * self.rK))
        mk = lambda w, h: pygame.Surface((max(1, w), max(1, h)))
        self.scene, self.trail, self.canvas, self.bgFull, self.glow = (mk(self.RW, self.RH) for _ in range(5))
        self.glow_small = mk(self.RW // 6, self.RH // 6)
        self.backing = mk(self.RW, self.RH)
        self.backing.set_colorkey((0, 0, 0))
        self.bgA, self.bgB = mk(self.RW2, self.RH2), mk(self.RW2, self.RH2)
        self.vig = make_vignette(self.RW2, self.RH2)
        self.fb = None

    def apply_display(self, full, size=None):
        if full:
            try:
                size = pygame.display.get_desktop_sizes()[0]
            except Exception:
                size = (1920, 1080)
            if size[0] < 640:
                size = (1920, 1080)
            self.screen = pygame.display.set_mode(size, pygame.FULLSCREEN)
        else:
            self.screen = pygame.display.set_mode(size or (1366, 768))
        self.fullscreen = full
        self.W, self.H = self.screen.get_size()
        self.K = min(self.W / DESIGN_W, self.H / DESIGN_H)
        self.DW, self.DH = self.W / self.K, self.H / self.K
        self.CX, self.CY = self.W // 2, int(self.H * 0.5 + 8 * self.K)
        names = "segoeui,helveticaneue,arial,dejavusans"
        mk = lambda n, b=False: pygame.font.SysFont(names, max(8, int(n * self.K)), bold=b)
        self.f_xs, self.f_s, self.f_m, self.f_l, self.f_xl, self.f_t = mk(13, True), mk(16), mk(20, True), mk(30, True), mk(46, True), mk(84, True)
        self.f_mono = pygame.font.SysFont("dejavusansmono,liberationmono,couriernew", max(8, self.sx(12)), bold=True)
        self.f_mono_s = pygame.font.SysFont("dejavusansmono,liberationmono,couriernew", max(8, self.sx(10)), bold=True)
        self.f_song = mk(21, True)
        self.f_score = mk(37, True)
        self.cjk_path = next((p for p in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJKjp-Regular.otf") if os.path.isfile(p)),None)
        self.cjk_fonts = {}
        self.set_render_scale()

    # ---------- mundo
    def reset_world(self, cfg, song, skin="", tutorial=False):
        self.cfg, self.song, self.tutorial = cfg, song, tutorial
        self.skin = skin if skin in SKINS else ""
        self.shapes = [PLANE, CYL, SPHERE, CUBE]
        pr = {} if (tutorial or song.builtin) else self.lib.get("profile", {})
        self.model = PlayerModel(pr.get("skill", 0.5), pr.get("games", 0), cfg.get("learn", 1.0))   # lo que la IA sabe de ti
        self.items, self.freeze_until, self.slow_until = [], 0.0, 0.0
        self.item_timer = 14.0 * cfg.get("item", 1.0)
        self.dark_start = self.dark_until = -100.0
        self.dark_duration = 10.0 if cfg["name"] == "DIFÍCIL" else 7.0
        self.dark_next = 15.0
        self.dark_baseline = self.model.skill
        self.dark_casts = 0
        self.undertale = undertale_animation(self.metadata.get(song.path, {})) if not song.builtin and not tutorial else None
        seed = zlib.crc32((song.path or "tutorial").encode())
        self.rng = random.Random(seed)
        self.scene_ai = SceneAI(song, self.shapes, seed)
        lvl0 = song.level_at(0.0) / 3.0
        if tutorial or song.builtin:
            style, pal, fam = "pasillos", PAL_GROOVE, "clásicos"
            walls = gen_map("pasillos", 0.14, random.Random(7))
        else:
            style, pal, fam = self.scene_ai.initial()
            tempo_bias = .045 * max(-1., min(1., (song.tempo_at(0.)-120.)/90.))
            walls = gen_map(style, max(.06, min(.34, .10 + .20 * lvl0 + tempo_bias)), self.rng)
        self.map_style, self.walls = style, walls
        self.biome = self.scene_ai.biome if not song.builtin and not tutorial else "neón"
        self.biome_prev, self.biome_mix = self.biome, 1.0
        self.pal = self.pal_target = pal
        self.gfamily = fam
        self.hw = [[float(walls[y][x]) for x in range(GW)] for y in range(GH)]
        self.changing, self.flash = {}, {}
        self.dots = [[0 if walls[y][x] else 1 for x in range(GW)] for y in range(GH)]
        self.player = Entity(1, 3)
        self.relocate(self.player)
        self.dots[self.player.y][self.player.x] = 0
        self.prev_player, self.want = (self.player.x, self.player.y), (1, 0)
        n = 2 if tutorial else cfg["ghosts"]
        self.ghosts = [Ghost(*GHOST_START[i], i) for i in range(n)]
        for g in self.ghosts:
            self.relocate(g)
        self.ghosts_on = not tutorial
        self.sub = step_sub(song.spb)
        self.step_t = song.spb / self.sub
        self.song_time = 0.0
        self.move_clock = MovementClock(song)  # solo mapa, efectos y tempo musical
        self.difficulty_clock = DifficultyClock(cfg["name"], self.model.skill)
        self.movement_steps = 0
        self.rhythm_dt = 0.0
        self.hit_strength = 0.0
        self.hit_cursor = 0.0
        self.bar_elapsed = 0.0
        bt = 0.0; self._last_bt=bt
        self.beat_total, self.beat_i, self.step_i = bt, math.floor(bt), math.floor(bt * self.sub)
        self.beat_tick = self.step_tick = self.bar_tick = False
        self.ghost_acc, self.flips_bar, self.bar_pts, self.perf = 0.0, 0, 0.0, 0.5
        self.score, self.combo, self.combo_deadline = 0, 0, 0.0
        self.stats = dict(dots=0, caught=0, maxcombo=0, rounds=0, maps=0, shapes=0, items=0)
        self.sa = self.sb = PLANE
        self.m, self.trans_t, self.transitioning, self.trans_dur = 0.0, 0.0, False, 1.0
        self.cam_q, self.M, self.pan = None, IDENT, (0.0, 0.0)
        self.elev, self.shake, self.yaw_kick, self.roll_kick, self.roll = 0.0, 0.0, 0.0, 0.0, 0.0
        self.pulse, self.wave_t = 0.0, 9.0
        self.visual_beat = 0.0
        self.travel = 0.0
        reset_biomes()
        self.rings, self.onset_i, self.player_pt = [], 0, (self.CX, self.CY)
        self.cur_profile_name = PROFILES[1]["name"]
        self.reset_fx()

    def enter_attract(self, state):
        self.state = state
        self.biome = self.biome_prev = "neón"
        self.biome_mix = 1.0
        self.undertale = None
        self.pal = self.pal_target = self.default_pal()
        self.sa = self.sb = CUBE
        self.m, self.transitioning, self.cam_q = 0.0, False, None
        self.ghosts_on = True
        self.ghost_acc = 0.0
        for g in self.ghosts:
            g.path, g.goal = [], None
        self.audio.play_music("menu")
        self.preview_audio_path = None

    @property
    def cur_shape(self):
        return self.sb if self.m > 0.5 else self.sa

    @property
    def wv(self):
        return WRAP_V[self.cur_shape]

    def target(self, x, y, dx, dy):
        nx, ny = (x + dx) % GW, y + dy
        if ny < 0 or ny >= GH:
            if not self.wv:
                return None
            ny %= GH
        return nx, ny

    def can_go(self, e, d):
        t = self.target(e.x, e.y, *d)
        return t is not None and not self.walls[t[1]][t[0]]

    def relocate(self, e):
        if not self.walls[e.y][e.x]:
            return
        _, x, y = min((wdist((x, y), (e.x, e.y), True), x, y)
                      for y in range(GH) for x in range(GW) if not self.walls[y][x])
        e.x, e.y, e.vx, e.vy = x, y, float(x), float(y)

    def free_cell(self, far_from=None, mind=5):
        busy = {(e.x, e.y) for e in self.ghosts + [self.player]} | {(i["x"], i["y"]) for i in self.items}
        for _ in range(80):
            x, y = random.randrange(GW), random.randrange(GH)
            if self.walls[y][x] or (x, y) in busy:
                continue
            if far_from and wdist((x, y), far_from, self.wv) < mind:
                continue
            return x, y
        return None

    def say(self, banner, message=None, prio=1):
        if banner:
            self.banner = (banner, 1.8)
        if message:
            self.caption = (message, 3.5)

    def add_score(self, pts):
        self.bar_pts += pts
        self.score += int(pts * self.cfg["mult"])

    # ---------- cambios decididos por la música y la IA
    def set_family(self, fam):
        self.gfamily = fam

    def load_walls(self, new):
        for y in range(GH):
            for x in range(GW):
                if new[y][x]:
                    self.dots[y][x] = 0
                elif self.walls[y][x]:
                    self.dots[y][x] = 1
        self.walls = new
        self.changing = {}
        for y in range(GH):
            for x in range(GW):
                if abs(self.hw[y][x] - float(new[y][x])) > 0.01:
                    self.changing[(x, y)] = wdist((x, y), (self.player.x, self.player.y), True) * 0.045
        for e in self.ghosts + [self.player]:
            self.relocate(e)
        for g in self.ghosts:
            g.path, g.goal = [], None
            g.visited.clear()
        self.items = [i for i in self.items if not self.walls[i["y"]][i["x"]]]
        self.shake, self.wave_t = 12.0, 0.0
        self.audio.sfx("mutate")

    def apply_map(self, style):
        lvl = self.song.level_at(self.song_time + 4 * 60.0 / self.move_clock.bpm) / 3.0 if not self.song.builtin else 0.3
        tempo_bias = .045 * max(-1., min(1., (self.move_clock.bpm-120.)/90.))
        self.map_style = style
        self.stats["maps"] += 1
        self.load_walls(gen_map(style, max(.06, min(.34, 0.10 + 0.20 * lvl + self.model.density_add + tempo_bias)), self.rng))

    def start_transition(self, target, why=""):
        if self.transitioning or target == self.sa:
            return
        self.sb, self.trans_t, self.transitioning = target, 0.0, True
        # Dos pulsos, incluso si cambia el tempo durante la transformación.
        self.trans_dur = 2 * 60.0 / 128.0
        self.stats["shapes"] += 1
        self.shake = 12.0
        self.yaw_kick = random.choice([-1, 1]) * random.uniform(1.0, 2.2)
        self.roll_kick = random.uniform(-0.5, 0.5)
        self.audio.sfx("whoosh")
        if target == PLANE:
            self.say(">> " + NAMES[target], "Cambio a dos D. Vista plana.", 2)
        else:
            self.say(">> " + NAMES[target], f"Cambio a tres D. Forma: {VNAMES[target]}.", 2)

    def mutate_cell(self):
        """El mapa respira con el ritmo: un golpe fuerte de la música voltea una casilla."""
        busy = {(e.x, e.y) for e in self.ghosts + [self.player]} | {(i["x"], i["y"]) for i in self.items}
        for _ in range(40):
            x, y = random.randrange(GW), random.randrange(GH)
            if (x, y) in busy:
                continue
            self.walls[y][x] ^= 1
            if self.walls[y][x] and not connected_strict(self.walls):
                self.walls[y][x] = 0
                continue
            self.dots[y][x] = 0 if self.walls[y][x] else 1
            self.flash[(x, y)] = 1.0
            return

    def profile(self):
        base = PROFILES[1] if self.song.builtin else PROFILES[self.song.level_at(self.song_time)]
        c, m = self.cfg, self.model
        _, ghost_ratio = difficulty_motion(c["name"], m.skill, self.perf)
        return dict(name=base["name"], ghost_ratio=ghost_ratio, aware=base["aware"] + c["aware"] + m.aware_add,
                    error=max(0.0, min(0.5, base["error"] * c["error"] * m.error_mult)),
                    danger=max(1, base["danger"] + m.danger_add))

    def move_player(self):
        p = self.player
        self.prev_player = (p.x, p.y)
        for d in (self.want, p.dir):
            if self.can_go(p, d):
                p.x, p.y = self.target(p.x, p.y, *d)
                p.dir = d
                break
        self.model.visit(p.x, p.y)                                          # la IA aprende por dónde vas
        for it in list(self.items):
            if it["kind"] != "dark" and (it["x"], it["y"]) == (p.x, p.y):
                self.items.remove(it)
                self.pickup_item(it)
        if self.dots[p.y][p.x]:
            self.dots[p.y][p.x] = 0
            self.stats["dots"] += 1
            self.add_score(10)
            self.audio.sfx("dot%d" % (self.stats["dots"] % 2))
            if not any(any(r) for r in self.dots):
                self.dots = [[0 if self.walls[y][x] else 1 for x in range(GW)] for y in range(GH)]
                self.stats["rounds"] += 1
                self.add_score(300)
                self.say("¡RONDA!  +300")

    def step_ghost_to(self, g, nxt):
        if nxt not in neighbors(self.walls, (g.x, g.y), self.wv):
            g.path = []
            return
        dx, dy = nxt[0] - g.x, nxt[1] - g.y
        dx = -1 if dx > 1 else (1 if dx < -1 else dx)
        dy = -1 if dy > 1 else (1 if dy < -1 else dy)
        g.dir = (dx, dy)
        g.x, g.y = nxt

    def move_ghosts(self, prof):
        """Los fantasmas HUYEN de ti (A*) mientras estés a su alcance; si estás lejos, patrullan (BFS)."""
        if not self.ghosts_on:
            return
        wv = self.wv
        pl = (self.player.x, self.player.y)
        dp = bfs_dist(self.walls, pl, wv)
        heat, hw = self.model.heat_norm(), self.model.heat_weight
        perc,harm=self.song.musical_features_at(self.song_time)
        bass=self.song.band_at(0,self.song_time); high=self.song.band_at(2,self.song_time)
        anticip=self.song.upcoming_drop(self.song_time)
        busy=self.song.busy_at(self.song_time)
        for g in self.ghosts:
            # Cada fantasma responde a una dimensión musical, sin cambiar sus rutas BFS/A*.
            sensitivity=(bass,high,harm,busy,max(perc,anticip))[g.idx%5]
            enabled=self.state=="play" and not self.song.builtin and self.cfg["name"]!="FÁCIL"
            awareness=prof["aware"]+(1 if enabled and sensitivity>.72 else 0)
            danger=prof["danger"]+(1 if enabled and sensitivity>.82 else 0)
            error=prof["error"]*(1-.22*sensitivity if enabled else 1.)
            pos = (g.x, g.y)
            g.prev = pos
            dark = next((i for i in self.items if i["kind"]=="dark" and i.get("owner")==g.idx),None)
            if dark and dp.get(pos,99)>=2:
                route=astar(self.walls,pos,(dark["x"],dark["y"]),wv)
                if route:
                    self.step_ghost_to(g,route[0]); g.path=[]; g.goal=None
                    continue
            if dp.get(pos, 99) <= awareness:                         # A*: huir
                g.mode = "flee"
                g.path = astar_huir(self.walls, pos, pl, wv, danger, dp, heat, hw)
                g.goal = g.path[-1] if g.path else None
            else:                                                        # BFS: patrullar
                if g.mode == "flee":
                    g.mode, g.path = "patrol", []
                g.visited.add(pos)
                g.visited.update(neighbors(self.walls, pos, wv))
                if not g.path:
                    claimed = {o.goal for o in self.ghosts if o is not g and o.goal}
                    g.path = bfs_patrullar(self.walls, pos, wv, g.visited, claimed)
                    g.goal = g.path[-1] if g.path else None
            if g.path:
                if random.random() < error:
                    opts = neighbors(self.walls, pos, wv)
                    if opts:
                        g.path = []
                        self.step_ghost_to(g, random.choice(opts))
                else:
                    self.step_ghost_to(g, g.path.pop(0))

    def check_catch(self):
        p = self.player
        for g in self.ghosts:
            same = (g.x, g.y) == (p.x, p.y)
            swap = (g.x, g.y) == self.prev_player and g.prev == (p.x, p.y)
            if same or swap:
                self.combo = min(5, self.combo + 1) if self.song_time < self.combo_deadline else 1
                self.combo_deadline = self.song_time + 6.0
                self.stats["caught"] += 1
                self.model.on_catch(self.song_time)
                self.stats["maxcombo"] = max(self.stats["maxcombo"], self.combo)
                self.add_score(500 * self.combo)
                self.audio.sfx(f"catch{self.combo}")
                c = self.free_cell((p.x, p.y), 7)
                if c:
                    g.x, g.y, g.vx, g.vy, g.prev = c[0], c[1], float(c[0]), float(c[1]), c
                g.path, g.goal, g.mode = [], None, "patrol"
                g.visited.clear()
                self.say(f"¡ATRAPADO!  x{self.combo}", "Combo máximo." if self.combo == 5 else None, 0)

    # ---------- lógica de partida / tutorial
    def update_play(self, dt):
        now = self.song_time
        for it in self.items:
            it["ttl"] -= dt
        self.items = [i for i in self.items if i["ttl"] > 0]
        if self.state == "play":
            self.spawn_items(self.rhythm_dt)
        if now < self.freeze_until:
            self.ghost_acc = 0.0
        for _ in range(self.movement_steps):
            for g in self.ghosts:
                g.prev = (g.x, g.y)
            self.move_player()
            self.check_catch()
            prof = self.profile()
            if prof["name"] != self.cur_profile_name:
                self.cur_profile_name = prof["name"]
            if now < self.freeze_until:                                  # CONGELADOS: no se mueven
                self.ghost_acc = 0.0
            else:
                # Velocidad relativa independiente de BPM. Los ítems siguen funcionando.
                self.ghost_acc += prof["ghost_ratio"] / (2.2 if now < self.slow_until else 1.0)
                if self.ghost_acc >= 1.0:
                    self.ghost_acc -= 1.0
                    self.move_ghosts(prof)
                    self.ghost_dark_pickup()
                    self.check_catch()
        if self.step_tick and self.state == "play" and not self.song.builtin:
            self.rhythm_mutation()
        if self.state != "play":
            return
        self.scene_ai.tick(dt)
        if self.bar_tick:
            self.on_bar(now)
        if self.album:
            if self.audio.song_ended() or (self.album_index == len(self.album["songs"])-1 and now >= self.album["lengths"][-1] + .3):
                self.finish_song()
        elif now >= self.song.duration or (now > 5 and self.audio.song_ended()):
            self.finish_song()

    def spawn_items(self, dt):
        """La IA suelta ítems de ayuda: más seguido si te ve en apuros, menos si juegas muy bien."""
        self.item_timer -= dt
        if self.item_timer > 0 or len(self.items) >= 2:
            return
        m = self.model
        kinds = ["freeze", "slow"]
        weights = [0.35 + 0.45 * (1 - m.skill), 0.65 - 0.25 * (1 - m.skill)]
        kind = self.rng.choices(kinds, weights=weights)[0]
        c = self.free_cell((self.player.x, self.player.y), 4)
        if c:
            self.items.append(dict(kind=kind, x=c[0], y=c[1], ttl=14.0))
            self.audio.sfx("item")
        self.item_timer = random.uniform(16.0, 24.0) * m.item_mult * self.cfg.get("item", 1.0)

    def plan_dark_attack(self, now):
        """Solo la IA de fantasmas decide si desplegar y recoger su ítem."""
        if self.cfg["name"] not in ("NORMAL", "DIFÍCIL") or self.tutorial or self.state != "play": return
        if now < max(self.dark_next, self.dark_until, self.freeze_until) or any(i["kind"] == "dark" for i in self.items): return
        hard = self.cfg["name"] == "DIFÍCIL"
        skill = self.model.skill
        improvement = max(0., skill-self.dark_baseline)
        # Aprende de habilidad, ritmo de puntos y capturas recientes; no ataca a quien está perdido.
        pressure = .5*skill + .3*self.perf + .2*min(1.,len(self.model.catch_times)/3)
        if self.model.steps < 30 or pressure < (.36 if hard else .46): return
        chance = min(.75, .08 + improvement*1.8 + max(0.,pressure-.35)*.8 + (.12 if hard else 0))
        if self.rng.random() >= chance: return
        pl = (self.player.x,self.player.y)
        ghosts = sorted(self.ghosts,key=lambda g: wdist((g.x,g.y),pl,self.wv),reverse=True)
        busy = {(i["x"],i["y"]) for i in self.items}
        for g in ghosts:
            cells = [c for c in neighbors(self.walls,(g.x,g.y),self.wv) if c not in busy and wdist(c,pl,self.wv)>=3 and c not in {(o.x,o.y) for o in self.ghosts}]
            if cells:
                x,y=max(cells,key=lambda c: wdist(c,pl,self.wv))
                self.items.append(dict(kind="dark",x=x,y=y,ttl=7.,owner=g.idx))
                self.dark_next=now+12
                self.scene_ai._set("Los fantasmas preparan oscuridad", "detectaron que mejoras")
                return

    def ghost_dark_pickup(self):
        if self.cfg["name"] not in ("NORMAL", "DIFÍCIL") or self.state != "play" or self.tutorial: return
        for it in list(self.items):
            if it["kind"] != "dark": continue
            if not any((g.x,g.y)==(it["x"],it["y"]) for g in self.ghosts): continue
            self.items.remove(it)
            self.dark_start = self.song_time
            self.dark_until = self.song_time + self.dark_duration
            self.dark_next = self.dark_until + (16. if self.cfg["name"]=="DIFÍCIL" else 24.)
            self.dark_baseline = self.model.skill
            self.dark_casts += 1
            self.audio.sfx("item")
            self.scene_ai._set("Ataque de oscuridad", "los fantasmas intentan confundirte")
            self.say("¡LOS FANTASMAS APAGAN LA LUZ!", "Sigue tu haz de luz. La visión regresará pronto.")

    def pickup_item(self, it):
        fz, sl = self.cfg.get("fz", (5.0, 8.0))
        if it["kind"] not in ("freeze", "slow"): return
        self.stats["items"] += 1
        self.add_score(100)
        if it["kind"] == "freeze":
            self.freeze_until = self.song_time + fz
            self.audio.sfx("freeze")
            self.say("¡CONGELADOS!", "Fantasmas congelados.", 1)
        elif it["kind"] == "slow":
            self.slow_until = self.song_time + sl
            self.audio.sfx("slow")
            self.say("¡LENTOS!", "Fantasmas más lentos.", 1)

    def rhythm_mutation(self):
        """El mapa respira con el ritmo: bombo y caja voltean casillas; cuanto más movida la parte, más."""
        song = self.song
        cap = max(1, int(round(song.busy_at(self.song_time) * 5))) + (2 if song.in_surge(self.song_time) else 0)
        if self.flips_bar >= cap:
            return
        hit = self.hit_strength
        # Un pulso completo puede modificar una casilla incluso en música sin batería.
        # Límite por compás y conectividad siguen vigentes.
        if hit >= (0.55 if song.in_surge(self.song_time) else 0.75) or (self.beat_tick and self.beat_i % 2 == 0):
            self.mutate_cell()
            self.flips_bar += 1

    def on_bar(self, now):
        self.flips_bar = 0
        bar_seconds = max(.1, self.bar_elapsed)
        self.bar_elapsed = 0.0
        rate = self.bar_pts / bar_seconds
        self.perf = 0.7 * self.perf + 0.3 * min(1.0, rate / 150.0)
        near = min((wdist((self.player.x, self.player.y), (g.x, g.y), self.wv) for g in self.ghosts), default=8)
        self.model.on_bar(now, bar_seconds, self.bar_pts, near)
        self.bar_pts = 0.0
        self.plan_dark_attack(now)
        lesson = self.model.lesson(now)
        if lesson:
            if self.cfg["name"] != "DIFÍCIL" and lesson[0] == "estás mejorando":
                lesson = (lesson[0], "aumento la astucia de los fantasmas")
            self.scene_ai._set("Aprendí: " + lesson[0], lesson[1])
            self.say("", f"Aprendí que {lesson[0]}: {lesson[1]}.", 0)
        shape_now = self.sb if self.transitioning else self.sa
        parts, banner, fxban = [], "", ""
        for act in self.scene_ai.on_bar(self.beat_i, now, shape_now, self.perf, self.move_clock.bpm):
            k = act[0]
            if k == "map":
                self.apply_map(act[1])
                banner = "MAPA: " + act[1].upper()
                if act[2] != "parte muy movida":
                    parts.append(("¡Drop! " if act[2] == "¡drop!" else "") + f"Nuevo patrón: {act[1]}.")
            elif k == "palette":
                self.pal_target = act[1]
            elif k == "ghosts":
                self.set_family(act[1])
                if act[3] != "parte muy movida":
                    parts.append(f"Fantasmas {act[2]}.")
            elif k == "shape":
                self.start_transition(act[1], act[2])
            elif k == "bg":
                pass  # El fondo elegido al inicio se mantiene toda la partida.
            elif k == "fx":
                self.mult_target = 0.0  # no multiplicar el fondo de una partida
                if act[1]:
                    self.fx_mode = act[2]
            elif k == "note":
                self.say("¡PARTE MUY MOVIDA!", act[1], 1)
        if parts:
            self.say(banner, " ".join(parts), 1)
        elif banner or fxban:
            self.banner = (banner or fxban, 1.2)

    def finish_song(self):
        par = (self.album["duration"] if self.album else self.song.duration) * PAR_RATE * self.cfg["mult"]
        r = self.score / max(1.0, par)
        grade = "S" if r >= 1.0 else "A" if r >= 0.75 else "B" if r >= 0.5 else "C" if r >= 0.3 else "D"
        title=self.song.title
        if self.album:
            title=self.album["title"]+f" · {len(self.album['songs'])} pistas"
            key="|".join(e["path"] for e in self.album["entries"])+"|"+self.cfg["name"]
            entry=self.lib.setdefault("album_records",{}).setdefault(key,{"best":0,"grade":"","title":title})
        else: entry = self.pick[1] if self.pick else None
        newbest = bool(entry) and self.score > entry.get("best", 0)
        if newbest:
            entry["best"], entry["grade"] = self.score, grade
        self.lib["latency"] = self.latency
        pr = self.lib.setdefault("profile", dict(skill=0.5, games=0))      # la IA te recuerda para la próxima partida
        pr["skill"] = round(self.model.skill if pr.get("games", 0) == 0 else 0.6 * pr["skill"] + 0.4 * self.model.skill, 3)
        pr["games"] = pr.get("games", 0) + 1
        save_lib(self.lib)
        self.final = dict(self.stats, album=bool(self.album), score=self.score, grade=grade, title=title, diff=self.cfg["name"],
                          new=newbest, family=self.gfamily, style=self.map_style,
                          skill=int(self.model.skill * 100), adj=(int(round((difficulty_motion(self.cfg["name"],self.model.skill,self.perf)[0]*difficulty_motion(self.cfg["name"],self.model.skill,self.perf)[1]/(7.7*.885)-1)*100)) if self.cfg["name"]=="DIFÍCIL" else 0))
        self.audio.stop_song()
        self.clear_album()
        self.audio.sfx("end")
        self.reset_world(DIFFS[1], builtin_song())
        self.enter_attract("results")

    # ---------- tutorial
    def start_tutorial(self):
        self.reset_world(TUT_CFG, builtin_song(), tutorial=True)
        self.state, self.tut_step, self.tut_t = "tutorial", 0, 0.0
        self.audio.play_music("game")

    def tut_next(self):
        self.tut_step += 1
        s, self.tut_t = self.tut_step, 0.0
        self.audio.sfx("select")
        if s == 1:
            self.ghosts_on = True
        elif s == 2:                          # demostración: la música cambia mapa, colores y fantasmas
            self.apply_map("diagonales")
            self.pal_target = make_palette(0.72, 0.14, 0.8, 0.92)
            self.set_family("geométricos")
            self.set_bg("ecualizador")
            self.fx_mode, self.mult_target = "mosaico", 1.0
        elif s == 3:
            self.start_transition(CUBE, "demo")
        elif s == 4:
            self.start_transition(PLANE, "demo")
            c = self.free_cell((self.player.x, self.player.y), 3)
            if c:
                self.items.append(dict(kind="freeze", x=c[0], y=c[1], ttl=90.0))

    def update_tutorial(self, dt):
        s, self.tut_t = self.tut_step, self.tut_t + dt
        if s == 2 and self.tut_t > 4.5:
            self.mult_target = 0.0
        if s == 0 and self.stats["dots"] >= 6:
            self.tut_next()
        elif s == 1 and self.stats["caught"] >= 1:
            self.tut_next()
        elif (s == 2 and self.tut_t > 6) or (s == 3 and self.tut_t > 6.5 and not self.transitioning):
            self.tut_next()

    # ---------- flujo de pantallas
    def default_pal(self):
        return PAL_GROOVE

    def goto_songs(self):
        self.audio.stop_song()
        self.clear_album()
        self.preview_audio_path = None
        self.reset_world(DIFFS[1], builtin_song())
        self.enter_attract("songs")

    def goto_session_menu(self):
        playlist=self.pl_return
        self.goto_songs()
        if playlist: self.goto_playlists()

    def items_for_menu(self):
        return catalog_items(self.lib, self.metadata, self.query, self.artist_filter, self.diff_filter, self.order)

    def artists(self):
        rows = catalog_items(self.lib, self.metadata)
        return list({search_key(r["artist"]): r["artist"] for r in rows}.values())

    def reset_selection(self):
        self.sel = self.scroll = 0

    def cycle_artist(self, direction):
        items = self.items_for_menu()
        if not items:
            return
        current = search_key(items[min(self.sel, len(items)-1)]["artist"])
        groups = list(dict.fromkeys(search_key(it["artist"]) for it in items))
        if len(groups) > 1:
            target = groups[(groups.index(current) + direction) % len(groups)]
            self.sel = next(i for i, it in enumerate(items) if search_key(it["artist"]) == target)
        elif self.artist_filter is not None:
            self.artist_filter = None
            self.reset_selection()
        self.audio.sfx("move")

    def invalidate_analysis(self,path):
        if not path: return
        try:
            st=os.stat(path); sig=(st.st_size,st.st_mtime_ns,st.st_ctime_ns)
        except OSError: sig=None
        old=self.analysis_signatures.get(path,sig)
        self.analysis_signatures[path]=sig
        if old!=sig:
            self.cache.pop(path,None); self.preview_data.pop(path,None); self.preview_errors.pop(path,None)
            if self.preview_song is not None and self.preview_song.path==path: self.preview_song=None

    def summarize_song(self, song):
        self.invalidate_analysis(song.path)
        # Intensidad musical estimada; no equivale al modo de dificultad elegido.
        curve = np.asarray(song.curve, dtype=float)
        score = getattr(song,"intensity",min(10., max(0., 10. * float(curve.mean()))) if curve.size else None)
        self.preview_data[song.path] = dict(bpm=song.bpm, curve=curve.tolist(),
                                            score=score, surges=len(song.surges), duration=song.duration, key=getattr(song,"key",None), complexity=getattr(song,"complexity",None), difficulty_est=getattr(song,"difficulty",None), tempo_range=getattr(song,"tempo_range",None), beat_confidence=getattr(song,"beat_confidence",None))

    def update_song_preview(self):
        # Un único análisis en segundo plano, solo tras estabilizarse la selección.
        j = self.preview_job
        if j is not None and (j.song is not None or j.error):
            if j.song is not None:
                self.summarize_song(j.song)
                if j.song.path == self.preview_target or self.preview_song is None:
                    self.preview_song = j.song
            else:
                self.preview_errors[self.preview_path] = j.error
            self.preview_job, self.preview_path = None, None
        if self.state != "songs":
            if self.preview_audio_path is not None:
                if self.audio.preview: self.audio.play_music("menu")
                self.preview_audio_path = None
            return
        items = self.items_for_menu()
        path = items[min(self.sel, len(items)-1)]["entry"]["path"] if items else None
        if path != self.preview_target:
            self.invalidate_analysis(path)
            self.preview_target, self.preview_since = path, self.t
            if self.audio.preview: self.audio.play_music("menu")
            self.preview_audio_path = None
        if self.audio.ok and path and path != self.preview_audio_path and self.t-self.preview_since >= .28:
            self.preview_audio_path = path
            if not self.audio.play_song(path, preview=True): self.audio.play_music("menu")
        if path in self.cache and path not in self.preview_data:
            self.summarize_song(self.cache[path])
        if self.preview_job is not None or not path or self.t - self.preview_since <= 0.45:
            return
        if path in self.preview_data or path in self.preview_errors:
            # Completa las fichas visibles paulatinamente, sin bloquear la navegación.
            if self.t - self.preview_since < 2.0:
                return
            pending = [it["entry"]["path"] for it in items
                       if it["entry"]["path"] not in self.preview_data
                       and it["entry"]["path"] not in self.preview_errors]
            if not pending:
                return
            path = pending[0]
        self.preview_path, self.preview_job = path, Job(path)

    def open_item(self):
        self.pl_return=False
        self.clear_album()
        items = self.items_for_menu()
        if not items:
            self.msg = ("No hay coincidencias. Borra los filtros o añade MP3 con U.", 4.0)
            return
        it = items[min(self.sel, len(items) - 1)]
        self.pick = (0, it["entry"], it["entry"].get("skin", ""))
        self.sel_diff = DIFFICULTIES.index(it["difficulty"]) if it["difficulty"] in DIFFICULTIES else 1
        path = it["entry"]["path"]
        self.invalidate_analysis(path)
        if path in self.cache:
            self.goto_difficulty(self.cache[path])
        elif self.preview_song is not None and self.preview_song.path == path:
            self.cache[path] = self.preview_song
            self.goto_difficulty(self.preview_song)
        elif not self.audio.ok:
            self.msg = ("El audio no está disponible en este equipo", 4.0)
        elif self.preview_job is not None and self.preview_path == path:
            self.job, self.state = self.preview_job, "analyzing"
            self.preview_job, self.preview_path = None, None
        else:
            self.job, self.state = Job(path), "analyzing"

    def clear_album(self):
        if self.album_job:
            self.album_job.cancel()
        self.album_job = self.album = None
        self.album_index = 0

    def persist_playlists(self):
        self.lib["playlists"]=self.playlists
        self.lib["active_playlist"]=self.pl_index
        save_lib(self.lib)

    def activate_playlist(self,index):
        self.pl_index=max(0,min(len(self.playlists)-1,index))
        self.album_queue=self.playlists[self.pl_index]["paths"]
        self.pl_track=0
        self.persist_playlists()

    def playlist_entries(self):
        bypath={e["path"]:e for e in self.lib["mi_musica"]}
        return [bypath[p] for p in self.playlists[self.pl_index]["paths"] if p in bypath]

    def goto_playlists(self):
        self.end_search(); self.audio.play_music("menu"); self.preview_audio_path=None
        self.pl_edit=None; self.pl_focus=0; self.pl_track=0; self.ui_hits=[]
        self.enter_attract("playlists")

    def mark_album_track(self):
        items=self.items_for_menu()
        if not items: return
        path=items[min(self.sel,len(items)-1)]["entry"]["path"]
        if path in self.album_queue:
            self.msg=("Ya está en "+self.playlists[self.pl_index]["name"],3.)
        else:
            self.album_queue.append(path); self.persist_playlists()
            self.msg=("Añadida a "+self.playlists[self.pl_index]["name"],3.)

    def open_album(self):
        entries=self.playlist_entries(); title=self.playlists[self.pl_index]["name"]
        if not self.audio.ok:
            self.msg=("El audio no está disponible",4.); return
        if not entries:
            self.msg=("Añade canciones desde la biblioteca con Q.",4.); return
        self.clear_album(); self.pl_return=True
        self.audio.play_music("menu"); self.preview_audio_path=None
        self.pick=(0,entries[0],entries[0].get("skin","")); self.sel_diff=1
        self.album_job=AlbumJob(entries,title); self.state="analyzing"

    def switch_album_track(self, index):
        """Cambiar la referencia rítmica, no reiniciar el mundo ni los puntos."""
        a=self.album
        shift=a["starts"][index]-a["starts"][self.album_index]
        for key in ("dark_start","dark_until","dark_next","freeze_until","slow_until","combo_deadline"):
            setattr(self,key,getattr(self,key)-shift)
        self.model.catch_times=[t-shift for t in self.model.catch_times]
        self.model.last_lesson-=shift
        self.album_index=index
        self.song=a["songs"][index]
        self.skin=a["entries"][index].get("skin","")
        if self.skin not in SKINS: self.skin=""
        self.sub=step_sub(self.song.spb); self.step_t=self.song.spb/self.sub
        self.song_time=0.
        self.hit_cursor=0.0  # ataques del nuevo archivo; fase musical global intacta
        self.rings,self.onset_i=[],0
        # Conserva puntos del compás y fase incluso durante el crossfade.
        # Conserva las fases de movimiento y de fantasmas durante el crossfade.
        seed=zlib.crc32(self.song.path.encode())
        self.scene_ai=SceneAI(self.song,self.shapes,seed)
        self.scene_ai.biome=self.biome
        self.scene_ai.last_shape = self.scene_ai.last_event = self.scene_ai.last_map = self.beat_i
        self.scene_ai._set("Mismo fondo · nuevo ritmo", "crossfade 1.5 s")
        self.pal_target=self.scene_ai.palette_for(self.song.level_at(0.))
        self.say(f"PISTA {index+1}/{len(a['songs'])}",self.song.title)

    def goto_difficulty(self, song):
        song.title = self.metadata.get(song.path, {}).get("title", song.title)
        self.cur_song = song
        self.ui_hits = []
        self.state = "difficulty"

    def start_play(self):
        _, entry, skin = self.pick
        if not self.album: entry["difficulty"] = DIFFICULTIES[self.sel_diff]
        save_lib(self.lib)
        self.reset_world(DIFFS[self.sel_diff], self.cur_song, skin=skin)
        if self.album:
            # Selección del fondo para el álbum completo: un tema Undertale solo si todas las pistas lo son.
            self.album_index=0
            if not all(undertale_animation(self.metadata.get(song.path,{})) for song in self.album["songs"]): self.undertale=None
            songs=self.album["songs"]
            segments=[seg for track in songs for seg in track.segments]
            if not segments: segments=[s.segment_at(s.duration*.4) for s in songs]
            weights=[max(.001,seg.get("t1",1)-seg.get("t0",0)) for seg in segments]
            seg={key: sum(float(x[key])*w for x,w in zip(segments,weights))/sum(weights) for key in ("bassr","bright","busy","energy","level")}
            self.biome=self.scene_ai.biome=self.scene_ai.choose_biome(seg,seg["level"])
            self.biome_prev=self.biome; self.biome_mix=1.
            self.bg_style=self.bg_prev=pick_bg(seg,False,self.scene_ai.rng); self.bg_mix=1.
            self.pal=self.pal_target=self.scene_ai.palette_for(self.song.level_at(0.))
            self.scene_ai._set("Fondo fijo: "+self.biome, "análisis conjunto de la playlist")
        self.state, self.cd_t, self.cd_last = "countdown", 3.99, 4
        self.song_time = 0.0
        self.audio.play_music(None)
        self.audio.sfx("select")

    def begin_song(self):
        if not self.audio.play_song(self.album["path"] if self.album else self.song.path):
            self.msg = ("No se pudo reproducir el mp3", 4.0)
            self.goto_songs()
            return
        self.state = "play"
        self.song_time = self.latency
        self.move_clock = MovementClock(self.song, self.song_time)
        self.difficulty_clock = DifficultyClock(self.cfg["name"], self.model.skill, self.perf)
        self.movement_steps = 0
        self.hit_cursor = self.song_time
        self.hit_strength = self.bar_elapsed = 0.0
        self.visual_beat = 0.0
        bt = 0.0; self._last_bt=bt
        self.beat_total, self.beat_i, self.step_i = bt, math.floor(bt), math.floor(bt * self.sub)
        self.rings, self.onset_i = [], 0
        self.audio.sfx("go")
        self.say("¡YA!", "Comienza la canción.", 2)

    # ---------- explorador de archivos (funciona en pantalla completa)
    def br_open(self):
        start = os.path.expanduser("~/Music")
        if not os.path.isdir(start):
            start = os.path.expanduser("~")
        self.br_load(start)
        self.state = "browser"

    def br_load(self, path):
        self.br_path, items = path, []
        if path == "":
            items = [(f"{d}:\\", True) for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
        else:
            items.append(("..", True))
            try:
                names = sorted(os.listdir(path), key=str.lower)
            except Exception:
                names = []
            items += [(n, True) for n in names if not n.startswith(".") and os.path.isdir(os.path.join(path, n))]
            items += [(n, False) for n in names if n.lower().endswith(".mp3") and os.path.isfile(os.path.join(path, n))]
        self.br_items, self.br_sel, self.br_scroll = items, 0, 0

    def br_up(self):
        if self.br_path == "":
            return
        parent = os.path.dirname(self.br_path)
        if parent == self.br_path:
            parent = "" if os.name == "nt" else parent
        self.br_load(parent)

    def br_enter(self):
        if not self.br_items:
            return
        name, isdir = self.br_items[self.br_sel]
        if isdir:
            if name == "..":
                self.br_up()
            else:
                self.br_load(name if self.br_path == "" else os.path.join(self.br_path, name))
        else:
            self.msg = (add_song(self.lib, os.path.join(self.br_path, name)), 3.0)

    def br_add_all(self):
        n = sum(1 for name, d in self.br_items if not d and add_song(self.lib, os.path.join(self.br_path, name)) == "Canción añadida")
        self.msg = (f"{n} canciones añadidas", 3.0)

    def on_drop(self, path):
        if self.state in ("songs", "browser"):
            self.msg = (add_song(self.lib, path), 4.0)

    # ---------- actualización
    def update(self, dt):
        st = self.state
        if st != "songs" and self.audio.preview:
            self.audio.play_music("menu"); self.preview_audio_path=None
        if st == "pause" or (st == "settings" and self.settings_return == "pause"):
            self.audio.set_volume(dt)
            return
        if st == "analyzing":
            if self.album_job:
                j=self.album_job
                if j.error:
                    self.msg=("No se pudo preparar la playlist: "+j.error,6.); self.clear_album(); self.state="playlists"
                elif j.result:
                    songs,path,starts,lengths,duration=j.result
                    for song in songs:
                        song.title=self.metadata.get(song.path,{}).get("title",song.title)
                        self.summarize_song(song)
                    self.album=dict(songs=songs,path=path,starts=starts,lengths=lengths,duration=duration,entries=j.entries,title=j.title)
                    self.goto_difficulty(songs[0])
                self.update_common(dt); self.audio.set_volume(dt); return
            j = self.job
            if j.error:
                self.msg, self.state = ("No se pudo analizar: " + j.error, 8.0), "songs"
                if self.pick: self.preview_errors[self.pick[1]["path"]]=j.error
            elif j.song:
                self.cache[j.song.path] = j.song
                self.summarize_song(j.song)
                self.goto_difficulty(j.song)
            self.update_common(dt)
            return
        self.update_common(dt)
        self.update_song_preview()
        if st in ATTRACT:
            if self.step_tick:
                self.ghost_acc += 1.0 / self.sub
                if self.ghost_acc >= 1.0:
                    self.ghost_acc -= 1.0
                    self.move_ghosts(dict(speed=1, aware=7, error=0.1, danger=3))
        elif st == "countdown":
            self.cd_t -= dt
            n = int(self.cd_t) + 1
            if n != self.cd_last and self.cd_t > 0:
                self.cd_last = n
                self.audio.sfx("beep")
            if self.cd_t <= 0:
                self.begin_song()
        elif st in ("play", "tutorial"):
            self.update_play(dt)
            if st == "tutorial":
                self.update_tutorial(dt)
        self.audio.set_volume(dt)

    def update_common(self, dt):
        self.t += dt
        song = self.song
        previous_time = self.song_time
        previous_start = self.album["starts"][self.album_index] if self.album and self.state == "play" else 0.0
        if self.state == "play" and not song.builtin:
            pos = self.audio.song_pos()
            if self.album and pos >= 0:
                while self.album_index+1 < len(self.album["starts"]) and pos >= self.album["starts"][self.album_index+1]:
                    self.switch_album_track(self.album_index+1)
                song=self.song
                pos-=self.album["starts"][self.album_index]
            self.song_time = pos + self.latency if pos >= 0 else self.song_time + dt
        else:
            self.song_time += dt
        self.movement_steps = 0
        self.hit_strength = 0.0
        self.rhythm_dt = dt
        active = self.state in ("play", "tutorial")
        if active:
            current_start = self.album["starts"][self.album_index] if self.album and self.state == "play" else 0.0
            elapsed = (self.song_time + current_start) - (previous_time + previous_start)
            self.move_clock.advance(song, self.song_time, elapsed)
            # La lógica de juego usa segundos, no BPM. El reloj musical queda para el mapa.
            self.movement_steps = self.difficulty_clock.advance(self.cfg["name"], self.model.skill, self.perf, elapsed)
            self.bar_elapsed += max(0., min(.5, elapsed))
            # Piso de velocidad visual en temas lentos; sin cambiar los pulsos del mapa.
            self.rhythm_dt = max(0., min(.5, elapsed)) * max(.85, min(1.65, self.move_clock.bpm / 128.0))
        bt = self.move_clock.total_beats if active else song.beat_at(self.song_time)
        pb, ps = self.beat_i, self.step_i
        self.beat_total, self.beat_i, self.step_i = bt, math.floor(bt + 1e-9), math.floor(bt * self.sub + 1e-9)
        self.beat_tick, self.step_tick = self.beat_i > pb, self.step_i > ps
        self.bar_tick = self.beat_tick and self.beat_i // 4 > pb // 4
        self.pulse = (1 - (bt % 1.0)) ** 3
        self.step_t = (60.0 / self.move_clock.bpm if active else song.spb_at(self.song_time)) / self.sub
        if active:
            self.visual_beat = bt
            if self.step_tick and not song.builtin:
                # Los golpes reales conservan su posición en segundos de audio.
                a, b = min(self.hit_cursor, self.song_time), self.song_time + 1e-6
                self.hit_strength = max(song.kick_between(a,b), .9*song.snare_between(a,b), .8*song.onset_between(a,b))
                self.hit_cursor = self.song_time + 1e-6
        else:
            self.visual_beat += dt/song.spb
        self._last_bt=bt
        self.travel += self.rhythm_dt * (0.5 + 0.8 * song.energy_at(self.song_time))
        # anillos de fondo: uno por cada golpe fuerte de la canción
        if song.builtin:
            if self.beat_tick:
                self.rings.append((self.song_time, 0.8))
        else:
            while self.onset_i < len(song.onsets) and song.onsets[self.onset_i][0] <= self.song_time:
                if song.onsets[self.onset_i][1] > 0.45 and self.state == "play":
                    self.rings.append(song.onsets[self.onset_i])
                self.onset_i += 1
        self.rings = [r for r in self.rings if self.song_time - r[0] < 1.4][-14:]
        # los colores los decide la IA y se funden suavemente
        if self.state in ATTRACT:
            self.pal_target = self.default_pal()
        if self.state == "play" and not song.builtin:
            # Evolución cromática incluso en secciones largas sin cambios de mapa.
            self.pal_target=self.scene_ai.palette_for(song.level_at(self.song_time), .48*(self.travel*.025 % 2 if self.travel*.025 % 2 < 1 else 2-self.travel*.025 % 2)+.15*song.energy_at(self.song_time)+.10*song.upcoming_drop(self.song_time)+.06*math.sin(bt*math.pi/4))
        self.pal = lerp_pal(self.pal, self.pal_target, -math.expm1(-self.rhythm_dt * 2.0))
        # Animación visual acorde con el intervalo real de desplazamiento.
        k = 1-math.exp(-dt * max(18., 5.0 * self.difficulty_clock.rate)) if self.state in ("play", "tutorial") else min(1.0, dt * 18)
        for e in [self.player] + self.ghosts:
            if abs(e.x - e.vx) > GW / 2 or abs(e.y - e.vy) > GH / 2:
                e.vx, e.vy = float(e.x), float(e.y)
            else:
                e.vx += (e.x - e.vx) * k
                e.vy += (e.y - e.vy) * k
        for g in self.ghosts:
            g.fear += ((1.0 if g.mode == "flee" else 0.0) - g.fear) * min(1.0, self.rhythm_dt * 6)
        for c in list(self.flash):
            self.flash[c] -= self.rhythm_dt
            if self.flash[c] <= 0:
                del self.flash[c]
        for c in list(self.changing):
            self.changing[c] -= self.rhythm_dt
            if self.changing[c] <= 0:
                del self.changing[c]
                self.flash[c] = 0.9
        for y in range(GH):
            for x in range(GW):
                if (x, y) not in self.changing:
                    tgt, h = float(self.walls[y][x]), self.hw[y][x]
                    self.hw[y][x] = tgt if abs(tgt - h) < 0.01 else h + (tgt - h) * -math.expm1(-self.rhythm_dt * 7)
        self.wave_t += self.rhythm_dt
        for name in ("banner", "caption", "msg"):
            txt, left = getattr(self, name)
            setattr(self, name, (txt, max(0.0, left - dt)))
        if self.transitioning:
            self.trans_t += self.rhythm_dt
            s = min(1.0, self.trans_t / self.trans_dur)
            self.m = s * s * (3 - 2 * s)
            if s >= 1.0:
                self.sa, self.m, self.transitioning = self.sb, 0.0, False
        if self.transitioning:
            pw = (1 - self.m if self.sa == PLANE else 0) + (self.m if self.sb == PLANE and self.sa != PLANE else 0)
        else:
            pw = 1.0 if self.sa == PLANE else 0.0
        self.elev = 1.0 - pw
        self.shake *= math.exp(-self.rhythm_dt * 5)
        self.update_fx(self.rhythm_dt)
        self.focal = self.focal0 * (1 + (0.025 + 0.04 * self.fx_level) * self.pulse)
        self.update_camera(self.rhythm_dt)

    def update_camera(self, dt):
        if self.state in ATTRACT:
            self.M = mmul(Rx(0.5), Ry(self.t * 0.25))
            self.pan = (-2.6 if self.state == "intro" else 0.0, 0.0)
            return
        pl = self.player
        qt = quat_from_mat(frame_at(self.sa, self.sb, self.m, pl.vx + 0.5, pl.vy + 0.5))
        self.cam_q = qt if self.cam_q is None else qnlerp(self.cam_q, qt, min(1.0, dt * 7))
        self.yaw_kick *= math.exp(-dt * 2.2)
        self.roll_kick *= math.exp(-dt * 2.0)
        self.roll = self.roll_kick + self.elev * 0.10 * math.sin(self.visual_beat * 0.24) + self.fx_level * 0.05 * math.sin(self.beat_total * math.pi * 0.5)
        self.M = mmul(Rz(self.roll), mmul(Rx(0.35 * self.elev), mmul(Ry(self.yaw_kick * self.elev), mat_from_quat(self.cam_q))))
        pp, _ = blend_surf(self.sa, self.sb, self.m, pl.vx + 0.5, pl.vy + 0.5)
        q = mvec(self.M, pp)
        self.pan = (q[0] * self.elev * 0.8, q[1] * self.elev * 0.8)

    # ---------- proyección
    def project(self, q):
        d = max(0.6, CAM_D + q[2])
        s = self.focal / d
        return (self.RCX + (q[0] - self.pan[0]) * s, self.RCY + (q[1] - self.pan[1]) * s), s

    def place(self, vx, vy, lift=0.0):
        p, n = blend_surf(self.sa, self.sb, self.m, vx + 0.5, vy + 0.5)
        q, nq = mvec(self.M, p), mvec(self.M, n)
        front = -nq[0] * q[0] - nq[1] * q[1] + nq[2] * (-CAM_D - q[2]) > 0
        pt, s = self.project((q[0] + nq[0] * lift, q[1] + nq[1] * lift, q[2] + nq[2] * lift))
        return pt, s, front, q

    # ---------- dibujo del mundo
    # ======================= FONDOS, MULTIPLICAR LA ESCENA Y EFECTOS =======================
    def reset_fx(self):
        self.bg_style = "túnel" if (self.song.builtin or self.tutorial) else self.scene_ai.initial_bg()
        self.bg_prev, self.bg_mix = self.bg_style, 1.0
        self.fx_mode, self.mult_target, self.mult_amt, self.mult_vel = "eco", 0.0, 0.0, 0.0
        self.fb = None
        self.stars = [[random.uniform(0, 6.283), random.uniform(0, 1), random.uniform(0.4, 1.6)] for _ in range(140)]
        self.flash_fx, self.fx_level, self.surge = 0.0, 0.0, False
        self.diff_fx = self.cfg.get("fx", 0.7)
        self.opacity, self.panel_alpha = 0.82, 190

    def set_bg(self, style):
        if style != self.bg_style:
            self.bg_prev, self.bg_style, self.bg_mix = self.bg_style, style, 0.0

    def adapt_quality(self, dt):
        """Si el equipo va justo, baja solos los efectos más caros (y los sube si sobra potencia)."""
        self.fps_acc += dt
        self.fps_n += 1
        if self.fps_n >= 90:
            avg = self.fps_acc / self.fps_n
            self.fps_acc, self.fps_n = 0.0, 0
            if avg > 1 / 38 and self.quality > 0:
                self.quality -= 1
                self.up = 0
                self.set_render_scale()
            elif avg < 1 / 52 and self.quality < 2:
                self.up += 1
                if self.up >= 2:
                    self.quality, self.up = self.quality + 1, 0
                    self.set_render_scale()
            else:
                self.up = 0

    def update_fx(self, dt):
        song = self.song
        if self.state in PLAYING and not song.builtin:
            self.surge = song.in_surge(self.song_time)
            fx = self.diff_fx * (0.5 + 0.5 * song.busy_at(self.song_time)) + (0.2 if self.surge else 0.0)
        elif self.state in PLAYING:
            self.surge, fx = False, self.diff_fx * 0.7
        else:
            self.surge, fx = False, 0.35
        if self.soft:
            fx *= 0.35
        self.fx_level += (min(1.2, fx) - self.fx_level) * min(1.0, dt * 2.0)
        if self.state == "play" and self.step_tick and not song.builtin and not self.soft:
            hit = self.hit_strength
            if hit > 0.75:
                self.flash_fx = min(1.0, self.flash_fx + 0.6 * self.fx_level)
        # El fondo gana visibilidad en calma; el tablero gana contraste en clímax.
        # HUD y entidades conservan opacidad independiente; no parpadea con cada golpe.
        base = self.cfg.get("opa")
        if self.state in PLAYING and self.cfg["name"] in ("NORMAL", "DIFÍCIL"):
            energy=song.energy_at(self.song_time); busy=song.busy_at(self.song_time)
            tempo=max(0.,min(1.,(self.move_clock.bpm-55.)/155.))
            demand=.42*busy+.22*energy+.18*(1-self.perf)+.18*tempo
            if self.cfg["name"]=="NORMAL": base=.67+.23*demand
            else: base=.60+.31*demand
            if self.surge: base=max(base,.84)
        if base is None: base=.78
        if self.soft: base=max(base,.85)
        if self.state not in PLAYING: base=.7
        self.opacity += (base-self.opacity)*(1-math.exp(-dt*2.1))
        self.panel_alpha = 222 if self.state in PLAYING else 190
        self.flash_fx *= math.exp(-dt * 7)
        if self.bg_mix < 1.0:
            self.bg_mix = min(1.0, self.bg_mix + dt / 1.2)
        self.biome_mix = min(1.0, self.biome_mix + dt / 1.8)
        if self.state in ATTRACT and self.bg_mix >= 1.0:
            want = "túnel"
            if want != self.bg_style:
                self.set_bg(want)
        # "multiplicar": muelle amortiguado -> entra y sale suave, sin saltos
        acc = (self.mult_target - self.mult_amt) * 28.0 - self.mult_vel * 9.0
        self.mult_vel += acc * dt
        self.mult_amt = max(0.0, min(1.0, self.mult_amt + self.mult_vel * dt))
        en = 0.5 if song.builtin else song.energy_at(self.song_time)
        bass = song.band_at(0, self.song_time)
        for st_ in self.stars:
            st_[1] += st_[2] * dt * (0.12 + 0.9 * en + 1.4 * bass)
            if st_[1] > 1.25:
                st_[0], st_[1] = random.uniform(0, 6.283), 0.02

    def bg_draw(self, style, s, k):
        """Fondo animado al ritmo de la canción (espectro, graves, beats) en la superficie s."""
        if k <= 0.01:
            return
        w, h = s.get_size()
        cx, cy, m = w // 2, h // 2, min(w, h)
        pal, song, t, bt = self.pal, self.song, self.song_time, self.visual_beat
        bass, mid, high = song.band_at(0, t), song.band_at(1, t), song.band_at(2, t)
        lw = max(1, int(self.rK * 1.2))
        cos, sin = math.cos, math.sin
        if style == "túnel":
            n, sides = 11, 6
            for i in range(n):
                ph = (bt * 0.22 + i / n) % 1.0
                r = (0.03 + ph ** 1.7 * 0.95) * m * 1.1
                rot = bt * 0.04 * (1 + mid) + i * 0.15
                pts = chaikin([(cx + r * cos(rot + 2 * math.pi * j / sides), cy + r * sin(rot + 2 * math.pi * j / sides)) for j in range(sides)], 2)
                c = pal["line"] if i % 2 == 0 else pal["line2"]
                pygame.draw.polygon(s, shade(c, ((1 - ph) * 0.55 + 0.35 * bass * (1 - ph)) * k), pts, lw * (1 + int(ph * 2)))
        elif style == "horizonte":
            hy = int(h * 0.50)
            sr = int(m * (0.16 + 0.04 * bass))
            pygame.draw.circle(s, shade(pal["line2"], 0.55 * k), (cx, hy - int(sr * 0.2)), sr)
            for i in range(-14, 15):
                pygame.draw.line(s, shade(pal["line"], 0.45 * k), (cx + i * w * 0.012, hy), (cx + i * w * 0.16, h), lw)
            for j in range(12):
                z = (bt * 0.5 + j / 12) % 1.0
                y = hy + int(z ** 2.2 * (h - hy))
                pygame.draw.line(s, shade(pal["line"], (0.2 + 0.6 * z) * k * (0.7 + 0.5 * bass)), (0, y), (w, y), lw)
            pygame.draw.line(s, shade(pal["line2"], 0.8 * k), (0, hy), (w, hy), lw)
        elif style == "ecualizador":
            spec = song.spec_at(t)
            r0, n = m * (0.16 + 0.05 * bass), 64
            for j in range(n):
                v = float(spec[j if j < 32 else 63 - j])
                a = 2 * math.pi * j / n + bt * 0.05
                r1 = r0 + m * (0.05 + 0.42 * v)
                c = pal["line"] if j % 2 == 0 else pal["line2"]
                pygame.draw.line(s, shade(c, (0.35 + 0.65 * v) * k), (cx + r0 * cos(a), cy + r0 * sin(a)),
                                 (cx + r1 * cos(a), cy + r1 * sin(a)), max(2, lw * 2))
            pygame.draw.circle(s, shade(pal["line"], 0.6 * k), (cx, cy), int(r0), lw)
        elif style == "estrellas":
            for a, r, sp in self.stars:
                r1 = max(0.0, r - 0.03 * (0.5 + sp + bass * 2))
                f = min(1.0, r * 1.5)
                pygame.draw.line(s, shade(pal["line"] if sp < 1.0 else pal["line2"], (0.3 + 0.7 * f) * k),
                                 (cx + cos(a) * r1 * w * 0.75, cy + sin(a) * r1 * h * 0.75),
                                 (cx + cos(a) * r * w * 0.75, cy + sin(a) * r * h * 0.75), max(1, int(lw * (0.6 + f * 2))))
        else:                                                                   # ondas
            for layer in range(3):
                amp = m * (0.06 + 0.18 * (bass, mid, high)[layer])
                fq = (0.012, 0.02, 0.032)[layer]
                pts = [(x, cy + (layer - 1) * m * 0.22 + amp * sin(x * fq + bt * (1.5 + layer) + layer * 2)) for x in range(0, w + 8, 8)]
                pygame.draw.lines(s, shade(pal["line2"] if layer == 1 else pal["line"], (0.45 + 0.3 * (layer == 1)) * k), False, pts, lw * 2)
        for t0, sv in self.rings:                                               # un anillo por golpe fuerte
            age = t - t0
            pygame.draw.circle(s, shade(pal["ring"], 0.9 * k * max(0.0, 1 - age / 1.4) * sv), (cx, cy), int((50 + age * 520) * self.rK * 0.5), lw)

    def render_bg(self):
        A=self.bgA; A.fill((0,0,0))
        if self.state in PLAYING and self.biome != "neón":
            elapsed=self.song_time+(self.album["starts"][self.album_index] if self.album else 0.)
            duration=self.album["duration"] if self.album else self.song.duration
            # Arte a resolución de render en calidad alta; no se multiplica por la viñeta antigua.
            target=self.bgFull if self.quality>=1 else A
            draw_biome(target,self.biome,self.travel,self.pulse,1.,self.soft,elapsed/max(1.,duration),self.song.energy_at(self.song_time),(self.song.in_surge(self.song_time) or self.song.drop_between(self.song_time-1.4,self.song_time+.02)))
            if self.undertale and not self.song.builtin:
                self.bgB.fill((0,0,0))
                draw_undertale(self.bgB,self.undertale,self.travel,self.visual_beat,self.song.energy_at(self.song_time),True)
                self.bgB.fill((105,105,105),special_flags=pygame.BLEND_RGB_MULT)
                if target is A:
                    A.blit(self.bgB,(0,0),special_flags=pygame.BLEND_RGB_ADD)
                else:
                    target.blit(pygame.transform.smoothscale(self.bgB,target.get_size()),(0,0),special_flags=pygame.BLEND_RGB_ADD)
            if target is A:
                pygame.transform.smoothscale(A,(self.RW,self.RH),self.bgFull)
            return self.bgFull
        self.bg_draw(self.bg_style,A,.45)
        if self.quality >= 1: A.blit(self.vig,(0,0),special_flags=pygame.BLEND_RGB_MULT)
        return (pygame.transform.smoothscale if self.quality>=1 else pygame.transform.scale)(A,(self.RW,self.RH),self.bgFull)

    def draw_multiply(self, out, sc):
        """La propia partida se MULTIPLICA y pasa a ser parte del fondo; al calmarse vuelve a una sola."""
        a = self.mult_amt
        if a < 0.01:
            self.fb = None
            return
        a = a * a * (3 - 2 * a)
        W, H, pal, bt = self.RW, self.RH, self.pal, self.beat_total
        mode = self.fx_mode if self.quality >= 1 or self.fx_mode != "eco" else "mosaico"
        tint = mix((255, 255, 255), pal["line2"], 0.45)
        if mode == "eco":                                   # túnel de copias que giran y se alejan
            if self.fb is None:
                self.fb = pygame.Surface((self.RW2, self.RH2))
                self.fb.fill((0, 0, 0))
            tmp = pygame.transform.rotozoom(self.fb, a * 1.4 * math.sin(bt * 0.5), 1.0 + (0.03 + 0.035 * self.pulse) * a)
            lay = pygame.Surface((self.RW2, self.RH2))
            lay.blit(tmp, ((self.RW2 - tmp.get_width()) // 2, (self.RH2 - tmp.get_height()) // 2))
            f = 0.66 * a
            lay.fill((int(tint[0] * f), int(tint[1] * f), int(tint[2] * f)), special_flags=pygame.BLEND_RGB_MULT)
            out.blit(pygame.transform.scale(lay, (W, H)), (0, 0), special_flags=pygame.BLEND_RGB_ADD)
            return
        if mode == "mosaico":                               # 8 copias que salen del centro a su casilla
            small = pygame.transform.smoothscale(sc, (W // 3, H // 3))
            cols = [pal["line"], pal["line2"], pal["wall"]]
            i = 0
            for gy in range(3):
                for gx in range(3):
                    if gx == 1 and gy == 1:
                        continue
                    px = W // 3 + (gx * (W // 3) - W // 3) * a + math.sin(bt * math.pi + i) * 6 * a
                    py = H // 3 + (gy * (H // 3) - H // 3) * a
                    c = mix((255, 255, 255), cols[i % 3], 0.55)
                    cp = small.copy()
                    cp.fill((int(c[0] * 0.75 * a), int(c[1] * 0.75 * a), int(c[2] * 0.75 * a)), special_flags=pygame.BLEND_RGB_MULT)
                    out.blit(cp, (px, py), special_flags=pygame.BLEND_RGB_ADD)
                    i += 1
        elif mode == "espejo":                              # caleidoscopio: 4 reflejos del centro
            cw, ch = W // 2, H // 2
            ox, oy = int(W // 4 + math.sin(bt * 0.25) * W * 0.03 * a), int(H // 4 + math.cos(bt * 0.2) * H * 0.03 * a)
            c = sc.subsurface((ox, oy, cw, ch))
            for img, pos in ((c, (0, 0)), (pygame.transform.flip(c, True, False), (cw, 0)),
                             (pygame.transform.flip(c, False, True), (0, ch)), (pygame.transform.flip(c, True, True), (cw, ch))):
                t_ = img.copy()
                t_.fill((int(tint[0] * 0.7 * a), int(tint[1] * 0.7 * a), int(tint[2] * 0.7 * a)), special_flags=pygame.BLEND_RGB_MULT)
                out.blit(t_, pos, special_flags=pygame.BLEND_RGB_ADD)
        else:                                               # órbita: 6 copias girando alrededor
            small = pygame.transform.smoothscale(sc, (W // 3, H // 3))
            for i in range(6):
                ang = bt * 0.35 + i * math.pi / 3
                rad = a * min(W, H) * 0.34
                img = pygame.transform.rotozoom(small, math.degrees(ang) * 0.5 * a, (0.5 + 0.25 * math.sin(bt * 0.5 + i)) * (0.5 + 0.5 * a))
                img.fill((int(tint[0] * 0.8 * a), int(tint[1] * 0.8 * a), int(tint[2] * 0.8 * a)), special_flags=pygame.BLEND_RGB_MULT)
                out.blit(img, (W / 2 + math.cos(ang) * rad * 1.55 - img.get_width() / 2, H / 2 + math.sin(ang) * rad - img.get_height() / 2),
                         special_flags=pygame.BLEND_RGB_ADD)

    def post_fx(self, out):
        """Efectos de pantalla: más y más fuertes en DIFÍCIL y en las partes movidas (F4 los suaviza)."""
        f, W, H, pal = self.fx_level, self.RW, self.RH, self.pal
        if self.soft:
            return
        if f > 0.45:                                        # bandas de color que barren la pantalla
            hgt = max(2, int(H * 0.10))
            for i in range(3):
                y = int(((self.beat_total * 0.18 + i / 3) % 1.0) * H)
                band = pygame.Surface((W, hgt))
                band.fill(shade(pal["line2"] if i % 2 else pal["line"], 0.10 * f))
                out.blit(band, (0, y), special_flags=pygame.BLEND_RGB_ADD)
        if self.flash_fx > 0.02:                            # destello de color en los golpes fuertes
            out.fill(shade(mix(pal["line2"], (255, 255, 255), 0.3), 0.18 * self.flash_fx), special_flags=pygame.BLEND_RGB_ADD)
        if f > 0.7 and self.quality >= 2:                   # ondulación horizontal
            tmp = out.copy()
            amp = int(self.rK * 7 * (f - 0.6) * (0.4 + self.pulse))
            n = 36
            sh = H // n
            for i in range(n):
                out.blit(tmp, (int(math.sin(self.beat_total * 2.0 + i * 0.5) * amp), i * sh), (0, i * sh, W, sh))
        if f > 0.85 and self.quality >= 2 and self.pulse > 0.3:      # aberración cromática en el golpe
            d = max(1, int(self.rK * (3 + 5 * self.pulse) * (f - 0.7) * 2))
            r, b = out.copy(), out.copy()
            r.fill((255, 0, 0), special_flags=pygame.BLEND_RGB_MULT)
            b.fill((0, 0, 255), special_flags=pygame.BLEND_RGB_MULT)
            out.fill((0, 255, 0), special_flags=pygame.BLEND_RGB_MULT)
            out.blit(r, (-d, 0), special_flags=pygame.BLEND_RGB_ADD)
            out.blit(b, (d, 0), special_flags=pygame.BLEND_RGB_ADD)

    def draw_world(self, sc):
        pal, M, song = self.pal, self.M, self.song
        bass = song.bass_at(self.song_time)
        en = 0.5 if song.builtin else song.energy_at(self.song_time)
        V = [[(mvec(M, p), mvec(M, n)) for p, n in (blend_surf(self.sa, self.sb, self.m, ui, vi) for ui in range(GW + 1))]
             for vi in range(GH + 1)]
        hh = WALL_H * self.elev * (1 + 0.6 * bass)
        self.fit_playfield(V, hh)
        show_dots = self.state in PLAYING
        bk, bkon = self.backing, self.opacity > 0.05                       # capa opaca detrás del tablero
        if bkon:
            bk.fill((0, 0, 0))
            bcol = tuple(max(3, c) for c in shade(pal["floor"], 0.35))
        items = []
        for y in range(GH):
            for x in range(GW):
                cs = [V[y][x], V[y][x + 1], V[y + 1][x + 1], V[y + 1][x]]
                z = sum(c[0][2] for c in cs) / 4
                cen = [sum(c[0][i] for c in cs) / 4 for i in range(3)]
                nav = [sum(c[1][i] for c in cs) for i in range(3)]
                front = -nav[0] * cen[0] - nav[1] * cen[1] + nav[2] * (-CAM_D - cen[2]) > 0
                base = [self.project(c[0])[0] for c in cs]
                hw, rt = self.hw[y][x], None
                if hw > 0.04:
                    sk, hgt = 0.55 + 0.45 * hw, hh * hw
                    rt = chaikin([self.project((cen[0] + (c[0][0] - cen[0]) * sk + c[1][0] * hgt,
                                                cen[1] + (c[0][1] - cen[1]) * sk + c[1][1] * hgt,
                                                cen[2] + (c[0][2] - cen[2]) * sk + c[1][2] * hgt))[0] for c in cs], 2, 0.15)
                rb = chaikin(inset(base, 0.95), 2, 0.15)                      # casillas redondeadas
                items.append((z, 0, (x, y, rb, rt, front, hw)))
                if show_dots and self.dots[y][x] and front:
                    pt, s = self.project((cen[0] + nav[0] * 0.02, cen[1] + nav[1] * 0.02, cen[2] + nav[2] * 0.02))
                    items.append((z - 0.01, 1, (pt, max(1, int(0.045 * s * (1 + 0.6 * self.pulse))))))
        items.sort(key=lambda i: -i[0])
        for z, kind, d in items:
            if kind == 1:
                pygame.draw.circle(sc, pal["dot"], (int(d[0][0]), int(d[0][1])), d[1])
                continue
            x, y, rb, rt, front, hw = d
            if front:
                fl = self.flash.get((x, y), 0)
                fill = shade(pal["floor"], 0.8 + 0.8 * bass + 0.5 * en)
                if fl:
                    fill = mix(fill, (255, 255, 255), min(1, fl))
                pygame.draw.polygon(sc, fill, rb)
                if bkon:
                    pygame.draw.polygon(bk, bcol, rb)
                pygame.draw.polygon(sc, shade(pal["line"], 0.28 + 0.30 * self.pulse + 0.30 * en), rb, self.w1)
                if rt:
                    kb = 0.4 + 0.6 * hw
                    hull = convex_hull(rb + rt)                         # cuerpo del muro: blando, sin aristas
                    if len(hull) >= 3:
                        pygame.draw.polygon(sc, shade(pal["wall"], 0.10 * kb), hull)
                        if bkon:
                            pygame.draw.polygon(bk, bcol, hull)
                        pygame.draw.polygon(sc, shade(pal["line"], 0.45 * kb), hull, self.w1)
                    pygame.draw.polygon(sc, shade(pal["wall"], 0.16 * kb), rt)
                    if bkon:
                        pygame.draw.polygon(bk, bcol, rt)
                    pygame.draw.polygon(sc, shade(pal["wall"], (0.7 + 0.3 * self.pulse) * kb), rt, self.w2)
            else:
                pygame.draw.polygon(sc, shade(pal["line"], 0.15), rt if rt else rb, self.w1)
        if self.wave_t < 1.0 and self.state in PLAYING:
            k = 1 - self.wave_t
            pygame.draw.circle(sc, shade(pal["line2"], k), (int(self.player_pt[0]), int(self.player_pt[1])),
                               int(self.wave_t * 700 * self.rK), max(1, int(5 * k * self.rK)))
        if self.show_paths:
            for g in self.ghosts:
                pts = [self.place(g.x, g.y, 0.08)] + [self.place(c[0], c[1], 0.08) for c in g.path]
                for p0, p1 in zip(pts, pts[1:]):
                    if p0[2] and p1[2] and abs(p0[0][0] - p1[0][0]) < 300 * self.rK:
                        pygame.draw.line(sc, shade(pal["ghosts"][g.idx % 5], 0.8), p0[0], p1[0], self.w2)

    def ghost_shape(self, tr, kind, cx, cy, r, col, front):
        lw = self.w2
        fill = shade(col, 0.5)
        if kind == "classic":
            pygame.draw.circle(tr, col, (cx, cy - int(r * 0.1)), r)
            pygame.draw.rect(tr, col, (cx - r, cy - int(r * 0.1), 2 * r, int(r * 0.95)), border_radius=int(r * 0.45))
        elif kind == "orb":
            pygame.draw.circle(tr, fill, (cx, cy), r)
            pygame.draw.circle(tr, col, (cx, cy), r, lw)
            pygame.draw.circle(tr, col, (cx, cy), int(r * 0.4))
        elif kind == "square":
            pygame.draw.rect(tr, fill, (cx - r, cy - r, 2 * r, 2 * r), border_radius=int(r * 0.55))
            pygame.draw.rect(tr, col, (cx - r, cy - r, 2 * r, 2 * r), lw, border_radius=int(r * 0.55))
        else:
            if kind == "hex":
                pts = [(cx + r * math.cos(k * math.pi / 3), cy + r * math.sin(k * math.pi / 3)) for k in range(6)]
            elif kind == "diamond":
                pts = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
            elif kind == "tri":
                pts = [(cx, cy - r), (cx + r, cy + r * 0.8), (cx - r, cy + r * 0.8)]
            else:                                                           # estrella
                pts = [(cx + (r if k % 2 == 0 else r * 0.45) * math.cos(k * math.pi / 4 - math.pi / 2),
                        cy + (r if k % 2 == 0 else r * 0.45) * math.sin(k * math.pi / 4 - math.pi / 2)) for k in range(8)]
            pts = chaikin(pts, 2, 0.2)                                      # esquinas redondeadas
            pygame.draw.polygon(tr, fill, pts)
            pygame.draw.polygon(tr, col, pts, lw)
        if front and kind in ("classic", "square", "hex", "star", "diamond"):
            for dx in (-r // 3, r // 3):
                pygame.draw.circle(tr, (255, 255, 255), (cx + dx, cy - r // 4), max(2, r // 5))

    def draw_entity(self, tr, e, pac=False):
        pal = self.pal
        pt, s, front, q = self.place(e.vx, e.vy, 0.3 * self.elev)
        cx, cy = int(pt[0]), int(pt[1])
        if pac:
            col = shade(pal["player"], 1.0 if front else 0.22)
            r = max(4, int(0.30 * s))
            self.player_pt = (cx, cy)
            p0 = self.place(e.vx, e.vy)[0]
            p1 = self.place(e.vx + e.dir[0] * 0.3, e.vy + e.dir[1] * 0.3)[0]
            ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
            pygame.draw.circle(tr, col, (cx, cy), r)
            m = 0.12 + 0.45 * abs(math.sin(self.beat_total * math.pi * 2))
            pts = [(cx, cy)] + [(cx + math.cos(ang - m + 2 * m * i / 8) * r * 1.2,
                                 cy + math.sin(ang - m + 2 * m * i / 8) * r * 1.2) for i in range(9)]
            pygame.draw.polygon(tr, (0, 0, 0), pts)
            return
        kind = FAMILIES[self.skin or self.gfamily][e.band]
        frozen, slowed = self.song_time < self.freeze_until, self.song_time < self.slow_until
        base = mix(pal["ghosts"][e.idx % 5], (140, 180, 255), 0.5 * e.fear)
        if frozen:
            base = mix(base, (190, 240, 255), 0.8)
        elif slowed:
            base = mix(base, (190, 150, 255), 0.45)
        col = shade(base, 1.0 if front else 0.22)
        size = 1.0 + (0.0 if frozen else 0.45 * self.song.band_at(e.band, self.song_time))   # late con su banda
        r = max(4, int(0.30 * s * size))
        self.ghost_shape(tr, kind, cx, cy, r, col, front)
        if self.skin and front:
            # Halo rítmico exclusivo de la canción configurada; no altera la IA ni los ítems.
            pulse = 0.5 + 0.5 * math.sin(self.beat_total * math.tau)
            rr = max(r + 2, int(r * (1.18 + 0.12 * pulse)))
            pygame.draw.circle(tr, shade(base, 0.65 + 0.35 * pulse), (cx, cy), rr, self.w1)
        if frozen and front:                                                   # hielo: aro y cristales
            pygame.draw.circle(tr, (230, 250, 255), (cx, cy), int(r * 1.45), self.w2)
            for k in range(6):
                a = k * math.pi / 3 + 0.3
                pygame.draw.line(tr, (255, 255, 255), (cx + math.cos(a) * r * 1.2, cy + math.sin(a) * r * 1.2),
                                 (cx + math.cos(a) * r * 1.7, cy + math.sin(a) * r * 1.7), self.w2)
        elif slowed and front:                                                 # reloj: onda lenta
            pygame.draw.circle(tr, (190, 150, 255), (cx, cy), int(r * (1.25 + 0.3 * ((self.beat_total * 0.5) % 1.0))), self.w1)

    def draw_items(self, tr):
        for it in self.items:
            if it["ttl"] < 3 and int(self.visual_beat * 2) % 2:
                continue
            pt, s, front, _ = self.place(it["x"], it["y"], 0.3 * self.elev)
            if not front:
                continue
            cx, cy = int(pt[0]), int(pt[1])
            r, lw = max(6, int(0.34 * s * (1 + 0.12 * self.pulse))), self.w2
            if it["kind"] == "freeze":                                          # copo de nieve
                col = (200, 240, 255)
                pygame.draw.circle(tr, shade(col, 0.35), (cx, cy), r)
                pygame.draw.circle(tr, col, (cx, cy), r, lw)
                for k in range(3):
                    a = k * math.pi / 3 + self.visual_beat * 0.24
                    dx, dy = math.cos(a) * r * 0.85, math.sin(a) * r * 0.85
                    pygame.draw.line(tr, (255, 255, 255), (cx - dx, cy - dy), (cx + dx, cy + dy), lw)
                    for sg in (-1, 1):
                        ex, ey, pa = cx + sg * dx * 0.6, cy + sg * dy * 0.6, a + math.pi / 2
                        pygame.draw.line(tr, col, (ex - math.cos(pa) * r * 0.22, ey - math.sin(pa) * r * 0.22),
                                         (ex + math.cos(pa) * r * 0.22, ey + math.sin(pa) * r * 0.22), max(1, lw // 2))
            elif it["kind"] == "dark":
                col = ITEM_COLORS["dark"]
                pygame.draw.circle(tr, (35, 12, 48), (cx, cy), r)
                pygame.draw.circle(tr, col, (cx, cy), r, lw)
                pygame.draw.circle(tr, col, (cx-2, cy), max(3, int(r*.58)))
                pygame.draw.circle(tr, (12, 8, 25), (cx+int(r*.25), cy-int(r*.22)), max(3,int(r*.55)))
            else:                                                                # reloj
                col = (190, 150, 255)
                pygame.draw.circle(tr, shade(col, 0.35), (cx, cy), r)
                pygame.draw.circle(tr, col, (cx, cy), r, lw)
                a = self.visual_beat * 0.94
                pygame.draw.line(tr, (255, 255, 255), (cx, cy), (cx + math.cos(a - math.pi / 2) * r * 0.75, cy + math.sin(a - math.pi / 2) * r * 0.75), lw)
                pygame.draw.line(tr, col, (cx, cy), (cx + math.cos(a * 0.12 - math.pi / 2) * r * 0.5, cy + math.sin(a * 0.12 - math.pi / 2) * r * 0.5), lw + 1)

    # ---------- interfaz (se dibuja en unidades de diseño y se escala a la pantalla)
    def sx(self, v):
        return int(round(v * self.K))

    def R(self, r):
        return pygame.Rect(self.sx(r[0]), self.sx(r[1]), max(1, self.sx(r[2])), max(1, self.sx(r[3])))

    def text_font(self,font,s):
        if self.cjk_path and any(0x3000<=ord(c)<=0x9fff or 0xac00<=ord(c)<=0xd7af for c in s):
            size=max(10,font.get_height()-2)
            if size not in self.cjk_fonts: self.cjk_fonts[size]=pygame.font.Font(self.cjk_path,size)
            return self.cjk_fonts[size]
        return font

    def txt(self, font, s, color, pos, anchor="topleft"):
        img = self.text_font(font,s).render(s, True, color)
        self.screen.blit(img, img.get_rect(**{anchor: (self.sx(pos[0]), self.sx(pos[1]))}))

    def tw(self, font, s):
        return self.text_font(font,s).size(s)[0] / self.K

    def fit(self, font, s, w):
        if self.tw(font, s) <= w:
            return s
        while len(s) > 3 and self.tw(font, s + "…") > w:
            s = s[:-1]
        return s + "…"

    def wrap(self, font, text, width):
        lines, cur = [], ""
        for wd in text.split():
            t = (cur + " " + wd).strip()
            if self.tw(font, t) <= width:
                cur = t
            else:
                if cur: lines.append(cur)
                cur = wd
        return lines + ([cur] if cur else [])

    def drect(self, color, rect, width=0, radius=0):
        pygame.draw.rect(self.screen, color, self.R(rect), max(1, self.sx(width)) if width else 0, border_radius=self.sx(radius))

    def dcirc(self, color, c, r, width=0):
        pygame.draw.circle(self.screen, color, (self.sx(c[0]), self.sx(c[1])), max(1, self.sx(r)), max(1, self.sx(width)) if width else 0)

    def dline(self, color, a, b, w=1):
        pygame.draw.line(self.screen, color, (self.sx(a[0]), self.sx(a[1])), (self.sx(b[0]), self.sx(b[1])), max(1, self.sx(w)))

    def dpoly(self, color, pts, width=0):
        pygame.draw.polygon(self.screen, color, [(self.sx(x), self.sx(y)) for x, y in pts], max(1, self.sx(width)) if width else 0)

    def panel(self, rect, accent, title=None, alpha=None):
        if alpha is None:
            alpha = self.panel_alpha
        x, y, w, h = rect
        s = pygame.Surface((max(1, self.sx(w)), max(1, self.sx(h))), pygame.SRCALPHA)
        rad = self.sx(14)
        pygame.draw.rect(s, (9, 11, 23, alpha), (0, 0, s.get_width(), s.get_height()), border_radius=rad)
        pygame.draw.rect(s, (*UI_ACC, 125), (0, 0, s.get_width(), s.get_height()), max(1, self.sx(2)), border_radius=rad)
        pygame.draw.rect(s, (*UI_ACC, 255), (self.sx(16), 0, self.sx(44), max(2, self.sx(3))), border_radius=2)
        self.screen.blit(s, (self.sx(x), self.sx(y)))
        if title:
            self.txt(self.f_mono, title, UI_ACC, (x + 18, y + 12))

    def btn(self, rect, key, label, color, primary=True):
        x, y, w, h = rect
        s = pygame.Surface((max(1, self.sx(w)), max(1, self.sx(h))), pygame.SRCALPHA)
        pygame.draw.rect(s, (*color, 70 if primary else 25), (0, 0, s.get_width(), s.get_height()), border_radius=self.sx(10))
        pygame.draw.rect(s, (*color, 230 if primary else 120), (0, 0, s.get_width(), s.get_height()), max(1, self.sx(2)), border_radius=self.sx(10))
        self.screen.blit(s, (self.sx(x), self.sx(y)))
        self.txt(self.f_mono, key, color, (x + 16, y + h / 2), "midleft")
        key_w=max(58,self.tw(self.f_mono,key)+30)
        self.txt(self.f_m, self.fit(self.f_m,label,w-key_w-14), (255, 255, 255), (x + key_w, y + h / 2), "midleft")

    def card(self, rect, color, selected, active=True):
        x, y, w, h = rect
        s = pygame.Surface((max(1, self.sx(w)), max(1, self.sx(h))), pygame.SRCALPHA)
        pygame.draw.rect(s, (*color, 80 if selected else 18), (0, 0, s.get_width(), s.get_height()), border_radius=self.sx(14))
        pygame.draw.rect(s, (*color, 255 if selected else 90), (0, 0, s.get_width(), s.get_height()),
                         max(1, self.sx(3 if selected and active else 2)), border_radius=self.sx(14))
        self.screen.blit(s, (self.sx(x), self.sx(y)))

    def draw_title(self, x, y):
        a, b = self.pal["line"], self.pal["line2"]
        for i, ch in enumerate("PAC-RITMO"):
            img = self.f_t.render(ch, True, mix(a, b, (math.sin(self.t * 1.0 + i * 0.5) + 1) / 2))
            self.screen.blit(img, (self.sx(x), self.sx(y)))
            x += img.get_width() / self.K + 1

    def hud_layout(self):
        """Zonas independientes: cabecera, campo de juego y pie. Unidades del HUD."""
        dw, dh = self.DW, self.DH
        m, gap = 44, 24
        left, mini = 240, 188
        music_x, music_w = m + left + gap, dw - 2*m - left - mini - 2*gap
        ai_w, stats_w = 378, 292
        foot_x = m + ai_w + gap
        foot_w = dw - m - stats_w - gap - foot_x
        tutorial = self.state == "tutorial"
        return dict(score=(m, 36, left, 98), song=(music_x, 36, music_w, 120 if tutorial else 98),
                    mini=(dw-m-mini, 36, mini, 110), effects=(music_x, 162 if tutorial else 140, music_w, 26),
                    ai=(m, dh-140, ai_w, 100), stats=(dw-m-stats_w, dh-132, stats_w, 92),
                    notice=(foot_x, dh-117, foot_w, 70),
                    field=(m, 198 if tutorial else 178, dw-m, dh-156))

    def fit_playfield(self, vertices, wall_height):
        """Ajuste sólo de cámara: deja el tablero dentro del área libre del HUD.
        Incluye la proyección 3D y las paredes, incluso durante una transformación.
        No cambia posiciones, colisiones, velocidad ni temporizadores.
        """
        if self.state not in PLAYING and not (self.state=="settings" and self.settings_return=="pause"):
            self.RCX, self.RCY = self.RW//2, int(self.RH*.5 + 8*self.rK)
            self.focal = self.focal0 * (1 + (0.025 + 0.04*self.fx_level)*self.pulse)
            return
        x0, y0, x1, y1 = self.hud_layout()["field"]
        self.RCX = int((x0+x1)*.5*self.rK)
        self.RCY = int((y0+y1)*.5*self.rK)
        # Margen para fantasmas, halos, muros y pequeñas sacudidas de cámara.
        limit_x = max(1, ((x1-x0)*.5-30)*self.rK)
        limit_y = max(1, ((y1-y0)*.5-24)*self.rK)
        desired = self.focal0 * (1 + (0.025 + 0.04*self.fx_level)*self.pulse)
        extent_x = extent_y = 0.0
        for row in vertices:
            for q, n in row:
                for lift in (0.0, wall_height):
                    px, py, pz = (q[i]+n[i]*lift for i in range(3))
                    d = max(.6, CAM_D+pz)
                    extent_x = max(extent_x, abs(px-self.pan[0])/d)
                    extent_y = max(extent_y, abs(py-self.pan[1])/d)
        self.focal = min(desired, limit_x/max(.001,extent_x), limit_y/max(.001,extent_y))

    def hud_meter(self, x, y, w, value, color, height=4):
        self.drect((36, 40, 63), (x,y,w,height), 0, 2)
        value = max(0.0, min(1.0, value))
        if value > 0:
            self.drect(color, (x,y,w*value,height), 0, 2)

    def draw_hud(self):
        pal, acc = self.pal, UI_ACC
        L = self.hud_layout()
        now = self.song_time
        # Cabecera: la puntuación tiene jerarquía; el combo no invade el número.
        x,y,w,h = L["score"]
        self.panel((x,y,w,h), acc, None, 228)
        self.txt(self.f_mono, "// PUNTUACIÓN", acc, (x+16,y+10))
        combo = self.combo > 1 and now < self.combo_deadline
        if combo:
            self.txt(self.f_xs, self.fit(self.f_xs, f"COMBO x{self.combo}", 95), (255,209,106), (x+w-14,y+10), "topright")
        score_text = f"{self.score:,}"
        score_font = self.f_score if self.tw(self.f_score,score_text) <= w-32 else self.f_m
        self.txt(score_font, self.fit(score_font,score_text,w-32), UI_FG, (x+16,y+29))
        self.txt(self.f_xs, self.fit(self.f_xs, f"{self.cfg['name']}  ·  PUNTOS x{self.cfg['mult']:g}", w-32), UI_MUTED, (x+17,y+77))

        # Canción: título, artista y avance; el tiempo del álbum sigue siendo acumulado.
        x,y,w,h = L["song"]
        self.panel((x,y,w,h), acc, None, 228)
        if self.state == "tutorial":
            title, text, _ = TUT_STEPS[self.tut_step]
            self.txt(self.f_mono, f"// TUTORIAL  {self.tut_step+1}/{len(TUT_STEPS)}", acc, (x+16,y+10))
            self.txt(self.f_mono_s, "ESC SALTAR", UI_MUTED, (x+w-16,y+12), "topright")
            self.txt(self.f_m, self.fit(self.f_m,title,w-32), UI_FG, (x+16,y+29))
            for i, line in enumerate(self.wrap(self.f_s,text,w-32)[:3]):
                self.txt(self.f_s,line,UI_FG,(x+16,y+55+i*20))
        else:
            self.txt(self.f_mono, "// EN REPRODUCCIÓN", acc, (x+16,y+10))
            right = (f"{self.album_index+1}/{len(self.album['songs'])}  ·  " if self.album else "") + f"{self.move_clock.bpm:.0f} BPM"
            self.txt(self.f_mono_s,right,UI_MUTED,(x+w-16,y+12),"topright")
            meta = self.metadata.get(self.song.path,{})
            self.txt(self.f_m,self.fit(self.f_m,self.song.title,w-32),UI_FG,(x+16,y+28))
            subtitle = " · ".join(v for v in (meta.get("artist", ""), self.album["title"] if self.album else meta.get("album", "")) if v)
            if subtitle:
                self.txt(self.f_xs,self.fit(self.f_xs,subtitle,w-32),UI_MUTED,(x+16,y+54))
            elapsed = self.album["starts"][self.album_index]+now if self.album else now
            duration = self.album["duration"] if self.album else self.song.duration
            timing = f"{mmss(elapsed)} / {mmss(duration)}"
            time_w = self.tw(self.f_mono_s,timing)+16
            self.hud_meter(x+16,y+80,w-32-time_w,elapsed/max(1,duration),acc,5)
            self.txt(self.f_mono_s,timing,UI_MUTED,(x+w-16,y+82),"midright")

        # Minimapa compacto, con la misma limitación de visión que en la V5.
        x,y,w,h = L["mini"]
        self.panel((x,y,w,h),acc,None,228)
        self.txt(self.f_mono,"// MINIMAPA",acc,(x+16,y+10))
        c = min((w-32)/GW,(h-34)/GH)
        ox,oy = x+(w-GW*c)/2,y+28
        dark = self.darkness_amount() > .15
        def visible(gx,gy):
            return not dark or wdist((gx,gy),(self.player.x,self.player.y),self.wv)<=2
        for gy in range(GH):
            for gx in range(GW):
                if not visible(gx,gy): continue
                if self.walls[gy][gx]:
                    self.drect(pal["wall"],(ox+gx*c,oy+gy*c,c-1,c-1),0,2)
                elif self.dots[gy][gx]:
                    self.dcirc(shade(pal["dot"],.65),(ox+(gx+.5)*c,oy+(gy+.5)*c),1)
        for it in self.items:
            if visible(it["x"],it["y"]):
                self.dcirc(ITEM_COLORS[it["kind"]],(ox+(it["x"]+.5)*c,oy+(it["y"]+.5)*c),3,1)
        for g in self.ghosts:
            if visible(g.x,g.y): self.dcirc(pal["ghosts"][g.idx%5],(ox+(g.x+.5)*c,oy+(g.y+.5)*c),2.8)
        self.dcirc(pal["player"],(ox+(self.player.x+.5)*c,oy+(self.player.y+.5)*c),3.7)

        # Efectos: una sola franja, aparece sólo cuando hay un efecto activo.
        fz,sl = self.cfg.get("fz",(5.,8.))
        eff = []
        if now < self.freeze_until: eff.append(("CONGELADOS",ITEM_COLORS["freeze"],(self.freeze_until-now)/fz))
        if now < self.slow_until: eff.append(("LENTOS",ITEM_COLORS["slow"],(self.slow_until-now)/sl))
        if now < self.dark_until: eff.append(("OSCURIDAD IA",ITEM_COLORS["dark"],(self.dark_until-now)/self.dark_duration))
        x,y,w,h = L["effects"]
        if eff:
            ew = min(190,(w-8*(len(eff)-1))/len(eff))
            sx = x+(w-(ew*len(eff)+8*(len(eff)-1)))/2
            for i,(label,col,value) in enumerate(eff):
                xx = sx+i*(ew+8)
                self.panel((xx,y,ew,h),col,None,225)
                self.txt(self.f_mono_s,label,col,(xx+10,y+h/2),"midleft")
                bar_x = xx+10+self.tw(self.f_mono_s,label)+10
                if xx+ew-10>bar_x: self.hud_meter(bar_x,y+h/2-2,xx+ew-10-bar_x,value,col)

        # Pie asimétrico: decisión de la IA a la izquierda, progreso a la derecha.
        x,y,w,h = L["ai"]
        ai = self.scene_ai
        self.panel((x,y,w,h),acc,None,222)
        self.txt(self.f_mono,"// IA DE ESCENA",acc,(x+15,y+9))
        lvl = self.song.level_at(now) if not self.song.builtin else 1
        for i in range(4):
            self.drect(acc if i<=lvl else (45,48,75),(x+w-67+i*13,y+13,10,5),0,2)
        self.txt(self.f_m,self.fit(self.f_m,ai.decision,w-30),UI_FG,(x+15,y+27))
        self.txt(self.f_xs,self.fit(self.f_xs,ai.reason,w-30),UI_MUTED,(x+15,y+52))
        self.dline((43,45,67),(x+15,y+72),(x+w-15,y+72))
        # Cada indicador de fantasma vive en su propia columna, nunca encima del texto.
        label_w = 136
        desc = f"{self.gfamily.upper()} · {self.cur_profile_name.upper()}"
        self.txt(self.f_mono_s,self.fit(self.f_mono_s,desc,label_w-8),UI_MUTED,(x+15,y+81))
        step=(w-30-label_w)/max(1,len(self.ghosts))
        for i,g in enumerate(self.ghosts):
            xx=x+15+label_w+i*step
            mode="ICE" if now<self.freeze_until else ("A*" if g.mode=="flee" else "BFS")
            self.dcirc(pal["ghosts"][g.idx%5],(xx+4,y+86),3.5)
            self.txt(self.f_mono_s,mode,UI_MUTED,(xx+11,y+86),"midleft")

        x,y,w,h = L["stats"]
        self.panel((x,y,w,h),acc,None,222)
        dim=NAMES[self.sb if self.transitioning else self.sa]
        scene=self.biome.upper() + (" / UT" if self.undertale else "")
        self.txt(self.f_mono,self.fit(self.f_mono,f"// {scene} · {dim}",w-30),acc,(x+15,y+9))
        md=self.model
        adj=(int(round((difficulty_motion(self.cfg["name"],md.skill,self.perf)[0]*difficulty_motion(self.cfg["name"],md.skill,self.perf)[1]/(7.7*.885)-1)*100)) if self.cfg["name"]=="DIFÍCIL" else 0)
        for i,(label,value) in enumerate((("ATRAPADOS",self.stats["caught"]),("PUNTOS",self.stats["dots"]),("RONDAS",self.stats["rounds"]))):
            xx=x+15+i*(w-30)/3
            self.txt(self.f_mono_s,label,UI_MUTED,(xx,y+28))
            self.txt(self.f_m,self.fit(self.f_m,str(value),(w-30)/3-6),UI_FG,(xx,y+45))
        self.txt(self.f_mono_s,f"NIVEL {int(md.skill*100)}%",UI_MUTED,(x+15,y+73))
        self.hud_meter(x+86,y+76,75,md.skill,acc)
        self.txt(self.f_mono_s,(f"IA {adj:+d}% VEL." if self.cfg["name"]=="DIFÍCIL" else "VEL. FIJA"),UI_MUTED,(x+w-15,y+73),"topright")

        # Las notificaciones comparten una zona; se ajustan, sin superponerse al tablero.
        x,y,w,h = L["notice"]
        banner,bt=self.banner; cap,ct=self.caption
        if bt>0 or ct>0:
            line = banner if bt>0 else cap
            font = self.f_m if bt>0 else self.f_s
            secondary = cap if bt>0 and ct>0 and cap!=banner else ""
            nw=min(w,max(160,self.tw(font,line)+42,self.tw(self.f_xs,secondary)+42))
            nx=x+(w-nw)/2; nh=54 if secondary else 36; ny=y+(h-nh)/2
            self.panel((nx,ny,nw,nh),acc,None,228)
            self.txt(font,self.fit(font,line,nw-32),UI_FG,(nx+nw/2,ny+(17 if secondary else nh/2)),"center")
            if secondary:
                self.txt(self.f_xs,self.fit(self.f_xs,secondary,nw-32),UI_MUTED,(nx+nw/2,ny+39),"center")

    def screen_header(self, section, hint=""):
        self.txt(self.f_m, "PAC-RITMO", UI_FG, (48,28))
        self.txt(self.f_mono, "/ " + section, UI_ACC, (48+self.tw(self.f_m,"PAC-RITMO")+14,32))
        if hint: self.txt(self.f_mono, hint, UI_MUTED, (self.DW-48,33), "topright")

    def draw_intro(self):
        self.ui_hits=[]
        self.screen_header("inicio", "RITMO / IA ADAPTATIVA")
        x,y,w,h=48,86,self.DW*.43,self.DH-150
        self.panel((x,y,w,h),UI_ACC,None,240)
        self.txt(self.f_mono,"01  /  TU MÚSICA, TUS REGLAS",UI_ACC,(x+28,y+28))
        self.txt(self.f_xl,"PAC-RITMO",UI_FG,(x+28,y+58))
        self.txt(self.f_s,"Tú cazas. Ellos huyen.",UI_MUTED,(x+30,y+124))
        for i,(key,label,action) in enumerate((("S","Biblioteca musical","library"),("P","Mis playlists","playlists"),("ENTER","Tutorial","tutorial"),("V","Ajustes de audio","settings"))):
            r=(x+28,y+175+i*67,w-56,51); self.btn(r,key,label,UI_ACC,i==0); self.ui_hits.append((self.R(r),action))
        self.txt(self.f_mono_s,"ESC  salir     F11  pantalla completa",UI_MUTED,(x+28,y+h-30))
        rx=x+w+48; rw=self.DW-rx-48
        self.txt(self.f_mono,"// EXPERIENCIA MUSICAL",UI_ACC,(rx,100))
        self.txt(self.f_l,"El ritmo transforma",UI_FG,(rx,128))
        self.txt(self.f_s,"Siete mundos. Una IA que aprende de ti.",UI_MUTED,(rx,171))
        # Las formas del menú siguen animadas; la información no compite con ellas.
        self.panel((rx,self.DH-156,rw,90),UI_ACC,None,235)
        self.txt(self.f_mono,"BIBLIOTECA",UI_ACC,(rx+20,self.DH-137))
        self.txt(self.f_m,f"{len(self.lib['mi_musica'])} canciones   /   {len(self.playlists)} playlists",UI_FG,(rx+20,self.DH-110))

    def draw_cover(self, item, rect):
        """Portada real recortada al cuadrado; inicial gráfica si no existe imagen."""
        path = item["entry"]["path"]
        r = self.R(rect)
        key = (path, r.width, r.height)
        if key not in self.cover_cache:
            img = None
            cover = item.get("cover")
            if cover:
                try:
                    raw = pygame.image.load(io.BytesIO(cover) if isinstance(cover, bytes) else cover).convert_alpha()
                    scale = max(r.width / raw.get_width(), r.height / raw.get_height())
                    scaled = pygame.transform.smoothscale(raw, (max(r.width, round(raw.get_width()*scale)), max(r.height, round(raw.get_height()*scale))))
                    img = pygame.Surface(r.size, pygame.SRCALPHA)
                    img.blit(scaled, scaled.get_rect(center=img.get_rect().center))
                except (pygame.error, OSError, ValueError):
                    pass
            real = img is not None
            if not real:
                hue = (zlib.crc32(item["artist"].encode("utf-8")) % 360)
                c1, c2 = pygame.Color(0), pygame.Color(0)
                c1.hsva = (hue, 80, 24, 100)
                c2.hsva = (hue, 70, 78, 100)
                img = pygame.Surface(r.size, pygame.SRCALPHA)
                for y in range(r.height):
                    color = tuple(int(c1[i]+(c2[i]-c1[i])*y/max(1,r.height-1)) for i in range(3))
                    pygame.draw.line(img, color, (0,y), (r.width,y))
                cx, cy = r.width//2, r.height//2
                pygame.draw.circle(img, (240,240,255), (cx,cy), max(4,int(r.width*.24)), max(1,int(r.width*.025)))
                letter = item["title"].strip()[:1].upper() or "?"
                font = pygame.font.SysFont("dejavusans,arial", max(10,int(r.width*.28)), bold=True)
                glyph = self.text_font(font,letter).render(letter, True, (245,245,255))
                img.blit(glyph, glyph.get_rect(center=(cx,cy)))
            mask = pygame.Surface(r.size, pygame.SRCALPHA)
            pygame.draw.rect(mask, (255,255,255,255), mask.get_rect(), border_radius=max(3,int(r.width*.065)))
            img.blit(mask,(0,0),special_flags=pygame.BLEND_RGBA_MULT)
            if len(self.cover_cache) >= 192:
                self.cover_cache.clear()
            self.cover_cache[key] = (img, real)
        img, real = self.cover_cache[key]
        self.screen.blit(img, r)
        return real

    def draw_songs(self):
        DW, DH = self.DW, self.DH
        fg, muted, acc = (239,242,252), (145,155,192), (202,64,222)
        gold, orange, dim = (255,213,89), (255,146,70), (47,54,84)
        mono, tiny = self.f_mono, self.f_mono_s
        margin = 48
        gap = 30
        lx, lw = margin, (DW-2*margin-gap)*.505
        rx, rw = lx+lw+gap, DW-margin-(lx+lw+gap)
        top, bottom = 76, DH-88
        self.song_hits = []
        def hit(rect, action):
            self.song_hits.append((self.R(rect), action))
        def translucent(rect, color, border=None, radius=10, width=1):
            r = self.R(rect)
            layer = pygame.Surface(r.size, pygame.SRCALPHA)
            pygame.draw.rect(layer, color, layer.get_rect(), border_radius=self.sx(radius))
            if border:
                pygame.draw.rect(layer,border,layer.get_rect(),max(1,self.sx(width)),border_radius=self.sx(radius))
            self.screen.blit(layer,r)
        def pill(x,y,label,color=muted,active=False,action=None,font=mono):
            w=self.tw(font,label)+18
            translucent((x,y,w,22),(*color,34) if not active else (*color,255),(*color,150),11)
            self.txt(font,label,(15,12,26) if active else color,(x+w/2,y+11),"center")
            if action: hit((x,y,w,22),action)
            return x+w+8
        def musical(it):
            data=self.preview_data.get(it["entry"]["path"],{})
            score=data.get("score")
            if score is not None:
                return ("INTENSA",orange,5 if score>=8.7 else 4) if score>=7 else (("ENERGÍA",gold,3) if score>=4.5 else ("SUAVE",(107,207,239),max(1,round(score/2))))
            level=it["difficulty"]
            return {"FÁCIL":("FÁCIL",(107,207,239),2),"NORMAL":("NORMAL",gold,3),"DIFÍCIL":("DIFÍCIL",orange,4)}.get(level,("SIN ANALIZAR",muted,0))
        def stars(x,y,n,color):
            for j in range(5):
                cx=x+j*15+6
                pts=[(cx+math.cos(-math.pi/2+k*math.pi/5)*(7 if k%2==0 else 3),y+math.sin(-math.pi/2+k*math.pi/5)*(7 if k%2==0 else 3)) for k in range(10)]
                self.dpoly(color if j<n else dim,pts)
        # Reutiliza el escenario 3D animado del menú como fondo, nunca una portada.
        overlay=pygame.Surface((self.W,self.H),pygame.SRCALPHA)
        overlay.fill((0,0,0,105))
        self.screen.blit(overlay,(0,0))
        self.txt(self.f_m,"PAC-RITMO",fg,(lx,28))
        self.txt(mono,"/ biblioteca",acc,(lx+self.tw(self.f_m,"PAC-RITMO")+14,32))
        items=self.items_for_menu()
        self.sel=max(0,min(self.sel,len(items)-1))
        count=f"{len(items)} CANCIONES"
        if self.artist_filter: count=self.fit(mono,self.artist_filter.upper(),rw-125)+"  /  "+count
        self.txt(mono,count,muted,(DW-margin,33),"topright")
        order="ORDEN: "+{"artist":"ARTISTA","title":"A-Z","difficulty":"NIVEL"}[self.order]
        category="CATEGORÍA: "+(self.diff_filter or "TODAS")
        controls=self.tw(mono,order)+self.tw(mono,category)+48
        sw=max(120,lw-controls-12)
        search=(lx,top,sw,36)
        translucent(search,(15,18,35,235),(*(acc if self.searching else (65,77,112)),220),10)
        self.txt(mono,"/",acc if self.searching else muted,(lx+12,top+18),"midleft")
        q=self.query+(" |" if self.searching else "") if self.query or self.searching else "Buscar canción o artista…"
        self.txt(mono,self.fit(mono,q,sw-40),fg if self.query or self.searching else muted,(lx+34,top+18),"midleft")
        hit(search,("search",))
        xx=pill(lx+sw+12,top+7,order,acc,action=("order",))
        pill(xx,top+7,category,acc,action=("filter",))
        # Lista virtual: títulos de grupo y canciones comparten el mismo desplazamiento.
        list_top,list_bottom=top+55,bottom
        visible=list_bottom-list_top
        layout=[]; last=None; pos=0
        totals={}
        def group(it):
            return it["artist"] if self.order=="artist" else ((it["difficulty"] or "SIN NIVEL") if self.order=="difficulty" else "TODAS LAS CANCIONES")
        for it in items: totals[group(it)]=totals.get(group(it),0)+1
        for i,it in enumerate(items):
            g=group(it)
            if g!=last:
                layout.append(("header",pos,30,g)); pos+=30; last=g
            layout.append(("row",pos,64,i)); pos+=64
        self.scroll=max(0,min(self.scroll,max(0,pos-visible)))
        selected=next((r for r in layout if r[0]=="row" and r[3]==self.sel),None)
        if selected:
            sy=selected[1]
            if sy<self.scroll: self.scroll=max(0,sy-30)
            elif sy+64>self.scroll+visible: self.scroll=sy+64-visible
        previous_clip=self.screen.get_clip()
        self.screen.set_clip(self.R((lx,list_top,lw,visible)))
        for typ,y,h,val in layout:
            yy=list_top+y-self.scroll
            if yy+h<list_top or yy>=list_bottom: continue
            if typ=="header":
                self.txt(mono,self.fit(mono,"// "+val.upper(),lw-100),muted,(lx+5,yy+13))
                self.txt(tiny,f"{totals[val]} canc.",(107,119,158),(lx+lw-15,yy+13),"topright")
                self.dline((39,46,71),(lx,yy+28),(lx+lw-6,yy+28))
                if self.order=="artist":
                    r=self.R((lx,yy,lw-8,h)).clip(self.screen.get_clip())
                    if r.height: self.song_hits.append((r,("artist",None if self.artist_filter==val else val)))
                continue
            i=val; it=items[i]; color_label,col,n=musical(it)
            rect=(lx,yy+2,lw-7,56)
            if i==self.sel:
                translucent(rect,(91,24,106,112),(*acc,255),10,2)
                self.drect(acc,(lx+1,yy+9,3,42),radius=2)
            self.draw_cover(it,(lx+11,yy+7,44,44))
            tx=lx+68; tw=lw-68-100
            self.txt(self.f_song,self.fit(self.f_song,(f"[{self.album_queue.index(it['entry']['path'])+1}] " if it["entry"]["path"] in self.album_queue else "")+it["title"],tw),fg,(tx,yy+6))
            sub=it["artist"]+("  ·  "+it["album"] if it["album"] else "")
            self.txt(self.f_s,self.fit(self.f_s,sub,tw),muted,(tx,yy+32))
            stars(lx+lw-92,yy+19,n,col)
            self.txt(tiny,color_label,col,(lx+lw-16,yy+35),"topright")
            r=self.R(rect).clip(self.screen.get_clip())
            if r.height: self.song_hits.append((r,("row",i)))
        self.screen.set_clip(previous_clip)
        if pos>visible:
            track_x=lx+lw-1
            self.drect((38,43,67),(track_x,list_top,2,visible),radius=1)
            thumb=max(20,visible*visible/pos)
            self.drect(acc,(track_x,list_top+(visible-thumb)*self.scroll/max(1,pos-visible),2,thumb),radius=1)
        if not items:
            self.txt(self.f_l,"No hay canciones",fg,(lx+10,list_top+35))
            self.txt(self.f_s,"Añade MP3 con U o cambia los filtros.",muted,(lx+10,list_top+80))
            pill(lx+10,list_top+112,"+ AÑADIR MÚSICA",acc,action=("add",))
        # Panel de detalle, mismo lenguaje visual de la referencia.
        translucent((rx,top,rw,bottom-top),(10,12,26,229),(83,33,99,190),13)
        for px,py,dx,dy in ((rx+6,top+6,1,1),(rx+rw-6,bottom-6,-1,-1)):
            self.dline(acc,(px,py),(px+15*dx,py),2); self.dline(acc,(px,py),(px,py+15*dy),2)
        x=rx+19; w=rw-38
        self.txt(mono,"// detalle",acc,(x+4,top+12))
        if self.audio.preview: self.txt(tiny,"♪ PREESCUCHA",muted,(x+w,top+14),"topright")
        if items:
            it=items[self.sel]; path=it["entry"]["path"]
            data=self.preview_data.get(path,{})
            label,col,n=musical(it)
            art=min(w*.40,(bottom-top)*.34,210)
            ay=top+46
            translucent((x-5,ay-5,art+10,art+10),(*acc,70),None,20)
            real=self.draw_cover(it,(x,ay,art,art))
            tx=x+art+20; tw=x+w-tx
            title_lines=self.wrap(self.f_l,it["title"],tw)[:2]
            ty=ay-3
            for line in title_lines:
                self.txt(self.f_l,self.fit(self.f_l,line,tw),fg,(tx,ty)); ty+=34
            self.txt(self.f_song,self.fit(self.f_song,it["artist"],tw),acc,(tx,ty+3)); ty+=30
            album=it["album"] or "Álbum desconocido"
            if it.get("year"): album+="  ·  "+it["year"]
            for line in self.wrap(self.f_s,album,tw)[:2]:
                self.txt(self.f_s,self.fit(self.f_s,line,tw),muted,(tx,ty+2)); ty+=20
            if it.get("genre"):
                pill(tx,ty+8,self.fit(mono,it["genre"].upper(),tw-18),muted)
                ty+=34
            if data.get("key") and ty<ay+art-55:
                self.txt(tiny,self.fit(tiny,f"TONALIDAD EST. · {data['key']}",tw),muted,(tx,ty+5)); ty+=20
            if data.get("complexity") is not None and ty<ay+art-35:
                self.txt(tiny,self.fit(tiny,f"COMPLEJIDAD {data['complexity']:.1f}/10 · RETO {data['difficulty_est']:.1f}/10",tw),muted,(tx,ty+5)); ty+=20
            if data.get("tempo_range") and ty<ay+art-20:
                lo,hi=data["tempo_range"]
                label_tempo=f"TEMPO {lo:.0f}–{hi:.0f} BPM" if hi-lo>=5 else f"TEMPO {data['bpm']:.0f} BPM"
                self.txt(tiny,self.fit(tiny,label_tempo,tw),muted,(tx,ty+5)); ty+=20
            if not real and ty<ay+art-20:
                self.txt(tiny,"SIN PORTADA ORIGINAL",muted,(tx,ty+9))
            yy=ay+art+22
            px=pill(x,yy,label,col,active=True)
            bpm=data.get("bpm") or it.get("bpm")
            px=pill(px,yy,f"{round(bpm)} BPM" if bpm else "— BPM")
            px=pill(px,yy,mmss(data.get("duration") or it["duration"]) if data.get("duration") or it["duration"] is not None else "—:—")
            if "surges" in data:
                lab=f'{data["surges"]} partes muy movidas'
                if px+self.tw(mono,lab)+18<=x+w: pill(px,yy,lab)
            yy+=36
            score=data.get("score")
            self.txt(mono,"INTENSIDAD MUSICAL · EST.",muted,(x,yy))
            self.txt(self.f_m,f"{score:.1f}/10" if score is not None else "—/10",col,(x+w,yy-3),"topright")
            bar_y=yy+24; seg=(w-9*3)/10
            for i in range(10):
                k=i/9; shade_=tuple(round(a+(b-a)*k) for a,b in zip((101,204,251),(255,187,76)))
                self.drect(shade_ if score is not None and i<round(score) else dim,(x+i*(seg+3),bar_y,seg,9),radius=3)
            stars(x,bar_y+28,n,col)
            mode=it["difficulty"] or "POR ELEGIR"
            self.txt(tiny,"MODO: "+mode,muted,(x+w,bar_y+22),"topright")
            gy=bar_y+44; gh=max(28,min(94,bottom-gy-108))
            translucent((x,gy,w,gh),(16,20,40,245),None,8)
            curve=data.get("curve",[])
            if len(curve)>1:
                pts=[(x+i*w/(len(curve)-1),gy+gh-3-min(1,max(0,v))*(gh-10)) for i,v in enumerate(curve)]
                self.dpoly((74,60,28),[(x,gy+gh-2)]+pts+[(x+w,gy+gh-2)])
                pygame.draw.lines(self.screen,gold,False,[(self.sx(a),self.sx(b)) for a,b in pts],max(1,self.sx(2)))
            else:
                if path in self.preview_errors:
                    status="Error de análisis · F5 reintentar"
                    self.txt(tiny,self.fit(tiny,self.preview_errors[path],w-16),(255,160,130),(x+w/2,gy+gh-9),"midbottom")
                elif self.preview_path==path and self.preview_job:
                    status=f"Analizando audio… {self.preview_job.progress:.0%}"
                else: status="Análisis pendiente…"
                self.txt(self.f_s,status,muted,(x+w/2,gy+gh/2),"center")
            self.txt(tiny,"ENERGÍA DE LA CANCIÓN",muted,(x+7,gy+7))
            by=bottom-36
            self.txt(tiny,f"RÉCORD: {it['entry'].get('best',0):,}",muted,(x,gy+gh+9))
            skin="K  SKIN: "+(it["entry"].get("skin") or "AUTO").upper()
            pill(x,by,self.fit(mono,skin,w*.42),acc,action=("skin",))
            play="ENTER  JUGAR"
            pill(x+w-self.tw(mono,play)-18,by,play,acc,action=("play",))
            pill(x,by-30,self.fit(mono,"Q  + "+self.playlists[self.pl_index]["name"].upper(),w-26),muted,action=("mark",))
        else:
            self.txt(self.f_m,"Selecciona una canción",muted,(rx+rw/2,(top+bottom)/2),"center")
        # Barra de atajos en el borde inferior, cada etiqueta clicable cuando procede.
        keys=[("↑↓","elegir",None),("/","buscar",("search",)),("TAB","orden",("order",)),("F","filtro",("filter",)),("U","añadir",("add",)),("P","playlists",("album",)),("Q","guardar",("mark",)),("SUPR","quitar",("remove",)),("ESC","atrás",("back",))]
        xx=lx; fy=DH-59
        spacing=max(1,min(9,(DW-2*margin-sum(self.tw(mono,k)+14+self.tw(mono,d)+9 for k,d,_ in keys))/len(keys)))
        for key,desc,action in keys:
            kw=self.tw(mono,key)+14; full=kw+self.tw(mono,desc)+9
            translucent((xx,fy,kw,22),(22,18,38,230),(*acc,190),7)
            self.txt(mono,key,acc,(xx+kw/2,fy+11),"center")
            self.txt(mono,desc,muted,(xx+kw+5,fy+11),"midleft")
            if action: hit((xx,fy,full,22),action)
            xx+=full+spacing
        if self.msg[1]>0:
            self.txt(tiny,self.fit(tiny,self.msg[0],DW-2*margin),(255,205,130),(lx,DH-28))

    def song_action(self, action):
        kind = action[0]
        if kind == "artist":
            self.artist_filter=action[1]; self.reset_selection()
        elif kind == "row":
            self.sel=action[1]
        elif kind == "filter":
            filters=(None,)+DIFFICULTIES
            self.diff_filter=filters[(filters.index(self.diff_filter)+1)%len(filters)]; self.reset_selection()
        elif kind == "order":
            orders=("artist","title","difficulty")
            self.order=orders[(orders.index(self.order)+1)%3]; self.reset_selection()
        elif kind == "search":
            self.artist_filter = self.diff_filter = None
            self.reset_selection()
            self.searching=True
            pygame.key.start_text_input()
        elif kind == "add":
            self.end_search(); self.br_open()
        elif kind == "play":
            self.end_search(); self.open_item()
        elif kind == "album":
            self.goto_playlists()
        elif kind == "mark": self.mark_album_track()
        elif kind == "remove":
            items=self.items_for_menu()
            if items:
                e=items[min(self.sel,len(items)-1)]["entry"]
                for playlist in self.playlists:
                    if e["path"] in playlist["paths"]: playlist["paths"].remove(e["path"])
                self.persist_playlists()
                remove_song(self.lib,e); self.reset_selection()
        elif kind == "back":
            self.end_search(); self.enter_attract("intro")
        elif kind == "skin":
            items=self.items_for_menu()
            if items:
                e=items[min(self.sel,len(items)-1)]["entry"]
                old=e.get("skin", "")
                e["skin"]=SKINS[(SKINS.index(old)+1)%len(SKINS)] if old in SKINS else ""
                save_lib(self.lib)

    def end_search(self):
        self.searching=False
        pygame.key.stop_text_input()

    def draw_browser(self):
        self.screen_header("explorador", "IMPORTAR MP3")
        acc = UI_ACC
        DW, DH = self.DW, self.DH
        w, h = 860, DH - 144
        x0 = (DW - w) / 2
        self.panel((x0, 76, w, h), acc, "// archivos", 245)
        self.txt(self.f_s, self.fit(self.f_s, self.br_path or "Unidades", w - 60), (170, 180, 220), (x0 + 24, 111))
        vis = int((h - 150) // 34)
        sel = self.br_sel
        self.br_scroll = sel if sel < self.br_scroll else (sel - vis + 1 if sel >= self.br_scroll + vis else self.br_scroll)
        for r, (name, isdir) in enumerate(self.br_items[self.br_scroll:self.br_scroll + vis]):
            i = self.br_scroll + r
            y = 145 + r * 34
            if i == sel:
                self.card((x0 + 16, y - 2, w - 32, 32), acc, True)
            col = (255, 215, 120) if isdir else (255, 255, 255)
            self.txt(self.f_m, ("[ ] " if isdir else "♪ ") + self.fit(self.f_m, name, w - 100), col, (x0 + 30, y + 14), "midleft")
        self.txt(self.f_xs, "ENTER abrir / añadir    ← subir carpeta    A añadir todas las de la carpeta    ESC cerrar", (130, 140, 190), (x0 + 24, 76 + h - 52))
        txt, lt = self.msg
        if lt > 0:
            self.txt(self.f_s, self.fit(self.f_s, txt, w - 48), (255, 200, 120), (x0 + 24, 76 + h - 30))

    def draw_analyzing(self):
        self.screen_header("análisis", "PROCESANDO AUDIO")
        acc = UI_ACC
        cx = self.DW / 2
        self.panel((cx - 330, 250, 660, 200), acc, None, 220)
        self.txt(self.f_l, "PREPARANDO PLAYLIST" if self.album_job else "ANALIZANDO EL RITMO", (255, 255, 255), (cx, 276), "midtop")
        self.txt(self.f_s, self.fit(self.f_s, self.metadata.get(self.pick[1]["path"], {}).get("title", title_of(self.pick[1]["path"])), 600), (170, 180, 220), (cx, 322), "midtop")
        p = self.album_job.progress if self.album_job else self.job.progress if self.job else 0
        self.drect((50, 52, 80), (cx - 280, 370, 560, 12), 0, 6)
        self.drect(acc, (cx - 280, 370, 560 * p, 12), 0, 6)
        self.txt(self.f_xs, f"{int(p * 100)}%   ·   tempo variable · Mel · armonía · estructura", (130, 140, 190), (cx, 396), "midtop")

    def draw_difficulty(self):
        """Mismo lenguaje visual que la biblioteca: ficha + tarjetas con espacio propio."""
        self.ui_hits = []
        self.screen_header("dificultad", "PREPARA TU PARTIDA")
        song, dw, dh = self.cur_song, self.DW, self.DH
        left, top, gap, margin = 48., 82., 30., 48.
        lw = (dw - 2*margin - gap)*.40
        rx, rw = left+lw+gap, dw-margin-(left+lw+gap)
        bottom = dh-92
        h = bottom-top
        self.panel((left,top,lw,h),UI_ACC,None,235)
        self.panel((rx,top,rw,h),UI_ACC,None,235)
        x, y = left+24, top+24
        inner = lw-48
        meta = self.metadata.get(song.path,{})
        is_playlist = bool(self.album)
        self.txt(self.f_mono,"// TU SESIÓN",UI_ACC,(x,y))
        art = min(112., inner*.28)
        ay = y+32
        cover_item = dict(meta,entry={"path":song.path})
        cover_item.setdefault("artist", "Artista desconocido")
        cover_item.setdefault("title", song.title)
        self.draw_cover(cover_item,(x,ay,art,art))
        tx, tw = x+art+18, inner-art-18
        label = self.album["title"] if is_playlist else song.title
        lines = self.wrap(self.f_m,label,tw)[:2] or [""]
        for j,line in enumerate(lines):
            self.txt(self.f_m,self.fit(self.f_m,line,tw),UI_FG,(tx,ay+6+j*23))
        subtitle = f"{len(self.album['songs'])} canciones" if is_playlist else meta.get("artist", "Artista desconocido")
        self.txt(self.f_s,self.fit(self.f_s,subtitle,tw),UI_MUTED,(tx,ay+59))
        duration = self.album["duration"] if is_playlist else song.duration
        self.txt(self.f_mono_s,self.fit(self.f_mono_s,f"{song.bpm:.0f} BPM  ·  {mmss(duration)}",tw),UI_ACC,(tx,ay+85))
        yy = ay+art+24
        self.dline((54,46,76),(x,yy),(x+inner,yy))
        self.txt(self.f_mono,"PERFIL MUSICAL" + (" · PRIMERA PISTA" if is_playlist else ""),UI_ACC,(x,yy+18))
        gy, gh = yy+46, 105
        dur = max(.001,song.duration)
        self.drect((18,20,38),(x,gy,inner,gh),radius=8)
        for a,b in song.surges:
            self.drect((85,32,50),(x+inner*max(0.,a/dur),gy,max(1.,inner*(min(dur,b)-max(0.,a))/dur),gh))
        if len(song.curve)>1:
            pts=[(x+inner*i/(len(song.curve)-1),gy+gh-5-(gh-12)*max(0.,min(1.,v))) for i,v in enumerate(song.curve)]
            self.dpoly((66,43,84),[(x,gy+gh-2)]+pts+[(x+inner,gy+gh-2)])
            for a,b in zip(pts,pts[1:]): self.dline(UI_ACC,a,b,2)
        for t in song.drops:
            xx=x+inner*max(0.,min(1.,t/dur)); self.dline((255,130,120),(xx,gy+3),(xx,gy+gh-3))
        self.txt(self.f_mono_s,f"{len(song.sections)} SECCIONES   ·   {len(song.drops)} DROPS",UI_MUTED,(x,gy+gh+12))
        fy=gy+gh+50
        self.txt(self.f_mono,"REGLAS DE VELOCIDAD",UI_ACC,(x,fy))
        text="El mapa y los fondos siguen la música. Los personajes se mueven a la velocidad del modo elegido."
        for j,line in enumerate(self.wrap(self.f_s,text,inner)[:4]):
            self.txt(self.f_s,line,UI_FG,(x,fy+25+j*22))
        self.txt(self.f_mono_s,"CROSSFADE 1.5 S" if is_playlist else "ANÁLISIS MUSICAL ACTIVO",UI_MUTED,(x,bottom-28))
        # Tres filas, no columnas comprimidas. Acento violeta uniforme y un color por modo.
        xx=rx+24; ww=rw-48
        self.txt(self.f_mono,"// ELIGE TU DESAFÍO",UI_ACC,(xx,top+22))
        self.txt(self.f_l,"Dificultad",UI_FG,(xx,top+42))
        first=top+94; footer=bottom-76; spacing=14.
        ch=(footer-first-2*spacing)/3
        notes=("Ritmo cómodo · IA más tolerante", "Ritmo ágil · IA con estrategias", "Ritmo muy rápido · IA adaptativa")
        rates=("3.8 pasos/s", "5.4 pasos/s", "6.8–8.6 pasos/s")
        for i,d in enumerate(DIFFS):
            cy=first+i*(ch+spacing); selected=i==self.sel_diff
            r=(xx,cy,ww,ch)
            self.card(r,UI_ACC,selected)
            col=d["color"]
            self.drect(col,(xx+12,cy+13,4,ch-26),radius=2)
            self.txt(self.f_mono,f"0{i+1}",col,(xx+28,cy+15))
            self.txt(self.f_m,d["name"],UI_FG,(xx+65,cy+9))
            self.txt(self.f_s,self.fit(self.f_s,notes[i],ww*.63-70),UI_MUTED,(xx+28,cy+39))
            self.txt(self.f_mono_s,f"{d['ghosts']} FANTASMAS   ·   x{d['mult']:g} PUNTOS",col,(xx+28,cy+ch-22))
            meter_w=min(145.,ww*.25); mx=xx+ww-25-meter_w
            self.txt(self.f_mono_s,"VELOCIDAD",UI_MUTED,(mx,cy+13))
            self.hud_meter(mx,cy+32,meter_w,(.44,.63,1.)[i],col,5)
            self.txt(self.f_mono_s,rates[i],UI_FG,(mx,cy+46))
            if selected: self.txt(self.f_mono_s,"SELECCIONADO",UI_ACC,(xx+ww-25,cy+ch-19),"topright")
            self.ui_hits.append((self.R(r),("difficulty",i)))
        r=(xx,bottom-58,ww,42)
        self.btn(r,"ENTER","Comenzar partida",UI_ACC,True)
        self.ui_hits.append((self.R(r),"start_difficulty"))
        back=(left,dh-70,165,40)
        self.btn(back,"ESC","Volver",UI_ACC,False)
        self.ui_hits.append((self.R(back),"back_difficulty"))
        self.txt(self.f_mono_s,"↑ ↓  /  ← →  ELEGIR   ·   ENTER CONFIRMAR   ·   CLIC SELECCIONAR",UI_MUTED,(dw-margin,dh-55),"topright")

    def draw_results(self):
        self.screen_header("resultados", "PARTIDA TERMINADA")
        f = self.final
        acc = UI_ACC
        DW, DH = self.DW, self.DH
        w = 780
        x0 = (DW - w) / 2
        self.panel((x0, 76, w, DH - 126), acc, None, 238)
        self.txt(self.f_xs, "PLAYLIST TERMINADA" if f.get("album") else "C A N C I Ó N   T E R M I N A D A", acc, (DW / 2, 91), "midtop")
        self.txt(self.f_m, self.fit(self.f_m, f["title"], w - 80), (255, 255, 255), (DW / 2, 113), "midtop")
        self.txt(self.f_t, f["grade"], GRADE_COL[f["grade"]], (DW / 2 - 200, 126), "midtop")
        self.txt(self.f_xs, "PUNTUACIÓN", (130, 140, 190), (DW / 2 + 10, 150))
        self.txt(self.f_xl, f"{f['score']:,}", (255, 255, 255), (DW / 2 + 10, 168))
        self.txt(self.f_s, f"{f['diff']}" + ("   ¡NUEVO RÉCORD!" if f["new"] else ""), (255, 215, 80) if f["new"] else (170, 180, 220), (DW / 2 + 10, 226))
        rows = [("Fantasmas atrapados", f["caught"]), ("Combo máximo", f"x{f['maxcombo']}"), ("Puntos comidos", f["dots"]),
                ("Rondas completas", f["rounds"]), ("Mapas nuevos que armó la IA", f["maps"]),
                ("Cambios 2D ↔ 3D", f["shapes"]), ("Último estilo de mapa", f["style"]), ("Última familia de fantasmas", f["family"]),
                ("Ítems recogidos", f["items"]), ("Nivel que aprendió la IA de ti", f"{f['skill']}%  ·  fantasmas {f['adj']:+d}% veloc.")]
        for i, (k, v) in enumerate(rows):
            y = 282 + (i%5)*52; xx=x0+42+(i//5)*350
            self.txt(self.f_xs, self.fit(self.f_xs,k,325), UI_MUTED, (xx,y))
            self.txt(self.f_m, self.fit(self.f_m,str(v),325), UI_FG, (xx,y+18))
        self.btn((x0 + 50, DH - 130, w - 100, 46), "ENTER", "Elegir otra canción", acc, True)

    def draw_countdown(self):
        n = int(self.cd_t) + 1
        label = "¡YA!" if n <= 0 else str(min(n, 3))
        img = pygame.transform.rotozoom(self.f_t.render(label, True, (255, 255, 255)), 0, 1.6 * (1 + 0.35 * (self.cd_t % 1.0)))
        cx,cy = self.RCX*self.W/self.RW, self.RCY*self.H/self.RH
        self.screen.blit(img, img.get_rect(center=(round(cx),round(cy))))
        self.txt(self.f_mono, "// PREPÁRATE · la música empieza ya", UI_MUTED, (cx/self.K,cy/self.K+110), "midtop")

    def draw_pause(self):
        ov=pygame.Surface((self.W,self.H),pygame.SRCALPHA)
        ov.fill((4,5,14,150))
        self.screen.blit(ov,(0,0))
        w,h=560,284
        x,y=(self.DW-w)/2,(self.DH-h)/2
        self.panel((x,y,w,h),UI_ACC,None,246)
        self.txt(self.f_mono,"PAC-RITMO  /  EN PAUSA",UI_ACC,(x+24,y+18))
        self.txt(self.f_xl,"Pausa",UI_FG,(x+24,y+42))
        self.txt(self.f_xs,"La partida está suspendida.",UI_MUTED,(x+26,y+99))
        self.btn((x+24,y+130,234,43),"ESC","Continuar",UI_ACC)
        self.btn((x+24,y+183,234,43),"Q","Abandonar",UI_ACC,False)
        self.dline((50,42,72),(x+280,y+49),(x+280,y+227))
        rx=x+302
        self.txt(self.f_mono,"// EN REPRODUCCIÓN",UI_ACC,(rx,y+53))
        self.txt(self.f_m,self.fit(self.f_m,self.song.title,w-326),UI_FG,(rx,y+74))
        context=self.album["title"] if self.album else self.metadata.get(self.song.path,{}).get("artist","")
        if context: self.txt(self.f_xs,self.fit(self.f_xs,context,w-326),UI_MUTED,(rx,y+99))
        self.txt(self.f_mono_s,"SINCRONÍA AUDIO / IMAGEN",UI_MUTED,(rx,y+129))
        self.txt(self.f_m,f"{self.latency*1000:+.0f} ms",UI_FG,(rx,y+150))
        self.txt(self.f_mono_s,"[,]  RESTAR   [.]  SUMAR",UI_MUTED,(rx,y+179))
        self.txt(self.f_xs,"Música: "+("NO" if self.audio.muted else "SÍ"),UI_MUTED,(rx,y+209))
        self.txt(self.f_xs,"Suave: "+("SÍ" if self.soft else "NO"),UI_MUTED,(x+w-24,y+209),"topright")
        self.dline((48,43,70),(x+24,y+242),(x+w-24,y+242))
        self.txt(self.f_mono_s,"V  volumen     F11  pantalla completa     F2  música     F4  efectos suaves",UI_MUTED,(x+w/2,y+257),"midtop")

    def darkness_amount(self):
        if self.state not in ("play", "pause") or self.cfg["name"] not in ("NORMAL", "DIFÍCIL"):
            return 0.0
        t = self.song_time
        if not self.dark_start <= t < self.dark_until:
            return 0.0
        p = min(1.0, (t-self.dark_start)/1.5, (self.dark_until-t)/1.5)
        return p*p*(3-2*p)

    def apply_darkness(self, out, ox, oy):
        progress = self.darkness_amount()
        if progress <= 0: return
        hard = self.cfg["name"] == "DIFÍCIL"
        ambient = 0.10
        if self.soft: ambient = max(ambient, 0.48)
        ambient = 1.0-(1.0-ambient)*progress
        w,h=max(1,self.RW//5),max(1,self.RH//5)
        x,y=np.ogrid[:w,:h]
        px,py=(self.player_pt[0]+ox)*w/self.RW,(self.player_pt[1]+oy)*h/self.RH
        p0=self.place(self.player.vx,self.player.vy)[0]
        p1=self.place(self.player.vx+self.player.dir[0]*0.4,self.player.vy+self.player.dir[1]*0.4)[0]
        dx,dy=(p1[0]-p0[0])*w/self.RW,(p1[1]-p0[1])*h/self.RH
        norm=max(0.001,math.hypot(dx,dy)); dx,dy=dx/norm,dy/norm
        radius=h*(0.13 if hard else 0.19)*(1.4-0.4*progress)
        dist=((x-px)**2+(y-py)**2)**0.5
        halo=np.clip(1-dist/max(1,radius),0,1)**0.65
        forward=(x-px)*dx+(y-py)*dy
        side=np.abs((x-px)*dy-(y-py)*dx)
        cone=np.clip(1-side/(3+np.maximum(0,forward)*0.58),0,1)*np.clip(1-forward/(radius*2.4),0,1)*(forward>=0)
        light=np.maximum(halo,cone*0.88)
        values=np.uint8(np.clip((ambient+(1-ambient)*light)*255,0,255))
        mask=pygame.surfarray.make_surface(np.repeat(values[:,:,None],3,axis=2))
        out.blit(pygame.transform.smoothscale(mask,(self.RW,self.RH)),(0,0),special_flags=pygame.BLEND_RGB_MULT)
        # Marcador visible de dirección incluso en las transiciones 3D.
        cx,cy=int(self.player_pt[0]+ox),int(self.player_pt[1]+oy)
        d=max(7,int(14*self.rK))
        pygame.draw.circle(out,(255,237,152),(cx,cy),d,1)
        pygame.draw.line(out,(255,237,152),(cx,cy),(int(cx+dx*d*1.6),int(cy+dy*d*1.6)),max(1,self.w1))

    def draw(self):
        sc = self.scene
        sc.fill((0, 0, 0))
        self.draw_world(sc)
        self.trail.fill((186, 186, 186), special_flags=pygame.BLEND_RGB_MULT)      # estela que se desvanece
        self.draw_items(self.trail)
        for g in self.ghosts:
            self.draw_entity(self.trail, g)
        if self.state in PLAYING:
            self.draw_entity(self.trail, self.player, pac=True)
        sc.blit(self.trail, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        pygame.transform.smoothscale(sc, self.glow_small.get_size(), self.glow_small)
        pygame.transform.smoothscale(self.glow_small, (self.RW, self.RH), self.glow)
        ox = oy = 0
        if self.shake > 0.5:
            ox, oy = int(random.uniform(-1, 1) * self.shake * self.rK), int(random.uniform(-1, 1) * self.shake * self.rK)
        direct = (self.RW == self.W and self.RH == self.H)
        out = self.screen if direct else self.canvas
        out.blit(self.render_bg(), (0, 0))                                  # 1) fondo animado
        if self.state == "tutorial": self.draw_multiply(out, sc)   # fondo único en partida
        if self.opacity > 0.05:                                             # tablero más o menos opaco
            self.backing.set_alpha(max(75 if self.state in PLAYING and self.biome != "neón" else 0,int(self.opacity * 205)))
            out.blit(self.backing, (ox, oy))
        out.blit(sc, (ox, oy), special_flags=pygame.BLEND_RGB_ADD)          # 3) la partida
        out.blit(self.glow, (ox, oy), special_flags=pygame.BLEND_RGB_ADD)
        if self.fx_mode == "eco" and self.mult_amt > 0.01 and self.quality >= 1:
            self.fb = pygame.transform.smoothscale(out, (self.RW2, self.RH2))   # realimentación del eco
        if self.state in PLAYING and self.biome == "neón": self.post_fx(out)  # los mundos cinematográficos no se deforman con efectos de pantalla
        if self.darkness_amount() > 0:
            self.apply_darkness(out, ox, oy)
        if not direct:
            (pygame.transform.smoothscale if self.quality >= 1 else pygame.transform.scale)(out, (self.W, self.H), self.screen)
        st = self.state
        if st in PLAYING:
            self.draw_hud()
        {"intro": self.draw_intro, "songs": self.draw_songs, "browser": self.draw_browser, "analyzing": self.draw_analyzing,
         "difficulty": self.draw_difficulty, "results": self.draw_results, "countdown": self.draw_countdown,
         "pause": self.draw_pause, "playlists": self.draw_playlists, "settings": self.draw_settings}.get(st, lambda: None)()

    def open_settings(self,origin):
        self.settings_return=origin; self.setting_sel=0; self.state="settings"; self.ui_hits=[]
        if origin!="pause": self.audio.play_music("menu"); self.preview_audio_path=None

    def adjust_volume(self,i,delta=None,value=None):
        attr=("music_volume","effects_volume")[i]
        v=max(0.,min(1.,value if value is not None else getattr(self.audio,attr)+delta))
        setattr(self.audio,attr,v); self.lib[attr]=v; save_lib(self.lib)
        if i==1: self.audio.sfx("select")

    def draw_settings(self):
        self.ui_hits=[]; self.screen_header("ajustes", "AUDIO")
        x=(self.DW-740)/2; y=108; w=740
        self.panel((x,y,w,470),UI_ACC,None,248)
        self.txt(self.f_l,"Ajustes de audio",UI_FG,(x+34,y+30))
        self.txt(self.f_s,"Control independiente de música y efectos.",UI_MUTED,(x+34,y+78))
        for i,(label,value) in enumerate((("Música",self.audio.music_volume),("Efectos",self.audio.effects_volume))):
            yy=y+130+i*115; color=UI_ACC if i==self.setting_sel else UI_MUTED
            self.txt(self.f_m,label,color,(x+36,yy)); self.txt(self.f_m,f"{round(value*100)}%",UI_FG,(x+w-36,yy),"topright")
            r=(x+38,yy+44,w-76,16); self.drect((43,44,65),r,radius=8)
            if value>0:self.drect(UI_ACC,(r[0],r[1],r[2]*value,r[3]),radius=8)
            self.dcirc(UI_FG,(r[0]+r[2]*value,r[1]+8),8)
            self.ui_hits.append((self.R((r[0],r[1]-12,r[2],40)),("volume",i,r)))
        r=(x+36,y+390,w-72,48); self.btn(r,"ESC","Volver",UI_ACC,False); self.ui_hits.append((self.R(r),"return_settings"))
        self.txt(self.f_mono,"↑↓  elegir   ·   ←→  ajustar   ·   clic en barra",UI_MUTED,(self.DW/2,y+453),"midtop")

    def playlist_key(self,key):
        if self.pl_edit=='delete':
            if key==pygame.K_RETURN:
                del self.playlists[self.pl_index]
                if not self.playlists:self.playlists.append(dict(name="Mi playlist",paths=[]))
                self.activate_playlist(min(self.pl_index,len(self.playlists)-1)); self.pl_edit=None
            elif key==pygame.K_ESCAPE:self.pl_edit=None
            return
        if self.pl_edit:
            if key==pygame.K_ESCAPE: self.pl_edit=None; pygame.key.stop_text_input()
            elif key==pygame.K_BACKSPACE: self.pl_text=self.pl_text[:-1]
            elif key==pygame.K_RETURN:
                name=self.pl_text.strip()
                if name and not any(p['name'].casefold()==name.casefold() for i,p in enumerate(self.playlists) if self.pl_edit=='new' or i!=self.pl_index):
                    if self.pl_edit=='new': self.playlists.append(dict(name=name,paths=[])); self.activate_playlist(len(self.playlists)-1)
                    else: self.playlists[self.pl_index]['name']=name; self.persist_playlists()
                    self.pl_edit=None; pygame.key.stop_text_input()
                else: self.msg=("Escribe un nombre distinto y no vacío.",3.)
            return
        entries=self.playlist_entries()
        if key==pygame.K_ESCAPE: self.goto_songs()
        elif key==pygame.K_n or key==pygame.K_r:
            self.pl_edit='new' if key==pygame.K_n else 'rename'; self.pl_text='' if self.pl_edit=='new' else self.playlists[self.pl_index]['name']; pygame.key.start_text_input()
        elif key==pygame.K_TAB: self.pl_focus=1-self.pl_focus
        elif key in (pygame.K_UP,pygame.K_DOWN):
            d=1 if key==pygame.K_DOWN else -1
            if self.pl_focus==0: self.activate_playlist((self.pl_index+d)%len(self.playlists))
            elif entries: self.pl_track=(self.pl_track+d)%len(entries)
        elif key in (pygame.K_LEFT,pygame.K_RIGHT):
            self.pl_focus=0 if key==pygame.K_LEFT else 1
        elif key==pygame.K_RETURN: self.open_album()
        elif key==pygame.K_b: self.goto_songs()
        elif key==pygame.K_DELETE and self.pl_focus==0: self.pl_edit="delete"
        elif key==pygame.K_DELETE and self.pl_focus==1 and entries:
            self.album_queue.remove(entries[min(self.pl_track,len(entries)-1)]['path']); self.pl_track=max(0,min(self.pl_track,len(entries)-2)); self.persist_playlists()
        elif key in (pygame.K_PAGEUP,pygame.K_PAGEDOWN) and entries and self.pl_focus==1:
            i=self.album_queue.index(entries[self.pl_track]['path']); j=i+(-1 if key==pygame.K_PAGEUP else 1)
            if 0<=j<len(self.album_queue): self.album_queue[i],self.album_queue[j]=self.album_queue[j],self.album_queue[i]; self.pl_track=max(0,min(len(entries)-1,self.pl_track+(j-i))); self.persist_playlists()

    def draw_playlists(self):
        self.ui_hits=[]; self.screen_header("playlists", "SESIONES CONTINUAS / CROSSFADE 1.5 S")
        dw,dh=self.DW,self.DH; x=48; y=82; lw=dw*.27; rx=x+lw+24; rw=dw-rx-48; bottom=dh-88
        self.panel((x,y,lw,bottom-y),UI_ACC,None,245); self.panel((rx,y,rw,bottom-y),UI_ACC,None,245)
        self.txt(self.f_m,"Mis playlists",UI_FG,(x+20,y+18))
        self.txt(self.f_mono_s,"TAB / CAMBIAR PANEL",UI_MUTED,(x+20,y+51))
        r=(x+20,y+78,lw-40,42); self.btn(r,"N","Nueva playlist",UI_ACC); self.ui_hits.append((self.R(r),"new_playlist"))
        visible=max(1,int((bottom-y-205)/48)); start=max(0,self.pl_index-visible+1)
        for i in range(start,min(len(self.playlists),start+visible)):
            yy=y+138+(i-start)*48; r=(x+16,yy,lw-32,42)
            if i==self.pl_index:self.drect((63,29,81),r,radius=8)
            self.txt(self.f_s,self.fit(self.f_s,self.playlists[i]['name'],lw-86),UI_FG,(x+27,yy+10))
            self.txt(self.f_xs,str(len(self.playlists[i]['paths'])),UI_MUTED,(x+lw-27,yy+12),"topright")
            self.ui_hits.append((self.R(r),("playlist",i)))
        r=(x+20,bottom-54,lw-40,36); self.btn(r,"R","Renombrar",UI_ACC,False); self.ui_hits.append((self.R(r),"rename_playlist"))
        entries=self.playlist_entries(); self.pl_track=max(0,min(self.pl_track,len(entries)-1)); title=self.playlists[self.pl_index]['name']
        self.txt(self.f_l,self.fit(self.f_l,title,rw-44),UI_FG,(rx+24,y+20))
        self.txt(self.f_s,f"{len(entries)} canciones  ·  reproducción continua",UI_MUTED,(rx+25,y+60))
        self.dline((48,43,70),(rx+24,y+95),(rx+rw-24,y+95))
        visible=max(1,int((bottom-y-182)/54)); start=max(0,self.pl_track-visible+1)
        for i in range(start,min(len(entries),start+visible)):
            entry=entries[i]; meta=self.metadata.get(entry['path'],{}); yy=y+111+(i-start)*54; r=(rx+20,yy,rw-40,49)
            if i==self.pl_track and self.pl_focus==1:self.drect((63,29,81),r,radius=7)
            self.txt(self.f_mono,f"{i+1:02}",UI_ACC,(rx+31,yy+14))
            self.txt(self.f_m,self.fit(self.f_m,meta.get('title',title_of(entry['path'])),rw-150),UI_FG,(rx+75,yy+3))
            self.txt(self.f_xs,self.fit(self.f_xs,meta.get('artist',''),rw-150),UI_MUTED,(rx+76,yy+28))
            self.ui_hits.append((self.R(r),("track",i)))
        if not entries:self.txt(self.f_s,"Ve a la biblioteca y pulsa Q para guardar canciones aquí.",UI_MUTED,(rx+25,y+135))
        r=(rx+24,bottom-58,(rw-60)*.48,40); self.btn(r,"B","Añadir canciones",UI_ACC,False); self.ui_hits.append((self.R(r),"library"))
        r=(rx+rw-24-(rw-60)*.48,bottom-58,(rw-60)*.48,40); self.btn(r,"ENTER","Jugar playlist",UI_ACC); self.ui_hits.append((self.R(r),"play_playlist"))
        self.txt(self.f_mono,"TAB panel   ↑↓ elegir   RE PÁG / AV PÁG ordenar   SUPR quitar selección   ESC biblioteca",UI_MUTED,(x,dh-58))
        if self.msg[1]>0:self.txt(self.f_xs,self.fit(self.f_xs,self.msg[0],dw-96),UI_FG,(x,dh-30))
        if self.pl_edit:
            xx=(dw-620)/2; yy=(dh-220)/2; self.panel((xx,yy,620,220),UI_ACC,None,255)
            self.txt(self.f_l,"Eliminar playlist" if self.pl_edit=="delete" else "Nueva playlist" if self.pl_edit=='new' else "Renombrar playlist",UI_FG,(xx+24,yy+24))
            self.drect((26,29,48),(xx+24,yy+85,572,45),radius=8); self.txt(self.f_m,self.fit(self.f_m,("No se borran los MP3 ni sus récords." if self.pl_edit=="delete" else self.pl_text+' |'),550),UI_FG,(xx+36,yy+94))
            self.txt(self.f_s,"ENTER confirmar   ·   ESC cancelar",UI_MUTED,(xx+24,yy+165))
            self.ui_hits=[]

    def menu_click(self,action,pos):
        if action=="library": self.goto_songs()
        elif action=="playlists": self.goto_playlists()
        elif action=="tutorial": self.start_tutorial()
        elif action=="settings": self.open_settings("intro")
        elif action=="return_settings": self.state=self.settings_return
        elif action=="new_playlist": self.playlist_key(pygame.K_n)
        elif action=="rename_playlist": self.playlist_key(pygame.K_r)
        elif action=="play_playlist": self.open_album()
        elif action=="start_difficulty": self.start_play()
        elif action=="back_difficulty": self.on_key(pygame.K_ESCAPE)
        elif isinstance(action,tuple):
            if action[0]=="difficulty":
                self.sel_diff=action[1]; self.audio.sfx("move")
            elif action[0]=="playlist": self.activate_playlist(action[1]); self.pl_focus=0
            elif action[0]=="track": self.pl_track=action[1]; self.pl_focus=1
            elif action[0]=="volume":
                _,i,r=action; self.setting_sel=i; self.adjust_volume(i,value=(pos[0]/self.K-r[0])/r[2])

    def on_key(self, key):
        st = self.state
        if key == pygame.K_F1:
            self.debug = not self.debug
        elif key == pygame.K_F2:
            self.audio.muted = not self.audio.muted
        elif key == pygame.K_F4:
            self.soft = not self.soft
            self.banner = ("EFECTOS SUAVES " + ("ACTIVADOS" if self.soft else "DESACTIVADOS"), 1.8)
        elif key == pygame.K_F11:
            self.apply_display(not self.fullscreen)
            return
        if st == "intro":
            if key == pygame.K_RETURN:
                self.audio.sfx("select")
                self.start_tutorial()
            elif key == pygame.K_s:
                self.audio.sfx("select")
                self.goto_songs()
            elif key == pygame.K_p: self.goto_playlists()
            elif key == pygame.K_v: self.open_settings("intro")
            elif key == pygame.K_ESCAPE:
                self.quit()
        elif st == "settings":
            if key == pygame.K_ESCAPE: self.state=self.settings_return
            elif key in (pygame.K_UP,pygame.K_DOWN): self.setting_sel=1-self.setting_sel
            elif key in (pygame.K_LEFT,pygame.K_RIGHT): self.adjust_volume(self.setting_sel, .05 if key==pygame.K_RIGHT else -.05)
        elif st == "playlists":
            self.playlist_key(key)
        elif st == "songs":
            if self.searching:
                if key == pygame.K_BACKSPACE:
                    self.query=self.query[:-1]; self.reset_selection()
                elif key in (pygame.K_ESCAPE, pygame.K_RETURN):
                    self.end_search()
                return
            items=self.items_for_menu()
            if key in (pygame.K_LEFT,pygame.K_RIGHT):
                self.cycle_artist(-1 if key==pygame.K_LEFT else 1)
            elif key in (pygame.K_UP,pygame.K_DOWN) and items:
                self.sel=(self.sel+(-1 if key==pygame.K_UP else 1))%len(items)
                self.audio.sfx("move")
            elif key==pygame.K_F5 and items:
                path=items[min(self.sel,len(items)-1)]["entry"]["path"]
                self.preview_errors.pop(path,None)
                self.preview_data.pop(path,None)
                self.cache.pop(path,None)
                if self.preview_song is not None and self.preview_song.path==path: self.preview_song=None
                self.preview_since=self.t-.5
                self.msg=("Reintentando análisis…",3.)
            elif key==pygame.K_RETURN: self.song_action(("play",))
            elif key==pygame.K_u: self.song_action(("add",))
            elif key in (pygame.K_p,pygame.K_a): self.song_action(("album",))
            elif key==pygame.K_q: self.song_action(("mark",))
            elif key==pygame.K_v: self.open_settings("songs")
            elif key in (pygame.K_d,pygame.K_f): self.song_action(("filter",))
            elif key in (pygame.K_o,pygame.K_TAB): self.song_action(("order",))
            elif key==pygame.K_k: self.song_action(("skin",))
            elif key==pygame.K_SLASH: self.song_action(("search",))
            elif key==pygame.K_DELETE and items:
                e=items[min(self.sel,len(items)-1)]["entry"]
                for playlist in self.playlists:
                    if e["path"] in playlist["paths"]: playlist["paths"].remove(e["path"])
                self.persist_playlists()
                remove_song(self.lib,e); self.reset_selection()
            elif key==pygame.K_ESCAPE:
                self.enter_attract("intro")
        elif st == "browser":
            n = len(self.br_items)
            if key in (pygame.K_UP, pygame.K_w) and n:
                self.br_sel = (self.br_sel - 1) % n
            elif key in (pygame.K_DOWN, pygame.K_s) and n:
                self.br_sel = (self.br_sel + 1) % n
            elif key == pygame.K_RETURN:
                self.br_enter()
            elif key in (pygame.K_LEFT, pygame.K_BACKSPACE):
                self.br_up()
            elif key == pygame.K_a:
                self.br_add_all()
            elif key == pygame.K_ESCAPE:
                self.state = "songs"
        elif st == "analyzing":
            if key == pygame.K_ESCAPE:
                self.clear_album(); self.state = "playlists" if self.pl_return else "songs"
        elif st == "difficulty":
            if key in (pygame.K_LEFT, pygame.K_a, pygame.K_UP, pygame.K_w):
                self.sel_diff = (self.sel_diff - 1) % 3
                self.audio.sfx("move")
            elif key in (pygame.K_RIGHT, pygame.K_d, pygame.K_DOWN, pygame.K_s):
                self.sel_diff = (self.sel_diff + 1) % 3
                self.audio.sfx("move")
            elif key == pygame.K_RETURN:
                self.start_play()
            elif key == pygame.K_ESCAPE:
                self.clear_album(); self.state = "playlists" if self.pl_return else "songs"
        elif st == "tutorial":
            if key in KEYDIRS:
                self.want = KEYDIRS[key]
            elif key == pygame.K_ESCAPE or (key == pygame.K_RETURN and self.tut_step == len(TUT_STEPS) - 1):
                self.goto_songs()
        elif st == "countdown":
            if key == pygame.K_ESCAPE:
                self.goto_session_menu()
        elif st == "play":
            if key in KEYDIRS:
                self.want = KEYDIRS[key]
            elif key == pygame.K_ESCAPE:
                self.state = "pause"
                self.audio.pause()
            elif key in (pygame.K_COMMA, pygame.K_PERIOD):
                self.latency += 0.01 if key == pygame.K_PERIOD else -0.01
            elif self.debug:
                if pygame.K_1 <= key <= pygame.K_4:
                    self.start_transition(key - pygame.K_1, "debug")
                elif key == pygame.K_m:
                    self.apply_map(random.choice(STYLES))
                elif key == pygame.K_p:
                    self.show_paths = not self.show_paths
        elif st == "pause":
            if key == pygame.K_ESCAPE:
                self.state = "play"
                self.audio.unpause()
            elif key in (pygame.K_COMMA, pygame.K_PERIOD):
                self.latency += 0.01 if key == pygame.K_PERIOD else -0.01
            elif key == pygame.K_v: self.open_settings("pause")
            elif key == pygame.K_q:
                self.audio.unpause()
                self.goto_session_menu()
        elif st == "results":
            if key in (pygame.K_RETURN, pygame.K_ESCAPE):
                self.audio.sfx("select")
                self.goto_session_menu()
            elif key == pygame.K_t:
                self.start_tutorial()

    def quit(self):
        self.audio.stop_song()
        self.clear_album()
        self.lib["latency"] = self.latency
        save_lib(self.lib)
        pygame.quit()
        sys.exit()

    def run(self):
        while True:
            dt = min(self.clock.tick(60) / 1000, 0.05)
            self.adapt_quality(dt)
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    self.quit()
                elif e.type == pygame.KEYDOWN:
                    self.on_key(e.key)
                elif e.type == pygame.TEXTINPUT and self.state == "playlists" and self.pl_edit in ("new","rename"):
                    self.pl_text=(self.pl_text+e.text)[:48]
                elif e.type == pygame.MOUSEBUTTONDOWN and self.state in ("intro","settings","playlists","difficulty") and e.button==1:
                    for rect,action in self.ui_hits:
                        if rect.collidepoint(e.pos): self.menu_click(action,e.pos); break
                elif e.type == pygame.TEXTINPUT and self.state == "songs" and self.searching:
                    if e.text != "/" or self.query:
                        self.query = (self.query + e.text)[:150]
                        self.reset_selection()
                elif e.type == pygame.MOUSEBUTTONDOWN and self.state == "songs" and e.button == 1:
                    for rect, action in self.song_hits:
                        if rect.collidepoint(e.pos):
                            self.song_action(action)
                            break
                elif e.type == pygame.MOUSEWHEEL and self.state == "playlists" and not self.pl_edit:
                    for _ in range(abs(e.y)): self.playlist_key(pygame.K_UP if e.y>0 else pygame.K_DOWN)
                elif e.type == pygame.MOUSEWHEEL and self.state == "songs":
                    items = self.items_for_menu()
                    if items: self.sel = max(0,min(len(items)-1,self.sel-e.y))
                elif e.type == pygame.DROPFILE:
                    self.on_drop(e.file)
            self.update(dt)
            self.draw()
            pygame.display.flip()


if __name__ == "__main__":
    Game(fullscreen="--ventana" not in sys.argv).run()
