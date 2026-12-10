# calc

A REPL calculator with four modes:

- **calc**: a precision-focused expression calculator. Every number you type becomes an exact
  `Decimal`, and the math library is wrapped to accept and return Decimals: `sqrt`, `log`, `exp`,
  the trigonometric and hyperbolic functions and more are worked out to the precision setting
  (`sin(pi)` is 0, `tan(pi/4)` is 1). What can only be worked out with floats (`gamma`, `erf`, ...)
  is marked `≈`. Also `5!`, bit and byte helpers (`bit`, `bits`, `field`, `setfield`,
  `bswap16/32/64`, `signed`, `unsigned`), and variables you can list, delete, save and load (or
  have kept from one session to the next with `autosave on`).
- **time**: times of day, durations and dates: `9:30am + 5 hours 45 minutes`, `7:30 + 4:51 + 8:56`,
  `9:30am to 5pm`, `5/16/26 - 1/20/26`, `90 days from today`, `days until 12/25`. Dates are
  month/day/year. Any guess it has to make about the input (9:30 meaning am, 5:45 being hours and
  minutes) is noted with the result. `info`, `age` and `cal` give facts about dates, and `sum`
  adds up durations.
- **convert**: unit conversions for length, mass, volume, time, speed, temperature, area, energy,
  power, pressure, data size, angle, frequency and force, including several amounts at once
  (`5 ft 9 in to cm`, `5'9" to in`) and results split into several units (`175 cm to ft in`).
  Where a unit can only mean another kind, it's taken as that, and the result says so: `16 oz to mL`
  is fluid ounces, `10 lb to N` pounds-force.
- **fuses**: estimates the current through a fuse from the voltage drop measured across it.

Enter `help` at the prompt for everything else.

## Running

From the project folder, in Command Prompt, install it once (with its two dependencies, colorama and
prompt_toolkit):

```
pip install -e .
```

Then start it from anywhere with:

```
calc
```

`-e` ("editable") runs the code in this folder, so changes to it take effect without installing
again. To run it without installing, install the dependencies (`pip install colorama prompt_toolkit`)
and, from the project folder:

```
set PYTHONPATH=src
python -P -m calc
```

`-P` keeps Python from importing modules from the folder you start in; the calculator also
drops that folder itself, so plain `python -m calc` is safe too.

Requires Python 3.15: the code uses the newest syntax and isn't kept working on older versions.
Without `prompt_toolkit` the calculator still runs, but without history, Tab completion, the
option menus, colouring, the live preview or the status bar.

**The calc prompt is Python.** Expressions are evaluated by Python itself, with imports allowed,
so text you paste runs as code: a pasted "formula" can delete files as easily as add numbers.
Only paste what you trust.

Settings and the command history are kept in `%APPDATA%\calc` (`settings.json` and
`history.txt`, which is trimmed to its last 10,000 entries). A setting changed in one calc window
doesn't undo one changed in another: each saves only what it changed. Variables saved with
`save NAME` go in `%APPDATA%\calc\vars\NAME.json` (`save` asks before replacing a set, and
`delete NAME` before deleting one); with `autosave on`, calc mode's variables are kept in
`%APPDATA%\calc\vars\autosave.json` as they change, and loaded when calc next starts.
`settings reset` (after asking) puts every setting back to its default, and any setting followed by
`reset` (`places reset`) puts back just that one.

## Working in any mode

- **Showing a result another way.** End a line with `as fraction` (or `in fraction`), `as fraction 16`
  (to the nearest 1/16), `as hex`, `as hex 8` (zero-padded), `as bin` or `as dec`. On its own,
  `as fraction` shows the last result again that way. The value itself never changes. A denominator
  is kept as given (`0.5 as fraction 16` is 8/16); add `reduce` (or `reduced`) after it to reduce the
  fraction when it can be (`0.5 as fraction 16 reduce` is 1/2). Without a denominator, a fraction is
  always reduced. `/` is short for `fraction`: `as /`, `as / 16`, `in /16 reduce`. `as eng` shows
  engineering form with an SI prefix (`7.05k`, `220n`), `as sci` scientific notation (`1.23456E+5`),
  and `as %` (or `as percent`) a percentage (0.125 is `12.5%`). Only `as fraction`, `as hex` and
  `as bin` take a number.
- **Switching modes:** enter a mode's name (`calc`, `time`, `convert` or `conv`, `fuses`), or
  `mode` (or `modes`) to list them. Put a line after the mode's name to switch and run it there in
  one go: `convert 600C to F` from any mode, `time 9am to 5pm to minutes`, `calc 2**10`,
  `mode conv 5 km to mi`. calc stays in that mode afterwards, and `undo` there takes the line back.
  (In calc mode, a variable you've called `time` still works in expressions: `time + 1`.)
- **Settings for every mode:** `places 2` rounds every number shown to at most 2 decimals (half up,
  for display only), so 1 shows as 1 and 2.5 as 2.5; `places 2 fixed` (or `places fixed 2`) always
  shows exactly 2, padding with zeros (1.00, 2.50), for money; `places off` goes back. `width 32` (or 8, 16, 64) shows negative numbers
  in hex and binary as the bit pattern a register of that width holds. `sumstats on` (or
  `sum stats on`) shows the count, mean, min and max of sum mode's entries, in calc and time
  mode. `undolimit 50` sets how
  many steps `undo` keeps (0 turns it off). `preview on|off` turns the live preview on or off.
  Time mode adds `clock 12|24`.
- **undo** takes back the last line that changed something (a result, a variable, a sum entry,
  `reset`, `load`, ...), in the mode you're in. Settings aren't undone.
- **copy** copies the last result as shown; `copy raw` copies it at full precision, without commas,
  rounding or ≈; `copy formatted` copies the whole result line as shown. Ctrl+C at the prompt is
  the same as `copy`, and leaves what you're typing as it is.
- **Keys:** Ctrl+Z undoes typing and Ctrl+W deletes the word before the cursor, as in other
  programs; Ctrl+D on an empty line leaves (as do `exit` and `quit`). `help keys` lists the rest.
- **Pasting:** several lines pasted at once run one after another (each shown as if typed), so a
  column copied from Excel adds up in sum mode; a line that obviously continues the one before
  (`1 +` then `2`) is joined to it. The line break Excel puts after a copied cell is dropped, so
  `12.5`, pasted, can be followed by ` * 2`.
- **At the prompt:** the line is coloured as the mode reads it; below it, the live preview shows
  what the line would give (calc mode only previews lines that can't change anything, and above
  1,000 digits of precision only those without function calls or fractional powers), and the
  status bar shows the mode and what's worth knowing about its settings (time mode's clock keeps
  time while you type). Up and Down go through earlier lines that start with what you've typed;
  Ctrl+R searches them. A preview that takes longer than half a second is given up.
- Switching between calc and convert mode starts the new prompt with the last result's number
  (at full precision), ready to add units to or to delete.

## Tests

```
pip install pytest hypothesis
python -m pytest
```

`python -m calc --test` does the same from the source folder (the tests aren't installed with the
package). `pyproject.toml` puts `src` on the path for pytest, so there's no need to install the
package. hypothesis is optional: without it the property tests are skipped. Lint and type checks:
`ruff check`, `ruff format`, `mypy src tests` (all three are set up for Python 3.15).

## Layout

```
src/calc/
    __main__.py        python -m calc
    app.py             the REPL: general commands, help, settings, mode switching, copying,
                       undo, the status bar and preview text, errors
    terminal.py        prompt_toolkit input: history and its search, Tab completion, option menus,
                       colouring, and the preview (on a background thread) and status bar
    display.py         how every mode shows a number: precision, places, commas, as fraction,
                       as hex/bin/dec, register width; and reading "as ..." off the end of a line
    numbers.py         reading a number as typed (mixed numbers, fractions, digit grouping), and the
                       size limit on whole numbers
    lexing.py          the colouring styles, shared by the modes' lexers
    completion.py      Suggestion: what the menus offer, independent of prompt_toolkit
    commands.py        Command and CommandTable: how a line is recognised as a command
    settings.py        Settings (the values) and SETTINGS (the commands that show/change them)
    persistence.py     saving settings to %APPDATA%\calc
    constants.py       pi and e to any number of digits (for calc mode and for convert's radian)
    style.py           colours and message formatting used everywhere
    errors.py          CalcError and the one-line error descriptions
    clipboard.py       copy_text(), through the Windows clipboard API
    modes/
        base.py        the Mode interface
        calc/          calc mode
            mode.py        commands, help text (with tested examples), output, completion
            engine.py      Evaluator: a line from start to finish, variables, sum mode, undo
                           snapshots
            rewrite.py     the input rewritten as Python: numbers (with suffixes), mod, n!
            compiler.py    compiling it, with operators, subscripts and calls routed through
                           operators.py
            preview.py     the live preview: only lines that can't change anything
            operators.py   what +, //, x[i], f(x), & ... run as: Python's semantics for Decimals,
                           and the per-operation float fallback
            tokenizer.py   splits input so numbers can be rewritten safely
            fstrings.py    rewrites the expressions inside f-strings
            mathlib.py     Decimal-aware math, full-precision log/pi/e/tau, exact round/floor
            trig.py        the trigonometric and hyperbolic functions in Decimal
            bits.py        bit, bits, field, setfield, bswap16/32/64, signed, unsigned
            saves.py       save/load: variables as JSON, by type
            numfmt.py      showing values: numbers through display.py, and containers of them
            imports.py     "import ..." and "from ... import ..."
            lexer.py       colouring
        time/          time mode
            mode.py        commands (sum, list, info, age, cal), help, output
            engine.py      TimeEngine: a line from start to finish, sum mode, showing results
            tokens.py      units, months, keywords, and splitting a line into tokens
            reader.py      reading tokens and literals: amounts, durations, times, dates
            parser.py      the grammar: + - * /, ranges, until/since, conversions
            operations.py  what each operator means for each kind of value
            context.py     what one line collects as it goes (notes, how to show the result)
            values.py      times of day, durations, dates, and how each is shown
            dates.py       info, age and cal
            lexer.py       colouring
        fuses/         fuses mode
            mode.py
            data.py        manufacturers' fuse figures and the current estimate
        convert/       convert mode
            mode.py
            units.py       the units, with exact conversion factors
tests/                 pytest suite
```

## Extending

**A new setting:** add a field to `Settings` and a `Setting` entry to `SETTINGS` in
`settings.py` (give it `options` for the completion menu). Its command then works in every
mode, it's saved and loaded automatically, and it shows up in `settings`, `help` and the
start-up line. Read it wherever it matters via `self.settings`.

**A new mode:** subclass `Mode` (see `modes/base.py`) in a new subpackage of `modes/`, and add
the class to `MODES` in `modes/__init__.py`. Implement `evaluate()` (return an `Output` with
the text to print, the text to copy, and the plain value behind it, if any) and `help_lines()`,
and optionally `suggestions()` for completion. Help, settings, `copy`/Ctrl+C, auto-copy, `cls`,
history, error reporting and the `<name> [line]`/`mode <name> [line]` commands come for free. A
long help can be split into topics with `help_sections()` (`help <topic>` then shows one). For the rest:
`redisplay()` for "as fraction" on its own; `snapshot()`/`restore()` for undo; `status_items()`
for the status bar; `preview()` and `highlight()` for the prompt (the default preview works on a
shallow copy of the mode, which is right when `evaluate()` only rebinds attributes). Mode-only
commands go in `commands()` (give them `options` to get a menu); the app refuses to start if two
commands claim the same word.
