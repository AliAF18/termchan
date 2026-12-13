#!/usr/bin/env python3
"""termchan -- a tiny pixel-art girl who lives in your terminal.

Move your mouse and she walks along the command lines to follow it,
hopping between them. Click for hearts, press q to quit.

Zero dependencies. Needs a terminal with ANSI colours, SGR mouse
reporting and at least 40x16 cells: Windows Terminal, iTerm2, WezTerm,
kitty, GNOME Terminal, Konsole, Alacritty, tmux with ``set -g mouse on``.
"""

from __future__ import annotations

import argparse
import os
import random
import re
import shutil
import sys
import time
from dataclasses import dataclass

__version__ = "0.1.0"

MIN_W, MIN_H = 40, 16

# --- xterm-256 palette -------------------------------------------------------
HAIR = 213
HAIR_HI = 219
SKIN = 223
EYE = 16
BLUSH = 218
MOUTH = 161
DRESS = 45
DRESS_DK = 39
SHOE = 131
LINE = 240
FLOWER = 211
HINT = 244
HEART_A = 198
HEART_B = 206
BUBBLE_BG = 201
BUBBLE_FG = 231
SPARK = 219

PALETTE = {
    "H": HAIR,
    "h": HAIR_HI,
    "S": SKIN,
    "E": EYE,
    "B": BLUSH,
    "M": MOUTH,
    "D": DRESS,
    "d": DRESS_DK,
    "L": SKIN,
    "F": SHOE,
}

# 9x9 pixel sprite. Each pixel is drawn two cells wide so the art looks
# square-ish in a character grid; '.' is transparent.
SPRITE = [
    ".HHHHHhH.",
    "HHhSSSHHH",
    ".HSSSSSH.",
    ".SESSSES.",
    "..BSMBS..",
    ".DDDDDDD.",
    "DDDDDDDDD",
    "..L...L..",
    ".FF...FF.",
]
SPRITE_PX_W = 9
SPRITE_W = SPRITE_PX_W * 2  # 18 terminal cells
SPRITE_H = len(SPRITE)  # 9 rows

WALK_LEGS = [
    ("..L...L..", ".FF...FF."),
    ("...L.L...", "..FF.FF.."),
]
JUMP_LEGS = ("...L.L...", "..F...F..")

WALK_SPEED = 15.0  # cells per second
CLICK_PHRASES = ["eep!", "♡!", "pat pat", "yaaay"]
PHRASES = ["hi!", "over here!", "hehe", "wheee", "hii~", "catch me!", "♡"]

MOUSE_RE = re.compile(r"\x1b\[<(\d+);(\d+);(\d+)([Mm])")


# --- tiny cell grid ----------------------------------------------------------
class Grid:
    """A grid of (char, fg, bg) cells that renders to ANSI."""

    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.cells = [[(" ", None, None) for _ in range(w)] for _ in range(h)]

    def put(self, x, y, ch, fg=None, bg=None):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.cells[y][x] = (ch, fg, bg)

    def text(self, x, y, s, fg=None, bg=None):
        for i, ch in enumerate(s):
            self.put(x + i, y, ch, fg, bg)

    def render(self):
        lines = []
        for row in self.cells:
            parts = []
            cur_fg = cur_bg = None
            for ch, fg, bg in row:
                if (fg, bg) != (cur_fg, cur_bg):
                    parts.append("\x1b[0m")
                    if fg is not None:
                        parts.append("\x1b[38;5;%dm" % fg)
                    if bg is not None:
                        parts.append("\x1b[48;5;%dm" % bg)
                    cur_fg, cur_bg = fg, bg
                parts.append(ch)
            parts.append("\x1b[0m")
            lines.append("".join(parts))
        return "\n".join(lines)


@dataclass
class Platform:
    """A drawn line she can stand on; ``row`` is where the line is drawn."""

    row: int
    x0: int
    x1: int


@dataclass
class Hop:
    """A scripted, guaranteed-to-land jump arc."""

    t0: float
    dur: float
    x0: float
    x1: float
    y0: float
    y1: float
    lift: float


@dataclass
class Particle:
    ch: str
    x: float
    y: float
    vx: float
    vy: float
    ttl: float
    color: int


@dataclass
class MouseEvent:
    kind: str  # "mouse" | "quit"
    cb: int = 0
    x: int = 0
    y: int = 0
    final: str = "M"

    @property
    def is_click(self):
        # SGR reports press with final 'M', button bits 0 and no motion bit.
        return (
            self.final == "M"
            and (self.cb & 64) == 0
            and (self.cb & 32) == 0
            and (self.cb & 3) == 0
        )


def parse_input(buf):
    """Split a raw input buffer into events and an unconsumed remainder."""
    events = []
    i = 0
    n = len(buf)
    while i < n:
        ch = buf[i]
        if ch == "\x1b":
            if buf.startswith("\x1b[<", i):
                m = MOUSE_RE.match(buf, i)
                if m:
                    events.append(
                        MouseEvent(
                            kind="mouse",
                            cb=int(m.group(1)),
                            x=int(m.group(2)) - 1,
                            y=int(m.group(3)) - 1,
                            final=m.group(4),
                        )
                    )
                    i = m.end()
                    continue
                if n - i < 48:  # probably a sequence split across reads
                    return events, buf[i:]
                i += 1
                continue
            if buf.startswith("\x1b[", i):
                # Some other CSI escape (arrows, focus events, ...): skip it.
                j = i + 2
                while j < n and not ("\x40" <= buf[j] <= "\x7e"):
                    j += 1
                if j >= n:
                    return events, buf[i:]
                i = j + 1
                continue
            i += 1  # lone ESC: ignore
            continue
        if ch in "qQ" or ch == "\x03":
            events.append(MouseEvent(kind="quit"))
        i += 1
    return events, ""


def parse_size(value):
    m = re.match(r"^\s*(\d+)\s*[x×]\s*(\d+)\s*$", value)
    if not m:
        raise argparse.ArgumentTypeError("size must look like 100x30")
    return int(m.group(1)), int(m.group(2))


# --- world -------------------------------------------------------------------
def make_platforms(w, h):
    """Build 1-3 horizontal command lines, bottom first.

    Lines are spaced SPRITE_H + 1 rows apart, so a line is always strictly
    above her head when she stands on the line below it.
    """
    rows = [h - 3]
    for step in (SPRITE_H + 1, (SPRITE_H + 1) * 2):
        row = h - 3 - step
        if row >= SPRITE_H:
            rows.append(row)

    platforms = []
    for i, row in enumerate(rows):
        if i == 0:
            x0, x1 = 2, w - 3
        elif i == 1:
            x0, x1 = max(2, w // 4), w - 1 - max(2, w // 5)
        else:
            x0, x1 = max(2, w // 3), w - 2 - max(2, w // 4)
        if x1 - x0 >= 12:
            platforms.append(Platform(row, x0, x1))
    if not platforms:
        platforms.append(Platform(h - 3, 1, w - 2))
    return platforms


class Playground:
    def __init__(self, w, h, seed=0):
        self.rng = random.Random(seed)
        self.w = w
        self.h = h
        self.platforms = make_platforms(w, h)
        self.platform = 0
        self.target_platform = 0
        self.x = float((w - SPRITE_W) // 2)
        self.y = float(self.platforms[0].row - SPRITE_H)
        self.facing = 1
        self.grounded = True
        self.hop = None
        self.walk_phase = 0.0
        self.moving = False
        self.happy_until = 0.0
        self.blink_until = 0.0
        self.next_blink = 1.5
        self.bubble_text = ""
        self.bubble_until = 0.0
        self.bubble_cooldown_until = 0.0
        self.jump_cooldown_until = 0.0
        self.next_idle_hop = 6.0
        self.mouse_seen = False
        self.mouse_x = w // 2
        self.mouse_y = self.platforms[0].row
        self.last_mouse_time = 0.0
        self.particles = []

    # -- input ---------------------------------------------------------------
    def on_mouse(self, ev, now):
        self.mouse_x = ev.x
        self.mouse_y = ev.y
        if not self.mouse_seen:
            self.say("hi!", now, 1.8)
        self.mouse_seen = True
        self.last_mouse_time = now
        if ev.is_click:
            self.happy_until = now + 1.0
            self.spawn_hearts(ev.x, ev.y, now)
            self.say(self.rng.choice(CLICK_PHRASES), now, 1.2)
            if self.grounded:
                self._idle_hop(now, lift=2.4, dur=0.42)

    # -- world helpers -------------------------------------------------------
    def nearest_platform(self, y):
        # Measure distance to the row just above each line (her feet).
        return min(
            range(len(self.platforms)),
            key=lambda i: abs((self.platforms[i].row - 1) - y),
        )

    def _foot_range(self, p):
        lo = max(0, p.x0 - 5)
        hi = min(self.w - SPRITE_W, p.x1 - 12)
        if hi < lo:
            hi = lo
        return lo, hi

    def _target_x(self, p):
        desired = self.mouse_x - SPRITE_W / 2.0
        lo, hi = self._foot_range(p)
        return max(lo, min(hi, desired))

    def say(self, text, now, ttl=1.6):
        self.bubble_text = text
        self.bubble_until = now + ttl

    def spawn_hearts(self, mx, my, now):
        colors = [HEART_A, HEART_B, BLUSH]
        for i in range(5):
            self.particles.append(
                Particle(
                    ch="♥",
                    x=mx + self.rng.uniform(-3, 3),
                    y=my + self.rng.uniform(-1, 1),
                    vx=self.rng.uniform(-2.0, 2.0),
                    vy=self.rng.uniform(-5.0, -2.5),
                    ttl=1.1 + self.rng.random() * 0.5,
                    color=colors[i % len(colors)],
                )
            )

    def spawn_sparkles(self, x, y):
        for i in range(4):
            self.particles.append(
                Particle(
                    ch="*",
                    x=x + self.rng.uniform(-6, 6),
                    y=y + self.rng.uniform(-1, 1),
                    vx=self.rng.uniform(-3, 3),
                    vy=self.rng.uniform(-3.0, -1.0),
                    ttl=0.45,
                    color=SPARK if i % 2 else BUBBLE_FG,
                )
            )

    # -- hops ----------------------------------------------------------------
    def _start_hop(self, target_index, now):
        p = self.platforms[target_index]
        lo, hi = self._foot_range(p)
        tx = max(lo, min(hi, self.mouse_x - SPRITE_W / 2.0))
        y1 = float(p.row - SPRITE_H)
        self.hop = Hop(
            t0=now,
            dur=min(0.9, 0.42 + 0.05 * abs(y1 - self.y)),
            x0=self.x,
            x1=tx,
            y0=self.y,
            y1=y1,
            lift=max(2.0, abs(y1 - self.y) * 0.5 + 1.6),
        )
        self.grounded = False
        self.target_platform = target_index
        self.facing = 1 if tx >= self.x else -1

    def _idle_hop(self, now, lift=1.6, dur=0.4):
        self.hop = Hop(
            t0=now, dur=dur, x0=self.x, x1=self.x,
            y0=self.y, y1=self.y, lift=lift,
        )
        self.grounded = False

    def resize(self, w, h):
        self.w, self.h = w, h
        self.platforms = make_platforms(w, h)
        self.platform = min(self.platform, len(self.platforms) - 1)
        self.target_platform = min(self.target_platform, len(self.platforms) - 1)
        # A hop aimed at the old geometry cannot land safely any more.
        self.hop = None
        self.grounded = True
        self.y = float(self.platforms[self.platform].row - SPRITE_H)
        self.x = max(0.0, min(float(w - SPRITE_W), self.x))

    # -- simulation ----------------------------------------------------------
    def update(self, dt, now):
        self.moving = False

        if self.grounded:
            # Follow the mouse's platform.
            if self.mouse_seen:
                want = self.nearest_platform(self.mouse_y)
                self.target_platform = want
                if want != self.platform and now >= self.jump_cooldown_until:
                    self._start_hop(want, now)
            if self.grounded:  # still on the ground?
                p = self.platforms[self.platform]
                self.y = float(p.row - SPRITE_H)
                tx = self._target_x(p)
                dx = tx - self.x
                if abs(dx) > 0.7:
                    step = min(abs(dx), WALK_SPEED * dt)
                    self.x += step if dx > 0 else -step
                    self.walk_phase += dt * 7.0
                    self.moving = True
                    self.facing = 1 if dx > 0 else -1
                elif self.mouse_seen and now >= self.bubble_cooldown_until:
                    if self.rng.random() < dt * 0.55:
                        self.say(self.rng.choice(PHRASES), now)
                        self.bubble_cooldown_until = now + 5.0
                # Occasional happy little hop while ignored.
                if (
                    not self.mouse_seen
                    or now - self.last_mouse_time > 4.0
                ) and now >= self.next_idle_hop and self.rng.random() < dt * 0.9:
                    self._idle_hop(now)
                    self.next_idle_hop = now + 5.0 + self.rng.random() * 5.0

        if self.hop is not None:
            t = (now - self.hop.t0) / self.hop.dur
            if t >= 1.0:
                self.x = self.hop.x1
                self.y = self.hop.y1
                self.grounded = True
                self.platform = self.target_platform
                self.jump_cooldown_until = now + 0.25
                self.hop = None
                self.spawn_sparkles(self.x + SPRITE_W / 2.0, self.y + SPRITE_H - 1)
                if self.rng.random() < 0.35:
                    self.say("wheee", now, 0.9)
            else:
                t = max(0.0, t)
                e = t * t * (3.0 - 2.0 * t)  # smoothstep for horizontal glide
                self.x = self.hop.x0 + (self.hop.x1 - self.hop.x0) * e
                self.y = (
                    self.hop.y0
                    + (self.hop.y1 - self.hop.y0) * t
                    - self.hop.lift * 4.0 * t * (1.0 - t)
                )
                self.grounded = False

        self.x = max(-4.0, min(float(self.w - SPRITE_W + 4), self.x))

        # Blinking.
        if now >= self.next_blink:
            self.blink_until = now + 0.14
            self.next_blink = now + 2.2 + self.rng.random() * 3.5

        # Particles.
        alive = []
        for pt in self.particles:
            pt.ttl -= dt
            if pt.ttl <= 0:
                continue
            pt.x += pt.vx * dt
            pt.y += pt.vy * dt
            pt.vy += 2.0 * dt  # gentle float
            alive.append(pt)
        self.particles = alive

    # -- drawing -------------------------------------------------------------
    def _sprite_rows(self, now):
        rows = list(SPRITE)
        if not self.grounded:
            rows[-2], rows[-1] = JUMP_LEGS
        elif self.moving:
            legs = WALK_LEGS[int(self.walk_phase) % 2]
            rows[-2], rows[-1] = legs
        if now < self.blink_until:
            eye_row = list(rows[4])
            eye_row[2] = "S"
            eye_row[6] = "S"
            rows[4] = "".join(eye_row)
        if self.facing < 0:
            rows = [row[::-1] for row in rows]
        return rows

    def draw(self, now):
        g = Grid(self.w, self.h)

        # The lines she lives on.
        for p in self.platforms:
            for x in range(max(0, p.x0), min(self.w - 1, p.x1) + 1):
                g.put(x, p.row, "─", LINE)
            g.put(max(0, p.x0), p.row, "•", FLOWER)
            g.put(min(self.w - 1, p.x1), p.row, "•", FLOWER)

        # Hearts and sparkles.
        for pt in self.particles:
            g.put(int(round(pt.x)), int(round(pt.y)), pt.ch, pt.color)

        # The girl.
        sx = int(round(self.x))
        sy = int(round(self.y))
        happy = now < self.happy_until
        for dy, row in enumerate(self._sprite_rows(now)):
            y = sy + dy
            for px, ch in enumerate(row):
                if ch == ".":
                    continue
                x = sx + px * 2
                if ch == "E" and happy:
                    g.put(x, y, "♥", HEART_A)
                    g.put(x + 1, y, " ")
                else:
                    fg = PALETTE[ch]
                    g.put(x, y, "█", fg)
                    g.put(x + 1, y, "█", fg)

        # Speech bubble.
        if self.bubble_text and now < self.bubble_until:
            text = " %s " % self.bubble_text
            bx = sx + SPRITE_W // 2 - len(text) // 2
            bx = max(0, min(self.w - len(text), bx))
            by = sy - 2
            if by >= 0:
                for i, ch in enumerate(text):
                    g.put(bx + i, by, ch, BUBBLE_FG, BUBBLE_BG)

        # Hint line.
        hint = " ♥ termchan · move your mouse and she follows · q to quit "
        if self.w < len(hint) + 2:
            hint = " q: quit · move your mouse "
        g.text(1, self.h - 1, hint[: max(0, self.w - 2)], HINT)
        return g

    def render(self, now):
        return self.draw(now).render()


# --- snapshots ----------------------------------------------------------------
def center_grid(text, w, h, fg=HINT):
    g = Grid(w, h)
    lines = text.splitlines() or [""]
    top = max(0, (h - len(lines)) // 2)
    for i, line in enumerate(lines):
        x = max(0, (w - len(line)) // 2)
        g.text(x, top + i, line[:w], fg)
    return g


def make_snapshot(cols=80, rows=24, seed=7):
    """Render one deterministic, static frame (used by tests and --snapshot)."""
    if cols < MIN_W or rows < MIN_H:
        return center_grid(
            "termchan needs a bigger window\n"
            "(at least %dx%d, this is %dx%d)" % (MIN_W, MIN_H, cols, rows),
            cols,
            rows,
        ).render()

    play = Playground(cols, rows, seed=seed)
    idx = min(1, len(play.platforms) - 1)
    play.platform = play.target_platform = idx
    p = play.platforms[idx]
    play.x = float(max(0, min(cols - SPRITE_W, cols // 2 - SPRITE_W)))
    play.y = float(p.row - SPRITE_H)
    play.grounded = True
    play.moving = True
    play.walk_phase = 1.0
    play.facing = 1
    play.mouse_seen = True
    play.mouse_x = min(cols - 4, int(play.x) + SPRITE_W + 12)
    play.mouse_y = p.row - 2
    play.blink_until = 0.0
    play.say("hi!", 8.0, 10.0)
    play.spawn_hearts(play.mouse_x, p.row - 7, 0.0)
    play.spawn_sparkles(play.x + SPRITE_W / 2.0, p.row - 2)
    now = 1.0
    return play.render(now)


# --- terminal plumbing --------------------------------------------------------
def enable_windows_ansi():
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # VT processing
    except Exception:
        pass


class InputReader:
    """Non-blocking raw keyboard/mouse input."""

    def __init__(self):
        self.buf = ""
        self._windows = os.name == "nt"
        if self._windows:
            import msvcrt

            self._msvcrt = msvcrt
        else:
            import termios
            import tty

            self._fd = sys.stdin.fileno()
            self._old = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)

    def read(self):
        if self._windows:
            chars = []
            while self._msvcrt.kbhit():
                chars.append(self._msvcrt.getwch())
            return "".join(chars)
        import select

        ready, _, _ = select.select([self._fd], [], [], 0)
        if not ready:
            return ""
        try:
            return os.read(self._fd, 4096).decode("utf-8", "replace")
        except OSError:
            return ""

    def close(self):
        if not self._windows:
            import termios

            try:
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old)
            except Exception:
                pass


def run_live(fps=30, seed=0):
    enable_windows_ansi()
    out = sys.stdout
    reader = InputReader()
    size = shutil.get_terminal_size(fallback=(80, 24))
    w, h = size.columns, size.lines
    play = Playground(w, h, seed=seed) if w >= MIN_W and h >= MIN_H else None
    frame_time = 1.0 / max(5, min(120, fps))

    try:
        out.write("\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[?1000h\x1b[?1003h\x1b[?1006h")
        out.flush()
        last = time.monotonic()
        while True:
            now = time.monotonic()
            dt = min(0.1, now - last)
            last = now

            events, reader.buf = parse_input(reader.buf + reader.read())
            quit_now = False
            for ev in events:
                if ev.kind == "quit":
                    quit_now = True
                elif ev.kind == "mouse" and play is not None:
                    play.on_mouse(ev, now)
            if quit_now:
                break

            new_size = shutil.get_terminal_size(fallback=(w, h))
            nw, nh = new_size.columns, new_size.lines
            if (nw, nh) != (w, h):
                w, h = nw, nh
                if w >= MIN_W and h >= MIN_H:
                    if play is None:
                        play = Playground(w, h, seed=seed)
                    else:
                        play.resize(w, h)
                else:
                    play = None

            if play is None:
                message = "termchan needs a bigger window\n(at least %dx%d)" % (
                    MIN_W,
                    MIN_H,
                )
                frame = center_grid(message, w, h).render()
            else:
                play.update(dt, now)
                frame = play.render(now)

            out.write("\x1b[H" + frame + "\x1b[J")
            out.flush()
            spent = time.monotonic() - now
            time.sleep(max(0.0, frame_time - spent))
    except KeyboardInterrupt:
        pass
    finally:
        reader.close()
        out.write("\x1b[?1006l\x1b[?1003l\x1b[?1000l\x1b[?7h\x1b[?25h\x1b[?1049l")
        out.flush()


# --- cli ----------------------------------------------------------------------
def build_parser():
    parser = argparse.ArgumentParser(
        prog="termchan",
        description="A tiny pixel-art girl who follows your mouse along the "
        "terminal lines.",
    )
    parser.add_argument(
        "--snapshot",
        action="store_true",
        help="print one static frame and exit (works without a TTY)",
    )
    parser.add_argument(
        "--size",
        type=parse_size,
        default="80x24",
        help="size of --snapshot output, e.g. 100x30 (default: 80x24)",
    )
    parser.add_argument("--fps", type=int, default=30, help="frame rate (default: 30)")
    parser.add_argument("--seed", type=int, default=None, help="random seed")
    parser.add_argument("--version", action="version", version="termchan " + __version__)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    if args.snapshot:
        cols, rows = args.size
        print(make_snapshot(cols, rows, seed=7 if args.seed is None else args.seed))
        return 0

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("termchan needs an interactive terminal.")
        print("Try: python termchan.py --snapshot")
        return 1

    run_live(fps=args.fps, seed=0 if args.seed is None else args.seed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
