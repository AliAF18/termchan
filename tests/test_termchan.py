import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import termchan
from termchan import (
    JUMP_LEGS,
    SPRITE,
    SPRITE_H,
    SPRITE_PX_W,
    SPRITE_W,
    WALK_LEGS,
    MouseEvent,
    Playground,
    make_platforms,
    make_snapshot,
    parse_input,
    parse_size,
)

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def plain(text):
    return ANSI_RE.sub("", text)


class SpriteTests(unittest.TestCase):
    def test_every_sprite_row_is_nine_pixels(self):
        for row in SPRITE:
            self.assertEqual(len(row), SPRITE_PX_W, row)

    def test_sprite_uses_known_pixels_only(self):
        allowed = set(termchan.PALETTE) | {"."}
        for row in SPRITE:
            self.assertTrue(set(row) <= allowed, row)

    def test_animation_frames_match_width(self):
        for legs in WALK_LEGS:
            for row in legs:
                self.assertEqual(len(row), SPRITE_PX_W)
        for row in JUMP_LEGS:
            self.assertEqual(len(row), SPRITE_PX_W)

    def test_sprite_geometry(self):
        self.assertEqual(SPRITE_H, len(SPRITE))
        self.assertEqual(SPRITE_W, SPRITE_PX_W * 2)


class LayoutTests(unittest.TestCase):
    def test_default_terminal_has_two_lines(self):
        platforms = make_platforms(80, 24)
        self.assertEqual(len(platforms), 2)
        self.assertEqual([p.row for p in platforms], [21, 11])

    def test_tall_terminal_has_three_lines(self):
        platforms = make_platforms(80, 32)
        self.assertEqual(len(platforms), 3)
        self.assertEqual([p.row for p in platforms], [29, 19, 9])

    def test_small_terminal_has_one_line(self):
        self.assertEqual(len(make_platforms(40, 16)), 1)

    def test_lines_clear_her_head(self):
        platforms = make_platforms(100, 40)
        self.assertGreaterEqual(len(platforms), 2)
        for p in platforms:
            self.assertGreaterEqual(p.row, SPRITE_H)
        for lower, upper in zip(platforms, platforms[1:]):
            self.assertGreaterEqual(lower.row - upper.row, SPRITE_H + 1)

    def test_platforms_stay_inside_the_screen(self):
        for w, h in [(40, 16), (52, 20), (80, 24), (120, 40)]:
            for p in make_platforms(w, h):
                self.assertGreaterEqual(p.x0, 0)
                self.assertLessEqual(p.x1, w - 1)
                self.assertGreaterEqual(p.x1 - p.x0, 12)


class InputTests(unittest.TestCase):
    def test_mouse_move(self):
        events, rest = parse_input("\x1b[<35;10;5M")
        self.assertEqual(rest, "")
        self.assertEqual(len(events), 1)
        ev = events[0]
        self.assertEqual(ev.kind, "mouse")
        self.assertEqual((ev.cb, ev.x, ev.y), (35, 9, 4))
        self.assertFalse(ev.is_click)

    def test_left_click(self):
        events, _ = parse_input("\x1b[<0;12;6M")
        self.assertTrue(events[0].is_click)

    def test_release_is_not_click(self):
        events, _ = parse_input("\x1b[<0;12;6m")
        self.assertFalse(events[0].is_click)

    def test_wheel_is_not_click(self):
        events, _ = parse_input("\x1b[<64;12;6M")
        self.assertFalse(events[0].is_click)

    def test_split_sequence_is_kept_for_later(self):
        first, rest = parse_input("\x1b[<35;10;")
        self.assertEqual(first, [])
        self.assertEqual(rest, "\x1b[<35;10;")
        events, rest = parse_input(rest + "5M")
        self.assertEqual(rest, "")
        self.assertEqual(events[0].x, 9)

    def test_q_and_ctrl_c_quit(self):
        for raw in ("q", "Q", "\x03"):
            events, _ = parse_input(raw)
            self.assertEqual(events[0].kind, "quit")

    def test_arrow_keys_are_ignored(self):
        events, rest = parse_input("\x1b[Aq")
        self.assertEqual(rest, "")
        self.assertEqual([e.kind for e in events], ["quit"])

    def test_lone_escape_is_ignored(self):
        events, rest = parse_input("\x1b")
        self.assertEqual(events, [])
        self.assertEqual(rest, "")

    def test_parse_size(self):
        self.assertEqual(parse_size("100x30"), (100, 30))
        self.assertEqual(parse_size("40 x 16"), (40, 16))
        with self.assertRaises(Exception):
            parse_size("nope")


class SimTests(unittest.TestCase):
    def mouse(self, x, y, cb=35, final="M"):
        return MouseEvent(kind="mouse", cb=cb, x=x, y=y, final=final)

    def run_for(self, play, seconds, start=1.0, step=1 / 60):
        t = start
        end = start + seconds
        while t < end:
            t += step
            play.update(step, t)
        return t

    def test_starts_grounded_on_bottom_line(self):
        play = Playground(80, 24)
        self.assertTrue(play.grounded)
        self.assertEqual(play.platform, 0)
        self.assertEqual(play.y, play.platforms[0].row - SPRITE_H)

    def test_walks_towards_mouse_on_same_line(self):
        play = Playground(80, 24)
        start = play.x
        play.on_mouse(self.mouse(70, play.platforms[0].row - 2), 1.0)
        self.run_for(play, 2.0)
        self.assertEqual(play.platform, 0)
        self.assertTrue(play.grounded)
        self.assertGreater(play.x, start + 5)
        self.assertEqual(play.facing, 1)

    def test_hop_to_upper_line_lands_on_it(self):
        play = Playground(80, 24)
        upper = play.platforms[1]
        play.on_mouse(self.mouse(50, upper.row - 2), 1.0)
        t = 1.0
        landed = False
        for _ in range(400):
            t += 1 / 60
            play.update(1 / 60, t)
            if play.grounded and play.platform == 1:
                landed = True
                break
        self.assertTrue(landed)
        self.assertAlmostEqual(play.y, upper.row - SPRITE_H, places=5)
        self.assertLess(t - 1.0, 3.0)

    def test_click_makes_hearts_and_happy_face(self):
        play = Playground(80, 20)
        play.on_mouse(self.mouse(30, 10, cb=0), 2.0)
        self.assertGreaterEqual(len(play.particles), 5)
        self.assertGreater(play.happy_until, 2.0)

    def test_hearts_expire(self):
        play = Playground(80, 24)
        play.on_mouse(self.mouse(40, 10, cb=0), 1.0)
        self.run_for(play, 4.0)
        self.assertEqual(play.particles, [])

    def test_blink_sets_short_blink_window(self):
        play = Playground(80, 24)
        play.next_blink = 5.0
        play.update(1 / 60, 5.1)
        self.assertGreater(play.blink_until, 5.1)
        self.assertLess(play.blink_until, 5.4)

    def test_resize_keeps_her_on_screen(self):
        play = Playground(80, 24)
        play.resize(40, 16)
        self.assertTrue(play.grounded)
        self.assertGreaterEqual(play.x, 0)
        self.assertLessEqual(play.x, 40 - SPRITE_W)
        self.assertEqual(play.y, play.platforms[0].row - SPRITE_H)

    def test_resize_during_hop_cancels_cleanly(self):
        play = Playground(80, 24)
        play.on_mouse(self.mouse(50, play.platforms[1].row - 2), 1.0)
        play.update(1 / 30, 1.03)  # mid-hop
        self.assertFalse(play.grounded)
        play.resize(60, 20)
        self.assertTrue(play.grounded)
        self.assertIsNone(play.hop)
        self.assertGreaterEqual(play.y, 0)

    def test_foot_range_is_inside_platform(self):
        play = Playground(80, 24)
        for p in play.platforms:
            lo, hi = play._foot_range(p)
            self.assertGreaterEqual(lo, 0)
            self.assertLessEqual(hi, 80 - SPRITE_W)
            self.assertLessEqual(lo, hi)


class RenderTests(unittest.TestCase):
    def test_snapshot_shape(self):
        raw = make_snapshot(80, 24, seed=7)
        lines = raw.split("\n")
        self.assertEqual(len(lines), 24)
        for line in lines:
            self.assertEqual(len(plain(line)), 80)

    def test_snapshot_contains_character_and_lines(self):
        text = plain(make_snapshot(80, 24, seed=7))
        self.assertIn("█", text)
        self.assertIn("─", text)
        self.assertIn("♥", text)
        self.assertIn("termchan", text)
        self.assertIn("hi!", text)

    def test_snapshot_uses_colours(self):
        raw = make_snapshot(80, 24, seed=7)
        self.assertIn("\x1b[38;5;213m", raw)  # hair
        self.assertIn("\x1b[38;5;45m", raw)  # dress
        self.assertIn("\x1b[48;5;201m", raw)  # bubble background

    def test_snapshot_is_deterministic(self):
        self.assertEqual(
            make_snapshot(80, 24, seed=5), make_snapshot(80, 24, seed=5)
        )

    def test_small_snapshot_explains_size(self):
        text = plain(make_snapshot(30, 10))
        self.assertIn("bigger window", text)
        self.assertIn("40x16", text)
        self.assertNotIn("█", text)

    def test_render_clips_at_edges(self):
        play = Playground(40, 16)
        play.x = 0
        raw = play.render(1.0)
        self.assertEqual(len(raw.split("\n")), 16)
        for line in raw.split("\n"):
            self.assertEqual(len(plain(line)), 40)
        play.x = 40
        play.render(1.0)  # must not raise


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "termchan.py"), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )

    def test_snapshot_works_without_a_tty(self):
        result = self.run_cli("--snapshot", "--size", "60x20")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("termchan", result.stdout)
        self.assertIn("\x1b[", result.stdout)

    def test_non_tty_without_snapshot_explains(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("interactive terminal", result.stdout)

    def test_version(self):
        result = self.run_cli("--version")
        self.assertEqual(result.returncode, 0)
        self.assertIn(termchan.__version__, result.stdout)

    def test_bad_size_rejected(self):
        result = self.run_cli("--snapshot", "--size", "nope")
        self.assertEqual(result.returncode, 2)
        self.assertIn("size must look like", result.stderr)


if __name__ == "__main__":
    unittest.main()
