"""
sonido.py  -  audio de PAC-RITMO

  * analyze_song(): motor V10 de analisis_musical.py; tempo variable, 128 bandas Mel,
                     HPSS, cromagrama, secciones, clímax, silencios y caché persistente.
  * Efectos y música de menú sintetizados (no hay archivos de audio incluidos).
  * Audio: reproduce el mp3 del usuario y da su posición exacta para sincronizar el juego.
"""
import bisect
import math
import random
import os
import tempfile
import wave

import numpy as np
import pygame

SR = 44100


# =================================================================== CANCIÓN / ANÁLISIS
class Song:
    def __init__(self):
        self.path, self.title, self.builtin = None, "Tutorial", True
        self.duration, self.bpm = 1e9, 128.0
        self.spb, self.offset = 60.0 / 128.0, 0.0
        self.onsets, self.sections, self.drops = [], [(0.0, 1)], []
        self.feats = dict(bass=0.4, high=0.2, rate=2.0)
        self.bass = self.mid = self.high = self.rms = None
        self.frr = 1.0
        self.curve = []
        self.onset_t, self.onset_s = [], []
        self.kick_t, self.kick_s, self.snare_t, self.snare_s, self.hat_t, self.hat_s = [], [], [], [], [], []
        self.segments, self.surges = [], []      # estructura que detecta el análisis
        self.beats, self.tempo, self.busy_curve = None, None, None
        self.beat_confidence = 0.0
        self.bar_busy, self.spec = None, None    # "movida" por compás y espectro de 32 bandas

    @staticmethod
    def _between(ts, ss, t0, t1):
        i, j = bisect.bisect_left(ts, t0), bisect.bisect_left(ts, t1)
        return max(ss[i:j], default=0.0)

    def onset_between(self, t0, t1):
        """Fuerza (0..1) del golpe más fuerte (cualquier banda) entre t0 y t1."""
        return self._between(self.onset_t, self.onset_s, t0, t1)

    def kick_between(self, t0, t1):
        return self._between(self.kick_t, self.kick_s, t0, t1)

    def snare_between(self, t0, t1):
        return self._between(self.snare_t, self.snare_s, t0, t1)

    def hat_between(self, t0, t1):
        return self._between(self.hat_t, self.hat_s, t0, t1)

    def _at(self, a, t):
        i = min(max(int(t * self.frr), 0), len(a) - 1)
        return float(a[i])

    def band_at(self, band, t):
        """Energía 0..1 de una banda (0 graves, 1 medios, 2 agudos) en el instante t."""
        if self.builtin:
            return (1 - (((t - self.offset) / self.spb) % 1.0)) ** 3 * (0.8 - 0.2 * band)
        return self._at((self.bass, self.mid, self.high)[band], t)

    def bass_at(self, t):
        return self.band_at(0, t)

    def energy_at(self, t):
        return 0.5 if self.builtin else self._at(self.rms, t)

    def beat_at(self,t):
        """Posición fraccional sobre pulsos detectados, extrapolada en extremos."""
        if self.beats is None or len(self.beats)<2:
            return (t-self.offset)/self.spb
        b=self.beats; i=max(0,min(len(b)-2,bisect.bisect_right(b,t)-1))
        return i+(t-b[i])/max(.001,b[i+1]-b[i])

    def time_at_beat(self,beat):
        if self.beats is None or len(self.beats)<2:
            return self.offset+beat*self.spb
        b=self.beats; i=max(0,min(len(b)-2,math.floor(beat)))
        return float(b[i]+(beat-i)*(b[i+1]-b[i]))

    def spb_at(self,t):
        if self.beats is None or len(self.beats)<2: return self.spb
        i=max(0,min(len(self.beats)-2,bisect.bisect_right(self.beats,t)-1))
        return float(self.beats[i+1]-self.beats[i])

    def tempo_at(self, t):
        """BPM local interpolado del análisis, no del intervalo entre dos ataques."""
        if self.tempo is not None and len(self.tempo):
            x = min(max(0.0, t * self.frr), len(self.tempo)-1)
            i = int(x)
            value = float(self.tempo[i]) + (x-i)*(float(self.tempo[min(i+1,len(self.tempo)-1)])-float(self.tempo[i]))
        else:
            value = self.bpm
        if not math.isfinite(value) or value <= 0:
            value = self.bpm if math.isfinite(self.bpm) and self.bpm > 0 else 120.0
        return max(55.0, min(210.0, value))

    def musical_features_at(self,t):
        if self.builtin: return (.3,.3)
        return (self._at(self.percussive,t),self._at(self.harmonic_change,t))

    def upcoming_drop(self,t,horizon=3.):
        i=bisect.bisect_left(self.drops,t)
        if i<len(self.drops): return max(0.,1-(self.drops[i]-t)/horizon)
        return 0.

    def busy_at(self, t):
        """Qué tan MOVIDA está la canción (0..1), interpolada entre compases."""
        if self.busy_curve is not None:
            return self._at(self.busy_curve,t)
        if self.bar_busy is None:
            return 0.3
        x = (t - self.offset) / (4 * self.spb) - 0.5
        i = int(math.floor(x))
        n = len(self.bar_busy)
        a, b = self.bar_busy[min(max(i, 0), n - 1)], self.bar_busy[min(max(i + 1, 0), n - 1)]
        return float(a + (b - a) * (x - i))

    def spec_at(self, t):
        """32 bandas de espectro (0..1) para visualizadores."""
        if self.spec is None:
            pulse = (1 - (((t - self.offset) / self.spb) % 1.0)) ** 3
            return [min(1.0, max(0.0, pulse * (0.9 - j * 0.02) + 0.12 + 0.10 * math.sin(t * 3 + j))) for j in range(32)]
        return self.spec[min(max(int(t * self.frr), 0), len(self.spec) - 1)]

    def level_at(self, t):
        i = bisect.bisect_right([s[0] for s in self.sections], t) - 1
        level=self.sections[max(0, i)][1]
        return max(2,level) if self.in_surge(t) else level

    def drop_between(self, t0, t1):
        return any(t0 <= d < t1 for d in self.drops)

    def segment_idx(self, t):
        """Índice de la sección (por cambios reales de la música) en el instante t."""
        if not self.segments:
            return 0
        return max(0, bisect.bisect_right([sg["t0"] for sg in self.segments], t) - 1)

    def segment_at(self, t):
        """Rasgos de la sección actual: level, busy, bright (agudos), bassr (graves), energy."""
        if not self.segments:
            return dict(level=1, busy=0.3, bright=0.33, bassr=0.4, energy=0.5)
        return self.segments[self.segment_idx(t)]

    def in_surge(self, t):
        """¿Estamos en una parte MUY MOVIDA de la canción?"""
        return any(a <= t < b for a, b in self.surges)


def builtin_song(bpm=128.0):
    s = Song()
    s.bpm, s.spb = bpm, 60.0 / bpm
    return s


# Una subdivisión común: no compensar el tempo de cada canción.
MOVEMENT_SUB = 2


def step_sub(spb):
    """Dos pasos por pulso en todas las canciones; el tempo determina la velocidad."""
    return MOVEMENT_SUB


class MovementClock:
    """Reloj musical común: integra el tempo local sobre el audio, conservando la fase.

    Dos celdas por pulso. total_beats y delta_beats sincronizan mapa, cámara y fondos.
    Suavizado exponencial de 0.22 s: evita saltos bruscos
    de velocidad, incluidos los cambios de canción en una playlist.
    """
    def __init__(self, song, t=0.0):
        self.bpm = song.tempo_at(t)
        self.phase = 0.0
        self.total_beats = 0.0
        self.delta_beats = 0.0

    def advance(self, song, t, elapsed):
        # Una pausa o corrección hacia atrás no produce movimientos retroactivos.
        # Si el equipo se bloquea, no ejecutar de golpe varios segundos de juego.
        self.delta_beats = 0.0
        elapsed = max(0.0, min(0.5, elapsed))
        if elapsed == 0.0:
            return 0
        target = song.tempo_at(t - elapsed * 0.5)
        tau = 0.22
        k = -math.expm1(-elapsed/tau)
        integral = target*elapsed + (self.bpm-target)*tau*k
        self.bpm += (target-self.bpm)*k
        self.delta_beats = integral / 60.0
        self.total_beats += self.delta_beats
        self.phase += MOVEMENT_SUB * self.delta_beats
        steps = int(self.phase + 1e-9)
        self.phase = max(0.0, self.phase - steps)
        return steps


def _smooth(a, k):
    k = max(1, int(k))
    return np.convolve(a, np.ones(k) / k, mode="same")


def _smooth3(a):
    if len(a) < 3:
        return np.asarray(a, dtype=float)
    p = np.pad(a, 1, mode="edge")
    return 0.25 * p[:-2] + 0.5 * p[1:-1] + 0.25 * p[2:]


def _norm01(a):
    return np.clip(a / (np.percentile(a, 98) + 1e-9), 0, 1)


def analyze_song(path, progress=None, max_seconds=None):
    """Motor V10; mantiene la API Song utilizada por la partida y las playlists."""
    from analisis_musical import analyze
    def fallback(p, limit):
        snd=pygame.mixer.Sound(p); sr=pygame.mixer.get_init()[0]
        pcm=pygame.sndarray.array(snd); del snd
        if limit is not None: pcm=pcm[:int(limit*sr)]
        x=pcm.astype(np.float32)/32768.
        return (x.mean(axis=1) if x.ndim==2 else x),sr
    data=analyze(path,progress,fallback,max_seconds)
    s=Song(); s.__dict__.update(data); s.path=path; s.builtin=False
    s.title=os.path.splitext(os.path.basename(path))[0]
    return s


# =================================================================== SÍNTESIS (efectos + música de menú)
def _t(n):
    return np.arange(n) / SR


def tone(freq, dur, decay=8.0, harm=(1.0,), vol=1.0):
    t = _t(int(dur * SR))
    return vol * sum(h * np.sin(2 * np.pi * freq * (i + 1) * t) for i, h in enumerate(harm)) * np.exp(-decay * t)


def sweep(f0, f1, dur, decay=4.0, vol=1.0):
    n = int(dur * SR)
    return vol * np.sin(2 * np.pi * np.cumsum(np.linspace(f0, f1, n)) / SR) * np.exp(-decay * _t(n))


def noise(dur, decay=10.0, vol=1.0):
    n = int(dur * SR)
    return vol * (np.random.rand(n) * 2 - 1) * np.exp(-decay * _t(n))


def lowpass(x, k):
    return np.convolve(x, np.ones(k) / k, mode="same")


def cat(*a):
    return np.concatenate(a)


def to_sound(mono, vol=1.0):
    s = (np.tanh(mono) * 32767 * vol).astype(np.int16)
    return pygame.sndarray.make_sound(np.ascontiguousarray(np.column_stack((s, s))))


def _put(buf, x, start):
    n = len(buf)
    start %= n
    end = start + len(x)
    if end <= n:
        buf[start:end] += x
    else:
        buf[start:] += x[:n - start]
        buf[:end - n] += x[n - start:]


def build_loop(full, bpm=128.0):
    """Loop de 8 compases en La menor. full=True añade batería (se usa en el tutorial)."""
    spb = round(60.0 / bpm * SR)
    sp16 = spb // 4
    buf = np.zeros(8 * 4 * spb)
    roots = [110.0, 87.31, 130.81, 98.0]
    chords = [[440, 523.25, 659.25, 880], [349.23, 440, 523.25, 698.46],
              [523.25, 659.25, 783.99, 1046.5], [392, 493.88, 587.33, 783.99]]
    kick = sweep(150, 45, 0.22, 12) * 1.3
    clap = (lambda x: x - lowpass(x, 8))(noise(0.18, 22)) * 1.2
    hat = np.diff(noise(0.06, 70), prepend=0) * 0.8
    pat = [0, 1, 2, 3, 2, 1, 2, 3]
    for bar in range(8):
        c = bar // 2
        if not full and bar % 2 == 0:
            n = 8 * spb
            env = np.sin(np.pi * np.arange(n) / n) ** 1.5
            _put(buf, sum(np.sin(2 * np.pi * f * 0.5 * _t(n)) for f in chords[c][:3]) * env * 0.12, bar * 4 * spb)
        for st in range(16):
            pos = (bar * 16 + st) * sp16
            _put(buf, tone(chords[c][pat[st % 8]], 0.16, 14, (1, .35, .15)) * (0.16 if full else 0.11), pos)
            if full:
                if st % 4 == 0:
                    _put(buf, kick * 0.9, pos)
                if st in (4, 12):
                    _put(buf, clap * 0.5, pos)
                if st % 4 == 2:
                    _put(buf, hat * 0.35, pos)
                if st % 2 == 0:
                    _put(buf, tone(roots[c] * (1 if st % 4 == 0 else 2), 0.22, 7, (1, .5, .25)) * 0.33, pos)
            elif st % 4 == 2:
                _put(buf, hat * 0.18, pos)
    buf /= max(1.0, np.abs(buf).max() / 0.85)
    return to_sound(buf)


def build_sfx():
    S = {}
    S["dot0"] = to_sound(tone(740, 0.05, 32, (1, .3)), 0.35)
    S["dot1"] = to_sound(tone(988, 0.05, 32, (1, .3)), 0.35)
    for k, f in enumerate((523, 587, 659, 740, 831)):
        S[f"catch{k + 1}"] = to_sound(cat(tone(f, 0.07, 12, (1, .4)), tone(f * 1.5, 0.2, 9, (1, .4))), 0.6)
    sc = [330, 392, 494, 587, 659, 784, 988]
    parts = []
    for i in range(7):
        parts += [tone(random.choice(sc), 0.05, 22, (1, .5)) * (0.6 + 0.4 * (i % 2)), noise(0.02, 40) * 0.3]
    S["mutate"] = to_sound(cat(*parts), 0.45)
    t = _t(int(1.2 * SR))
    env = np.sin(np.pi * t / 1.2) ** 2
    S["whoosh"] = to_sound(lowpass(noise(1.2, 0.3), 30) * 5 * env + sweep(160, 1000, 1.2, 0.6) * 0.25 * env, 0.7)
    S["move"] = to_sound(tone(660, 0.04, 40), 0.4)
    S["select"] = to_sound(cat(tone(660, 0.07, 18), tone(990, 0.14, 12)), 0.6)
    S["beep"] = to_sound(tone(440, 0.15, 8), 0.6)
    S["go"] = to_sound(tone(880, 0.4, 5, (1, .4)), 0.7)
    S["end"] = to_sound(sweep(880, 110, 1.0, 2.5), 0.7)
    S["item"] = to_sound(cat(tone(1320, 0.05, 20), tone(1760, 0.09, 14)), 0.4)                      # aparece un ítem
    S["freeze"] = to_sound(cat(*[tone(f, 0.05, 14, (1, .6, .3)) for f in (2349, 1976, 1760, 1480, 1175, 988)])
                           + 0.0, 0.6)                                                               # cristales de hielo
    S["slow"] = to_sound(sweep(700, 90, 0.8, 2.2) + sweep(350, 45, 0.8, 2.2) * 0.6, 0.6)             # el tiempo se frena
    return S


def crossfade_pcm(a, b):
    """Mezcla PCM estéreo int16, sin recortes ni silencio artificial."""
    n = len(a)
    if n != len(b):
        raise ValueError("Longitudes de fundido incompatibles")
    if not n:
        return a.copy()
    f = np.linspace(0, 1, n, dtype=np.float32)[:, None]
    return np.rint(a.astype(np.float32)*(1-f) + b.astype(np.float32)*f).astype(np.int16)


def build_album_mix(paths, progress=None, cancelled=lambda: False, fade=1.5):
    """Prepara un WAV temporal continuo. Solo mantiene una pista PCM y una cola en RAM."""
    pr = progress or (lambda v: None)
    fd, output = tempfile.mkstemp(prefix="pacritmo-album-", suffix=".wav")
    os.close(fd)
    starts, lengths, tail, frames = [], [], None, 0
    try:
        if pygame.mixer.get_init() != (SR, -16, 2):
            raise RuntimeError("El modo álbum requiere audio PCM estéreo a 44100 Hz")
        with wave.open(output, 'wb') as wav:
            wav.setparams((2, 2, SR, 0, 'NONE', 'not compressed'))
            for i, path in enumerate(paths):
                if cancelled(): raise InterruptedError("Preparación cancelada")
                snd = pygame.mixer.Sound(path)
                pcm = pygame.sndarray.array(snd)
                del snd
                if len(pcm) < SR*8: raise ValueError("Pista demasiado corta: " + os.path.basename(path))
                lengths.append(len(pcm)/SR)
                overlap = 0 if tail is None else min(len(tail), len(pcm)//2)
                starts.append((frames-overlap)/SR)
                if tail is not None:
                    if len(tail)>overlap: wav.writeframesraw(tail[:-overlap].tobytes())
                    wav.writeframesraw(crossfade_pcm(tail[-overlap:], pcm[:overlap]).tobytes())
                reserve = min(round(fade*SR), len(pcm)//2) if i+1<len(paths) else 0
                end = len(pcm)-reserve
                # Bloques pequeños: no duplicar toda la pista al convertir a bytes.
                for j in range(overlap,end,SR*10):
                    if cancelled(): raise InterruptedError("Preparación cancelada")
                    wav.writeframesraw(pcm[j:min(end,j+SR*10)].tobytes())
                tail = pcm[end:].copy() if reserve else None
                frames += len(pcm)-overlap
                del pcm
                pr((i+1)/len(paths))
        return output, starts, lengths, frames/SR
    except BaseException:
        try: os.unlink(output)
        except OSError: pass
        raise


class Audio:
    def __init__(self):
        self.ok, self.track, self.muted, self.vol, self.song_on = False, None, False, 0.5, False
        self.preview = False
        self.music_volume, self.effects_volume = .8, .8
        try:
            pygame.mixer.init(SR, -16, 2, 512, allowedchanges=0)
            pygame.mixer.set_num_channels(16)
            pygame.mixer.set_reserved(1)
            self.mch = pygame.mixer.Channel(0)
            self.music = {"menu": build_loop(False), "game": build_loop(True)}
            self.fx = build_sfx()
            self.ok = True
        except Exception as e:
            print("Audio desactivado:", e)

    def play_music(self, name):
        if not self.ok or (self.track == name and not self.song_on):
            return
        self.stop_song()
        self.track = name
        self.mch.stop()
        if name:
            self.mch.play(self.music[name], loops=-1)

    def play_song(self, path, preview=False):
        if not self.ok:
            return False
        self.stop_song()
        self.mch.stop()
        self.track = None
        try:
            pygame.mixer.music.load(path)
            pygame.mixer.music.set_volume(0.0 if self.muted else (0.38 if preview else 0.9)*self.music_volume)
            pygame.mixer.music.play(loops=-1 if preview else 0)
        except Exception as e:
            print("No se pudo reproducir:", e)
            return False
        self.song_on = True
        self.preview = preview
        return True

    def stop_song(self):
        if self.ok and self.song_on:
            pygame.mixer.music.stop()
            pygame.mixer.music.unload()
        self.song_on = False
        self.preview = False

    def song_pos(self):
        """Segundos reproducidos del mp3 (-1 si aún no suena)."""
        if not (self.ok and self.song_on):
            return -1.0
        p = pygame.mixer.music.get_pos()
        return p / 1000.0 if p >= 0 else -1.0

    def song_ended(self):
        return self.ok and self.song_on and not pygame.mixer.music.get_busy()

    def pause(self):
        if self.ok:
            pygame.mixer.pause()
            pygame.mixer.music.pause()

    def unpause(self):
        if self.ok:
            pygame.mixer.unpause()
            pygame.mixer.music.unpause()

    def sfx(self, name):
        if self.ok and name in self.fx:
            ch = pygame.mixer.find_channel()
            if ch:
                ch.set_volume(self.effects_volume)
                ch.play(self.fx[name])

    def set_volume(self, dt):
        if not self.ok:
            return
        target = 0.0 if self.muted else self.music_volume * (0.38 if self.preview else 0.9 if self.song_on else 0.55)
        self.vol += (target - self.vol) * min(1.0, dt * 5)
        self.mch.set_volume(self.vol)
        pygame.mixer.music.set_volume(self.vol)
