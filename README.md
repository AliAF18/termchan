# termchan

A tiny pixel-art girl who lives in your terminal. She walks along your command lines, follows your mouse, and hops between them. Click for hearts, press `q` to quit.

![termchan waiting on a terminal line](docs/preview.png)

*The image above is a real frame rendered with `termchan.py --snapshot --size 80x28`, converted to PNG.*

## Why

I practically live in a terminal, so I wanted something small and silly living there with me: a mascot who reacts to the mouse, blinks, hops between lines, and talks back. termchan is that. One Python file, zero dependencies, no daemon, no config. Run it for a minute, press `q`, and your terminal is exactly as you left it.

## Features

- Follows the mouse: walks toward it along her line, hops to the line nearest the pointer
- A scripted jump arc that always lands cleanly on the target line
- Walks, jumps, blinks, gets heart eyes when you click, and drops floating hearts and sparkles
- Little speech bubbles and idle hops when you ignore her
- 256-colour pixel art: a 9x9 sprite, each pixel painted as two `█` cells
- Adapts when you resize the window; needs only 40x16 cells
- `--snapshot` mode renders a static frame without a TTY (used by the tests and CI)
- Standard library only. Python 3.9+.

## Install

Clone it and run it (no install needed):

```powershell
git clone https://github.com/AliAF18/termchan.git
cd termchan
py termchan.py
```

Or install the command:

```powershell
py -m pip install .
termchan
```

On Linux and macOS use `python3` instead of `py`.

## Controls

| Input | What happens |
| --- | --- |
| Move the mouse | She walks toward it on her line, and hops to the line nearest the pointer |
| Left click | Heart eyes, a happy hop, floating hearts |
| `q` or `Ctrl+C` | Quit and restore the terminal |
| Resize the window | Lines and girl adapt on the next frame |

## Compatibility

termchan needs ANSI colours plus SGR mouse reporting (`1003`/`1006`). It works in:

- Windows Terminal, PowerShell and cmd on Windows 10+
- iTerm2, WezTerm, kitty, Alacritty, Ghostty
- GNOME Terminal, Konsole, xfce4-terminal
- tmux and screen with mouse mode on (tmux: `set -g mouse on`)

While she runs, the terminal owns the mouse, so text selection needs the usual override: hold `Shift` in Windows Terminal and most Linux terminals, or `Option` in iTerm2. macOS Terminal.app has no mouse reporting: termchan still renders and animates, but she cannot follow the pointer. Some IDE-integrated terminals behave the same way.

The minimum window is 40x16 cells. On smaller windows she shows a friendly hint instead of the playground.

## Flags

| Flag | Meaning |
| --- | --- |
| `--snapshot` | Print one static ANSI frame and exit. Works without a TTY. |
| `--size WxH` | Size for `--snapshot`. Default: `80x24`. |
| `--fps N` | Frame rate, clamped to 5-120. Default: 30. |
| `--seed N` | Seed the RNG (deterministic snapshots, reproducible hops). |
| `--version` | Print the version and exit. |

Examples:

```powershell
# normal, interactive run
py termchan.py

# render one frame for a README, CI job or screenshot
py termchan.py --snapshot --size 80x28

# deterministic frame for a pixel-diff test
py termchan.py --snapshot --size 60x20 --seed 3
```

## How it works

- Enters the alternate screen, hides the cursor, disables autowrap and enables SGR mouse tracking (`?1000`, `?1003`, `?1006`).
- Reads raw input with `msvcrt` on Windows, and `select` + `cbreak` on POSIX. Mouse movement arrives as `ESC [ < b ; x ; y M` sequences; the parser keeps incomplete sequences for the next read.
- The sprite is a 9-row character map. Letters map to xterm-256 colours; each pixel is two `█` cells wide so the art looks square-ish in a cell grid.
- One to three horizontal "command lines" are generated for the current size, spaced `sprite_height + 1` rows apart so a line is always above her head when she stands below it.
- A hop is a scripted arc: smoothstep horizontally, parabola vertically, guaranteed to land on the target line. Mouse moves retarget her between hops.
- Blinks, bubbles and particles are timed with `time.monotonic()`; the main loop defaults to 30 fps.
- Everything is restored in a `finally`: mouse tracking off, wrap on, cursor visible, alternate screen left.

## Make her yours

Everything cute lives at the top of `termchan.py`:

- `SPRITE`: nine rows of pixels using the letters in `PALETTE` (`"."` is transparent)
- `WALK_LEGS` and `JUMP_LEGS`: the two animated rows
- `PHRASES`, `CLICK_PHRASES`, `IDLE_PHRASES`: what she says
- `HAIR`, `DRESS`, `SKIN`, ...: xterm-256 colour indices
- `WALK_SPEED` and the layout/hop constants just below

No assets, no config files; edit and run.

## Development

```powershell
py -m unittest discover -s tests -v
```

The suite covers sprite geometry, platform layout, mouse-sequence parsing (including sequences split across reads), hop landing, clicks, blinking, resizing, snapshot clipping/colours, and the CLI's non-TTY behaviour. It needs no network and no extra packages. CI runs it on Ubuntu and Windows with Python 3.9 and 3.12.

## Limits

- A toy, not a window manager: one girl, one mouse, no plugins.
- Mouse support depends on the terminal; Terminal.app and some IDE terminals do not report it.
- SGR coordinates are cell-based, so very fast pointer movement makes her snap rather than glide.
- She has no memory: quit, and she forgets you.
- Tested on Windows Terminal and Windows 11; other terminals should work but are not in the CI loop (CI is non-interactive by nature).
- If a hard kill ever leaves your terminal with mouse reporting stuck on, run `reset` (or close that terminal tab) to get it back.

## License

MIT. See [LICENSE](LICENSE).
