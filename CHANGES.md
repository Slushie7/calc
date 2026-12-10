# Changes

# Unreleased

## Showing a result another way

- **`as eng`, `as sci` and `as %`**, in every mode, like `as hex`: `4700 * 1.5 as eng` is 7.05k, `123456 as sci` is
  1.23456E+5, and `0.125 as %` is 12.5% (`as percent`, `as engineering` and `as scientific` work too). `places`
  applies to each. A number too large or small for an SI prefix is shown plainly, with a note saying why.

## Sum mode

- **`sum stats on`** shows the count, mean, min and max of the entries after each one, under `list`, and with the
  final total; `sum stats off` stops it and `sum stats` says which it is. It's a setting (`sumstats`, kept between
  sessions) and works in calc and time mode. `sum + 5` is still an expression with the running total.

## Showing a result as a fraction

- **A denominator given is kept**: `0.5 as fraction 16` is 8/16 (it was reduced to 1/2), `175 cm to ft in as
  fraction 16` is 5 ft 8 14/16 in, and `2 as fraction 16` is 32/16 in calc mode (in the modes that show mixed numbers,
  a whole number is still just the number: 6 ft 0 in).
- **`reduce` (or `reduced`) after the denominator reduces it** when it can be: `0.5 as fraction 16 reduce` is 1/2.
  Without a denominator a fraction is always reduced, as before.
- **`/` is short for `fraction`**: `as /`, `as / 16`, `in /16 reduce`. It needs a space before it (`5 as/16` isn't a
  request), but not after it.

## convert mode

- **A unit that can only mean another kind is taken as that**, and a note under the result says so: `16 oz to mL` is
  16 fl oz (US), `1 cup to oz` is 8 fl oz, `1 cup 2 oz to mL` adds fluid ounces, and `10 lb to N`, `1 lb 4 oz to N`
  and `70 kg to N` are pounds-, ounces- and kilograms-force (`10 lbf to kg` gives kgf). Only oz, lb and kg stand in
  for other units, and only when there's exactly one kind the whole line can be read as; anything else is the error
  it was (`16 fl oz to g`, `1 lb to mL`). Tab completion after `16 oz to` offers volumes and forces after the masses.

# 2.6

This release works through two reviews of 2.5: "calc v2.5 — Code Audit & Usability Review" (A: bugs B1-B21,
usability U1-U8) and "calc 2.5 — code review and audit" (B: bugs B1-B26, usability U1-U17). Every finding has a test
of its own in `tests/test_review_2_5_audit.py` (A) or `tests/test_review_2_5_code_review.py` (B).

## Switching modes and running a line in one go

- **A mode's name followed by a line switches to that mode and runs the line there**: `convert 600C to F` from any
  mode, `time 9am to 5pm to minutes` from convert mode, `calc 2**10`, `conv 5 km to mi`, and the same with `mode`
  (`mode convert 600C to F`). Only the mode's title is shown, not its whole intro, and calc stays in that mode.
- The line is one step for `undo` in the mode it ran in, called by the line as typed (*Undid "convert 600C to F"*).
- Already in that mode, the line just runs. An error is shown in the new mode, which stays switched to.
- The preview, the colouring and Tab completion all treat the rest of the line as the target mode would.
- In calc mode, a variable called `time` (or `convert`, ...) still works in expressions: `time + 1`.

## Keys and pasting (B: U1, U2, B16, B17)

- **Ctrl+Z undoes typing and Ctrl+W deletes the word before the cursor**, instead of quitting at once and losing every
  variable. Ctrl+D on an empty line still leaves, as do `exit` and `quit`.
- **Ctrl+C copies the last result and keeps the line being typed** (it threw the line away), including a number
  carried over from another mode (A: U2).
- **Several pasted lines run one after another**, each shown as if typed, so a column copied from Excel adds up in
  sum mode. A line that plainly continues the one before (`1 +` then `2`, or a cell followed by `* 2`) is joined to
  it. The line break Excel puts after a copied cell is dropped as it's pasted.
- The status bar is redrawn every 5 seconds, so time mode's clock no longer stops while you aren't typing.
- `help keys` lists the keys.

## calc mode

- **Trigonometric and hyperbolic functions are worked out in Decimal, to the precision setting** (B: U3): `sin(pi)`
  is 0 (it was 1.2246467991473532E-16), `tan(pi/4)` is 1, `cos(pi/3)` is 0.5, and `sin(1)` has 28 correct digits (or
  1,000 at `prec 1000`). Also `asin`, `acos`, `atan`, `atan2`, `sinh`, `cosh`, `tanh`, `asinh`, `acosh`, `atanh`,
  `degrees`, `radians` and `hypot`. Results that are within the uncertainty of the argument of a simple value (0, 1,
  0.5) show as that value.
- **Results of functions that still work in floats are marked `≈`**, with a note (`gamma(0.5)` is
  ≈1.7724538509055159, accurate to about 16 digits). A whole number a float holds exactly isn't marked. The mark isn't
  copied.
- **Command words can be variables** (B: U4): `width = 5`, then `width + 1`. On its own, `width` still runs the
  command, and a note says so when the variable is made.
- **`ans`, `_`, `prev` and `__` can't be assigned** (B: B7): `prev = 3` said it worked, but prev was replaced at once.
  The same checks apply to `:=` (B: B25), which could make a variable called `mod`.
- **Complex literals work** (A: B20g, B: B26): `2+3j`.
- **Undo takes back changes made in place** (B: B22): `L.append(3)`, `d["a"].append(2)`. Lists, dicts and sets of up
  to 1,000 plain values are copied for undo, and put back in place, so other names for them see the change too.
- **`from math import pi as P` follows the precision** (B: B5); P stayed at 16 digits.
- **Saved lambdas keep the settings they were typed under** (B: B6): one saved with `suffix financial` (`1m` a
  million) no longer comes back with `1m` a thousandth. Older save files load as before.
- **`load` only makes plain lambdas** (B: B24): a "lambda" entry that's really any other expression (a damaged or
  hand-edited file) is refused instead of run.
- **`save` asks before replacing a saved set, and `delete NAME` before deleting one** (B: U5). `saves delete NAME`
  works too.
- **`autosave on`** (B: U12) keeps calc mode's variables in `%APPDATA%\calc\vars\autosave.json` as they change, and
  loads them when calc next starts. Off by default.
- **"Did you mean"** (B: U7): `hepl` adds *(did you mean "help"?)*; a mistyped variable suggests the variable.
- `3!!` (which is `(3!)!`, 720) has a note the first time, saying it isn't the double factorial (B: U14).
- `log(x, 1)` says log() can't use 1 as a base (B: B18), instead of `ZeroDivisionError: division by zero`.
- `range` is the real class again (B: B12): `isinstance(x, range)` works.
- A Fraction is added in sum mode (B: B13).
- `(1 << 100) - 1` at prec 28 has a note that the result has more digits than the precision, so its last digits
  were rounded away (A: U6); `help bits` mentions it.
- In sum mode, a display request shows the total that way too (`15 as hex`: *Total: 0xF*), and `as hex` on its own
  shows the total (A: U7).
- `f'{5!}'` works, and an escaped quote or a `!r` conversion in an f-string field no longer makes it fall back to
  floats (A: B12). `not(3)!` is `not (3!)` (A: B13).
- `1 + 2 # show in hex` no longer shows hex, and `x in dec` is Python's `in` when `dec` is a variable of yours
  (A: B9).
- "as hex" and "as fraction" on complex numbers, True/False and None are an error instead of being ignored (A: B14).
- `round()` no longer fails when rounding carries into a new digit at the precision (A: B3), and
  `round(1.23, -10**9)` is 0.
- `factorial`, `comb` and `perm` of numbers too large for a float give calc's size error (A: B4), and `comb(n, 0)`
  is 1 however large n is.
- `f = (lambda x: x + 1)` is recognised as a lambda, and `f = lambda_maker()` isn't (A: B20f). `x =` explains itself
  (A: B20e).

## Limits that stop runaway work

- Integer results of `*`, `+`, `-`, `//` and the rest are refused above 100,000 digits (B: B9), as Decimal results
  were; long integers are written out with Python's fast conversion, so showing one no longer takes minutes.
- Zero-padding is capped at 1,024 digits (A: B5, B: B10): `format hex 50000000` is refused, and a saved setting like it
  is reset with a warning.
- A number too large or small to work with as an exact fraction is refused (A: B5): `1E+10000000 as fraction`.
- The live preview gives up after half a second (B: B20), and refuses ranges too long to run (A: B5).
- The preview and the main thread no longer interfere: a preview asked for while a line is being handled is skipped
  (A: B21), and raising the recursion limit is shared safely between them (B: B21).

## Display

- **A split never shows a whole unit as the remainder** (A: B17, B: B1): at places 2, `1.99999 h to h min` is
  2 h 0 min, not 1 h 60 min.
- **Engineering format moves to the next prefix** when rounding reaches 1000 (A: B8, B: B3): 999.96 at places 1 is 1k.
- **`as fraction N` rounds negative halves away from zero**, as it does positive ones (A: B18, B: B8).
- Zero-padding leaves exponents alone (A: B18): 1E+40 with `format default 5` no longer shows as 00001E+40.
- The highlighting colours `_` like other names, and a trailing `as fraction 16` as a display request (A: U1).
- A pasted byte-order mark or no-break space no longer stops the preview, as it didn't stop Enter (A: B20d).
- The help is an overview with topics (A: U5, B: U6): plain `help` fits on a screen and lists `help math`,
  `help bits`, `help as`, `help keys`, ...; `help all` shows everything. `help sum` in another mode shows each mode's
  sum, and `help <Tab>` offers every mode's commands and topics.
- Switching back to a mode shows a one-line intro (B: U13); the full one is shown the first time.
- `settings reset` asks first, listing what would change, and says what the settings were (B: U15).
- When the enhanced prompt can't start, the reason is shown under the intro (A: U8).

## time mode

- **Fractional seconds are rounded to 6 places** (A: B11, B: B14), marked ≈ when rounded: `1:00 / 7` is
  ≈0:08:34.285714. 59.9999999 seconds carries into the next minute (it showed `0:00:591`).
- **`in 5 minutes`, `in 3 days` are from now** (B: U9); `in hours` and `in 24h` still convert the last result.
- **A span across a daylight saving change has a note** (B: B19): on the day the clocks go back, `since 12:00am` at
  10am notes that 11 hours of real time have passed.
- `cal 5/99` is May 1999, as 5/16/99 is everywhere else (B: B15), with a note.
- Durations whose parts have different signs keep them (A: B6): `1 month - 5 days`.
- `+= 1:00 in hours` works (A: B16), `1/100 hour` is a hundredth of an hour, and `1,000 hours` works with commas on
  (A: U3). Tab after `in` offers months, years, 24h, 12h, h:mm and h:mm:ss. `5 workdays as fraction` no longer blames
  months.
- `9:30 + 2 hours` (a duration) has a note saying how to write a time of day (B: U16).
- December of year 9999 works (A: B2).
- Numbers typed in time and convert mode are read more carefully (A: B10): spaces around one are fine, and a
  comma after a ".", "/" or "e" is refused instead of dropped (`1.2,3` was read as 1.23, `1e1,0` as 1e10).
- A number shown as 1 has a singular unit: `1 hour as fraction` is *1 hour* (it said *1 hours*).
- The intro and status bar show `prec` and `commas`, which shape its results (B: U11).
- A number copied from time mode has no ≈ (A: B15).
- In sum mode, `as fraction` on its own previews the total, not its second line (A: B20c).

## convert mode

- **More ways to write a conversion** (B: U8): `5 km in mi`, `5 ft in in`, `5 ft + 3 in to cm`, `1 h - 10 min to min`,
  `2*3 m to ft`, `(1 + 2) * 2 ft to in`, `ans cm to in`, `km to mi` (1 km), and `in km` on its own for the last
  result.
- **Radians are exact at any precision** (B: B4): `1 rad to deg` was wrong after about 52 digits at prec 100.
- The overview no longer fails when every common unit was typed (A: B1, B: B2).
- `as fraction 16` on a split keeps the exact result for the next conversion (A: B7).
- Completion works after units with a digit, such as `cm3` (A: B20b).
- A number beyond float range (1E+400) is carried over from calc mode (B: B11).
- The intro and status bar show `prec` and `commas` (B: U11).

## fuses mode

- **Readings within 10% of the rated drop are "about X, its rating"** (B: U10), instead of jumping from an estimate
  to a range and a red warning 1 mV over it. Drops can be given in volts (`0.005V`) as well as millivolts.
- `commas on` is followed, 0.99999 A shows as 1.0 A rather than 1000.0 mA, and `lp-mini` and `micro2` are coloured as
  one word (A: B19).
- With a fuse type chosen, typing a rating offers the ratings, and the current is carried to calc mode (A: U4).

## Settings

- **Two calc windows no longer undo each other's settings** (B: B23): each saves only the settings it changed.

## Install

- `pip install -e .` then `calc` (B: U17); the README says so.

# 2.5

## places

- **`places N` no longer pads with zeros.** It rounds what's shown to at most N decimals, so at
  `places 10`, 1 shows as `1` and 2.5 as `2.5` (1/3 is still `0.3333333333`).
- **`places N fixed`** (or `places fixed N`) shows exactly N decimals, padded with zeros, as
  `places N` used to: `1.00` at `places 2 fixed`, for money. `places N` on its own turns `fixed` off
  again. The status bar shows `places 2 fixed`, and it's saved and loaded with the other settings.

## Settings

- **Any setting followed by `reset` puts just that one back to its default**: `places reset`,
  `prec reset`, `format reset` (which also clears its zero-padding). "reset" is in each setting's
  option menu, after the other choices.
- `settings reset` now just says "Every setting is now back to its default", instead of then listing
  every setting and pushing that message off the screen; `settings` lists them.
- The intro's `Settings:` line is in alphabetical order.

## Polish (the 14 findings)

1. **A line that failed could become an undo step** (from 2.4): `nope`, then `undo`, said *Undid
   "nope"*, and so did the first failing line after any undo. Python's `eval()` adds
   `__builtins__` to a namespace that lacks it, and a restored snapshot lacked it. It's there from
   the start now.
2. Time mode's intro lists its own `clock` setting, and says when sum mode is on (as calc mode's does).
3. Another mode's command typed in the wrong mode says where it works: `cal` in calc mode adds
   *("cal" is a command in time mode, so enter "time" first)* under the error. Not when it's a
   variable of yours.
4. `help info` in calc mode says *(only in time mode)*.
5. `settings` and the settings part of `help` list the settings alphabetically, like the intro.
6. Errors read as Python would put them: `1/0` is `ZeroDivisionError` (it was decimal's
   `DivisionByZero`, so it read differently with `decimal off`), an overflow `OverflowError`.
   Math functions name themselves and the number as typed: `sqrt(-1)` gives *sqrt() needs a number
   that isn't negative, not -1* (it was *expected a nonnegative input, got -1.0*, the float behind
   the scenes), `log(5, 0)` *log(5, 0) isn't defined: log() needs a number greater than 0*. The same
   with `decimal off`.
7. Functions, classes and modules aren't copied (a lambda copied `<function <lambda> at 0x...>`);
   `copy` says *Nothing to copy: the last result is a function*. calc's own `math` shows as
   `<module 'math' (calc's own)>` instead of a screenful of its contents.
8. `units` on its own shows the `kinds` overview; `units all` lists every unit (about 170 lines).
9. `copy` after a convert overview (`5 km`) says to convert to one unit first, instead of "Nothing
   to copy yet".
10. Sum mode reads the same in calc and time mode: *Sum mode is now enabled: each number (duration)
    you enter is added to the total*, *Added 2 to the total*, *Total: 2*, *Final total: 2*.
11. Two-part messages use one style, a colon and no full stop: *Undo is turned off: enter
    "undolimit 50" to turn it on*, *Unknown unit "qqqq": did you mean ...?*, *There are no saved
    variables called "x" (nothing has been saved yet)*.
12. A fuse rating that doesn't exist lists the ones that do as plain text: *they come in 2 A, 3 A, ...*.
13. A negative fuse reading says the numbers can't be negative.
14. The status bar has no colons: `2 undo steps`, `last result 1.524 m`, `mini fuses`.

## Modes

- `modes` works the same as `mode`, listing the modes.
- `conv` is short for `convert` (`conv`, `mode conv`, `help conv`). The list of modes shows it.
- The intro no longer says how to get help twice: time, convert and fuses mode's own lines repeated
  the `"help" for help` of the line above.

# 2.4.1

Fixes from a full audit of 2.4. Every one has a regression test in `tests/test_audit_2_4_1.py`.

## Wrong results

- **`undo` could leave pi, e and tau at a lower precision.** After `prec 50` and `pi`, undoing back
  past that `pi` restored the 16-digit pi calc starts with, and it stayed at 16 digits from then
  on, at any precision. Undo now brings calc's own constants up to date (a `pi = 3` of your own is
  left alone).
- **`places` showed numbers below 0.000001 in exponent form.** At `places 2`, 0.000001 showed as
  `0.00` but 0.0000001 as `1.00E-7`. Small numbers are now rounded like any other; only numbers too
  long to write out at the precision (`1.27E+30`) keep the exponent.
- **`as fraction` could say "off by 0".** The difference went through a float, which can't hold
  anything below about 1E-308. It's now worked out exactly.
- **`in h:mm` rounded half a minute to the even minute** (7:30:30 showed as 7:30). It now rounds it
  up (7:31), as `places` does.
- **`copy raw` in calc mode tidied numbers at the default precision rather than the precision
  setting**, so at `prec 50`, `1e40` was shown written out but copied as `1E+40`.

## Hangs and crashes

- **`bits()`, `field()`, `setfield()`, `bswap16/32/64()`, `signed()` and `unsigned()` hung on
  huge numbers**: `bits(1e9999999999)` tried to build a ten-billion-digit int. They now refuse
  numbers over 100,000 digits at once, as the rest of calc mode does.
- **The live preview could build enormous values while you typed**: `[0] * 10**9` (and every step
  on the way to it, as you typed the digits) built the list, and `'a' * 10**9` a gigabyte of text.
  The preview now refuses repetitions and results of more than 10,000 items, and cuts a preview
  longer than 200 characters with "…".
- **`comb()` and `perm()` of numbers too large for a float** skipped the size check and could work
  for a long time on a result that was then refused. The size is now estimated another way there.
- **Ints over 4,300 digits** (with `decimal off`) made `save` fail with Python's "Exceeds the limit"
  error, as did `as fraction` of one and the `width` setting's note about one. Saved ints are now
  written and read without that limit.

## Smaller fixes

- Pressing Enter at an "are you sure?" question (`saves clear`) left the question open, so a `y`
  typed much later still deleted everything. Enter now cancels, and the question says that
  anything else cancels too.
- Imports could bind the names calc reserves: after `import fractions as fraction`, `5 in fraction`
  was silently a display request. `fraction`, `sum`, `mod` and calc's internal names are now
  refused as import names. (Command words are still allowed: `import time` works, and
  `time.time()` with it.)
- `info 5/16` and `age 3/4/90` didn't show the guesses they made ("5/16 read as 5/16/2026",
  "90 read as 1990"). They do now.
- After `reset`, switching to convert mode still carried the cleared result into the new prompt.
- In fuses mode, the preview of a fuse type on its own said "Fuse type is now mini" before it was;
  and for a reading with a new fuse type it showed that line instead of the current.
- A repeated line wasn't an undo step in time and fuses mode (they compared results by value), so
  `undo` then named the line before it. Every mode now treats each line as its own step, as calc
  mode does. Showing the last result again (`as fraction` on its own) is never a step.
- `save con` (or nul, prn, aux, com1-9, lpt1-9) would have written to a Windows device instead of a
  file. Those names are refused.
- `vars clear` and `saves clear` now accept `Clear` and `CLEAR` too.

## Clearer messages

- A command that takes nothing after it but was given something (`undo 5`, `reset all`) is read as
  Python, which gives a bare SyntaxError; a hint under it now says why.
- `now - 5pm` and `5pm - now` now suggest `until 5pm` and `since 5pm`.

## Code

- One whole-number check and one size limit (`calc/numbers.py`), used by the display, the math
  library and the bit helpers, instead of three near-copies.
- Sum mode's `list` and the plural helper are shared between calc and time mode.
- Undo snapshots: the base class compares them by identity for every mode, so convert mode's own
  comparison went; restoring one no longer rebuilds the running total, which made restoring
  itself look like a change; the `# type: ignore` comments on the restores are gone.
- Calc mode's `engine.py` (1,100 lines) is split the way time mode's was: `rewrite.py` turns the
  input into Python, `compiler.py` compiles it and routes operators and calls through the helpers,
  `preview.py` is the live preview, and `engine.py` (500 lines) runs a line and keeps the state.
  The three places that closed unclosed brackets now share one function.
- Removed the unused `display.round_for_display`.
- `parse_number` read "1.5/2" as 1/2 and "1/2/3" as 1 (no input reached it that way, but it's a
  shared helper); both are now right or an error.
- Stale docstrings fixed (the package's list of modes, the operator helpers' names).

## Tests

- 1,761 tests (from 1,683).
- Every test now runs with `%APPDATA%` pointed at an empty temporary folder, so no test can touch
  your real saved settings, variables or history.
- Test IDs no longer include memory addresses, so the suite also runs in parallel (pytest-xdist).

# 2.4

Every item approved from the 2.3 improvement list, by its number there.

## In every mode

- **#6/#17 `places N`**: every number is shown with exactly N decimals (`3` shows as `3.00`),
  rounded half-up (`2.675` shows as `2.68`). Only the display is rounded: `ans`, variables and
  `copy raw` keep full precision, and the clipboard gets what's shown. Very large and small
  numbers keep their exponent form (`1.23E+40`). `places off` goes back. Saved.
- **#12/#45 `as fraction [N]`** (or `in fraction`): the exact fraction if one with a denominator up
  to 1,000 matches, otherwise the nearest, marked ≈ with how far off it is (`pi as fraction` is
  ≈355/113, off by 2.7E-7). With N, the nearest multiple of 1/N, reduced
  (`175 cm to ft in as fraction 16` is ≈5 ft 8 7/8 in). Calc mode shows improper fractions
  (`5/2`), which paste back as Python; convert and time mode show mixed numbers (`2 1/2`).
- **New: `as hex [N]`, `as bin [N]` (or `binary`) and `as dec`** show one result another way without
  changing the `format` setting. N zero-pads. Whole numbers only. On its own, any of these (and
  `as fraction`) shows the last result again.
- **#20 `width 8|16|32|64|off`**: negative whole numbers in hex and binary show as the bit pattern a
  register of that width holds (`-10 as hex` at width 32 is `0xFFFFFFF6`), padded to the full
  width unless a padding is given; a number that doesn't fit is shown as usual, with a note.
  Saved.
- **#22 `undo`** takes back the last line that changed something, and says which line it was: a
  result, a variable, a sum entry, `reset`, `vars clear`, `del`, `load`, an import, a fuse type.
  Each mode keeps its own steps. `undolimit N` (default 50; 0 turns undo off) sets how many are
  kept; it's called `undolimit` rather than `undo` so that it can't be confused with the command.
  Settings aren't undone, and the steps aren't saved between sessions. A line that changes a
  list in place (`L.append(5)`) is undone as far as variables go, but the list's contents aren't
  restored.
- **#64 `copy raw`** copies the last result at full precision, with no grouping commas, rounding or
  ≈ (a list of numbers too); for a result that isn't a number it's the same as `copy`.
  **`copy formatted`** copies the whole result line as shown (`12:21 (12.35 hours)`).
- **#56 Live preview**: while you type, the line under the prompt shows what the line would give
  (`= 30:18 (30.3 hours)`). It's worked out on a background thread a moment after typing stops,
  so typing never waits, and a result that's out of date is dropped. Nothing it runs is kept.
  Calc mode only previews lines that can't do anything: no assignments or `:=`, and calls only to
  calc's own math and safe builtins, so `print(...)`, `random.random()`, `L.append(...)` and your
  own lambdas aren't previewed; `x = 2 + 3` previews 5 without assigning it. Above 1,000 digits
  of precision it previews only lines without function calls or fractional powers, because at
  that size one of those can take seconds, and Python can't do anything else (such as show what
  you type) while Decimal works. `preview on|off`, saved.
- **#57 Colouring**: each mode colours the line with its own tokenizer: numbers, your variables,
  names that aren't defined, strings and unmatched brackets in calc mode; times, dates, units
  and keywords in time mode; numbers, known and unknown units in convert mode; fuse types and
  numbers in fuses mode. Command words are coloured as commands.
- **#58 Status bar** under the preview: the mode, the undo steps available, and what's worth
  knowing: precision and any non-default display settings and sum mode (calc); today's date and
  time, the 24-hour clock and sum mode (time); the last result `to <unit>` would convert
  (convert); the fuse type (fuses); `preview off` if it is.
- **#59 History search**: Up and Down go through only the earlier lines that start with what's
  typed; Ctrl+R searches back for lines containing it. The menu that pops up as you type still
  takes Up and Down while it's open.
- **#62** Switching between calc and convert mode starts the new prompt with the last result's
  number at full precision, ready to edit or delete. Only for a single plain number, only
  between those two modes, and only at the interactive prompt.

## Calc mode

- **#10 `5!`** is factorial(5). `!` is a factorial only straight after a number, a name or a closing
  bracket, and never before `=`, so `5!=3` is still "not equal" and `{x!r}` in an f-string is
  untouched. It binds tighter than anything else: `2**3!` is 64, `-3!` is -6, `3!!` is 720.
  `100000!` is refused rather than hanging.
- **#20 Bits and bytes**: `bit(n)`, `bits(x)` (the set bits, highest first), `field(x, lo, hi)`,
  `setfield(x, lo, hi, v)`, `bswap16/32/64(x)`, `signed(x, bits)` and `unsigned(x, bits)`. Values
  that don't fit are errors that say so.
- **#21 Variables**: `vars` lists them (lambdas by their source, imports as their import lines),
  `del x y` removes some, `vars clear` removes all but `ans` and `prev`. Setting a lambda now shows
  its source (`Set f to lambda n: n * 2`). `save NAME` writes them to
  `%APPDATA%\calc\vars\NAME.json` (numbers keep every digit; text, True/False/None, lists, tuples,
  sets, dictionaries, lambdas and imports are saved, and anything else is named as skipped);
  `load NAME` adds them back, saying which it replaced, and loads the rest when one entry fails;
  `saves` lists the saved sets; `delete NAME` deletes one; `saves clear` deletes them all, after
  asking. Nothing is saved or loaded unless you ask.
- **#23** In sum mode, `list` shows every entry with the running total after it, and `undo` takes
  back the last entry.

## Time mode

- **#1** Notes leave out zero parts: `0:30 read as 30 minutes`, `5:00 read as 5 hours`. (Also fixed:
  `0:01` showed as "1 minutes".)
- **#3** Mixed numbers and fractions: `1 1/2 hours`, `1/2 hour`, `half an hour`, `half hour`, and
  `1 hour 30` (a bare number after hours is minutes; after minutes, seconds). `1/2` on its own is
  still January 2.
- **#4 Ranges**: `9:30am to 5pm` is the time between (7:30). An end earlier than the start is the
  next day, with a note (`10pm to 6am` is 8:00). Ranges bind tighter than + and -, so
  `9am to 12:30pm + 1:15pm to 5:45pm` adds two shifts and `9:30am to 5pm - 0:30` takes off a
  lunch break. Dates and date-times work too (`5/16/26 to 6/1/26`). `to minutes` is still a
  conversion.
- **#5** After a conversion (`in hours`, `in 24h`), the last result stays the duration or time
  itself, so `+= 1:00` still works; `as fraction` on its own uses what was shown.
- **#28 `info [date]`**: weekday, day of the year, ISO week, quarter, days left in the year, leap
  year or not, and how far from today.
- **#29 `age DATE [on DATE]`**: years, months and days, total days, and the next birthday with its
  weekday. Someone born on February 29 has a February 28 birthday in other years.
- **#30 `until X` and `since X`**, X a date or a time of day; `days until 12/25`, `weeks since 1/1`,
  `workdays until 12/25`. They work inside expressions (`until 12/25 - 1 day`). A time of day that
  has passed is tomorrow's, with a note.
- **#31 `cal`**, `cal May`, `cal 5/2027`, `cal 2027`: a calendar starting on Sunday, with today
  highlighted when it's shown. A year is three months across.
- **#36 Sum mode**: `sum` adds up durations (`7:41`) and ranges (`9:30am to 5PM`) as they're
  entered, showing the running total in h:mm and hours; times of day and dates on their own are
  refused. `list` and `undo` work as in calc mode.
- **#39 `clock 12|24`** (saved) shows times of day on a 24-hour clock; `in 24h` and `in 12h` still
  work for one result. **`in iso`** (or `as iso`) shows a date as 2026-05-16 or 2026-05-16T09:30.
- **#40 `in h:mm`** and **`in h:mm:ss`** show a duration in that form only; a plain number is taken
  as hours, with a note (`7.75 in h:mm` is 7:45).
- **#8** The time engine (863 lines) is split into tokens.py, reader.py, parser.py, operations.py,
  context.py and engine.py, beside values.py and the new dates.py, each under 300 lines.

## Convert mode

- **#42 Eight new kinds of unit**: area, energy, power, pressure, data size, angle, frequency and
  force (69 units). Every factor is an exact definition (standard gravity 9.80665 m/s², the
  International Table BTU, the 2019 SI electronvolt, conventional mmHg, ...), except the radian,
  which uses π to 60 digits. kB, MB, GB are powers of 1,000 bytes; KiB, MiB, GiB powers of 1,024.
  Where case tells units apart (MB megabytes and Mb megabits, mW and MW, cal and Cal), the exact
  case wins, and a spelling that could be either (`mb`, `kb`, `mw`, `KN`) is an error naming each.
  `'` and `"` stay feet and inches, so arcminutes and arcseconds are spelled out; `°` alone is
  degrees of angle.

## Housekeeping

- **#70** One number formatter (display.py) and one number reader (numbers.py), used by every
  mode, and shared mode hooks for undo, the preview, colouring and the status bar.
- **#7** pyproject.toml names all four modes; the version is 2.4.0.
- **#69** Nine property tests on random inputs (hypothesis): dates and times plus and minus a
  duration, ranges against subtraction, calendar differences adding back, workdays counted back,
  h:mm read back, unit conversions there and back, places against Decimal's own half-up rounding,
  and `as fraction N` never further off than half of 1/N.
- Help for every mode, the README and this file cover the new commands and settings; every new
  help example is checked by the tests.

## Behaviour that changed on purpose

- New command words, which can't be variable names any more: `vars`, `del`, `save`, `load`,
  `saves`, `delete`, `undo`, `list`, `places`, `width`, `preview`, `undolimit`, and `clock` (a
  setting, so a command in every mode). `info`, `age` and `cal` are commands only in time mode.
  Only the bare word is a command: `list(range(3))` and `vars()` are still Python.
- `fraction` is a reserved name in calc mode, since `x in fraction` is a display request.
- A line ending in `in` or `as` followed by `fraction`, `hex`, `bin`, `binary`, `dec` or `decimal`
  is a display request, not Python's `in`.
- In time mode, `1 1/2 h` is an hour and a half (it was an error), and `1/2 hour` is half an
  hour. One test changed with it.
- New units make some spellings that worked ambiguous: `KN` (knots, before) could now be kN, so
  it's an error that names both; type `kn` or `kN`. The tests that checked every spelling in
  capitals now skip those, and the test of `units` and of Tab completion list the new kinds.

## Tests

- 1,683 tests on Python 3.15.2 (1,193 in 2.3): ruff, ruff format and mypy (strict) are clean.

# 2.3

## Time mode (new)

Enter `time` to switch to it. It works with times of day, durations and dates (month/day/year):

- `9:30am + 5 hours 45 minutes` is 3:15pm; `9:30 am - 5:45` is 3:45am; `10pm + 9:15` is
  7:15am (next day).
- `7:30 + 4:51 + 8:56 + 9:01` is 30:18 (30.3 hours); `... in hours` gives just the decimal, and
  `+= 9:01` keeps adding to the last result.
- `5/16/26 - 1/20/26` is 116 days (16 weeks 4 days; 3 months 26 days).
- Calendar months (`1/31/26 + 1 month` is 2/28), workdays (`+ 10 workdays`, `in workdays`),
  `3 days ago`, `90 days from 5/16/26`, `2 weeks before 12/25`, `now`, `today`, `tomorrow`,
  month names (`May 16, 2026`), ISO dates (`2026-05-16`), `in 24h`.
- Every guess that could change the answer is noted under it: a bare `5:45` read as hours and
  minutes when it meets a time of day or a unit, `9:30` read as am after a date, `5/16` read as
  this year, `70` read as 1970, a month-end date moved back. Where a guess can't change the
  answer (adding up a column of h:mm values), nothing is said.
- Time mode is separate from calc mode because `5/16/26` is already division there. Calc mode
  now says so when a line looks like dates, and points to time mode when a time of day causes an
  error.

## Convert mode

- Several amounts of one kind are added: `5 ft 9 in to cm` (175.26), `5'9" to in` (69),
  `5 hrs 45 min to seconds` (20700), `1 1/2 cups to mL`.
- Several target units split the result: `175 cm to ft in`, `20700 s to h min`.

## Fixes

- **Pasted results could start with an invisible U+FEFF** ("invalid non-printable character"
  when pasted back). 2.2 sent clipboard text to clip.exe as UTF-16 with a byte-order mark, which
  clip.exe kept. The clipboard is now set through the Windows API directly (no clip.exe), and
  every line typed or pasted has invisible characters removed (byte-order marks, zero-width
  spaces; no-break spaces become spaces), whatever copied them.
- mypy now checks the code as it runs on Windows.

## Tests

- 1,193 tests on Python 3.15.2, including every example in this list and in time mode's help.

# 2.2

Fixes for every finding in the 2.1 code audit (4 high, 7 medium, 12 low, 8 standards). The
finding IDs (H1, M2, ...) are the audit's.

**calc now requires Python 3.15**, and is written for it alone: `type` aliases, generic
functions with `[T]` type parameters, unquoted forward references, and f-string fields that reuse
the string's own quotes. ruff and mypy target 3.15. Workarounds for older versions are gone.

## Calc mode: Python's answers, exactly

- **Floor division and modulo follow Python (H1).** Decimal's own `//` and `%` truncate toward
  zero, so `-7 // 2` was -3 and `-7 % 2` was -1. Now they're -4 and 1, as with ints and floats,
  for `//`, `%`, `mod`, `//=`, `%=` and `divmod()`. Whole numbers are divided exactly at any size
  (`10**30 // 3` no longer needs floats), and so are other quotients too long for the precision
  (`-1e40 // 0.25`).
- **`round()` is exact (H2).** `round(2.675, 2)` is 2.68 (a float gives 2.67), ties go to the
  even digit as in Python, and `round(x, 20)` keeps 20 digits.
- **The float fallback no longer re-runs the line (H3).** Instead of evaluating the whole line a
  second time with floats, only the one operation or call that Decimal can't do is redone:
  - `random.random() * 5` multiplies with floats; everything else on the line stays Decimal.
  - A call that refuses Decimals (`Fraction(1, 3)`, `random.randint(1, 6)`) is called once more
    with them as ints or floats. Only that call repeats, and the note appears only if a Decimal
    had to become a float. Functions you defined at the prompt aren't retried.
  - Decimal mixed with a Fraction becomes an exact Fraction, with no note.
  - So `print("hi") or random.random() * 2` prints once, and walrus values match the result.
  - The common causes are gone altogether: Decimals now work as list indexes and slice bounds,
    as repetition counts (`'ab' * 3`, `[0] * 3`) and in `round`, `divmod` and `pow(b, e, mod)`.
  - The note now reads "(Decimal arithmetic couldn't do part of this, so floats were used there)".
- **Nothing hangs on huge numbers (M1).** `floor`, `ceil`, `trunc` and `round` of `1e9999999999`
  are instant. `1 << 10**7`, `factorial(200000)`, `comb`/`perm` of huge numbers, `int(1e9999999999)`
  and int powers in float mode are refused with a clear error. Integer results may have up to
  100,000 digits (about 0.2 s to convert).
- **`e` is fast (M2):** computed by binary splitting like pi, so 50,000 digits take 0.1 s
  (they took about 2 minutes), and only `e` itself or `math.e` triggers it, not `obj.e`. The
  maximum precision is now 100,000 digits.
- **Constants follow precision changes (M7).** A function that uses `pi`, defined before
  `prec 50`, now gets 50-digit pi too.
- **`sum` and `mod` stay valid Python (M6).** `map(sum, rows)`, `sorted(rows, key=sum)` and
  `pow(2, 10, mod=3)` work. `sum` is now the running total *and* callable as the builtin, and
  `mod` is only modulo between two operands.
- **Two-argument lambdas (M5):** `f = lambda x, y: x + y` works. A comma outside brackets is
  still refused (so `1,000` can't silently become a tuple), now with a hint that fits: to turn on
  `commas`, fix a grouping, or put a tuple in brackets. The help explains the rule.
- **Commas on after a keyword (M4):** `1000 in [1,000, 2,000]` is True (the list used to be
  `[1, 0, 2, 0]`).
- **`log(0)` raises `ValueError` as `math.log` does (L3)**, instead of returning -Infinity; so do
  `log10`, `log2` and a zero base.
- **f-strings use Decimals (L4):** `f"{0.1 + 0.2}"` is 0.3, `f'{255:x}'` works, and `{x=}` shows
  the expression as typed.
- **Names in any script (L5):** `π = 3`, `é1 = 2`. Names are stored as Python reads them, so
  `ﬁ` and `fi` are the same name.
- **Long integers in float mode (L6):** a 4,400-digit integer is that integer, not `inf`.
- **Sum mode refuses `+= 5` (L7)**, which added `ans + 5` to the total.
- **Command words can't be variables (L8),** since `debug` on its own would show the setting,
  and commands are now case-sensitive like Python's names, so `Decimal` is the class. `HELP`
  gets a hint that commands are lowercase.
- **`10%-3` versus `10 % -3` (L9)** is documented, with both in the help's tested examples,
  rather than changed: changing it would break `3%+1`, the percentage example.
- **A list containing itself (L2)** displays as `[1, [...]]`, and `RecursionError` and
  `MemoryError` are one-line errors instead of 1,000-frame tracebacks.
- **Tab completion does a fixed amount of work (L12):** values are described by type and size
  (`list[3000000]`), and an object's own `__dir__` isn't run.

## Other modes

- **Fuses (L1):** past a fuse's rated voltage drop the heating model levels off (a 10 A glass
  fuse could never read above 12.9 A), so an overload now shows a range: from the rating up to
  what the hot resistance alone gives. For fuses with no published drop, the note says the real
  current is probably lower than the estimate.
- **Convert (L10):** short unit symbols are case-sensitive, as in SI (`Mm` is an error with a
  "did you mean mm" hint, while `KM`, `km` and `Feet` still work). Grouping commas must be in
  threes (`1,2,3 km` was 123 km), and numbers too long for `int()` are converted correctly.

## Start-up, clipboard and security

- **A bad saved setting can't stop the app starting (H4).** `{"format": ""}` raised IndexError
  before the prompt appeared. Every saved value is now treated as untrusted: anything wrong with
  it is a warning and the default is kept, and a file of deeply nested brackets counts as
  damaged.
- **Non-ASCII results copy correctly (M3):** the text goes to clip.exe as UTF-16, so `Ω` and `µ`
  arrive intact instead of raising an error.
- **Nothing can be planted in the start-up folder (L11):** clip.exe is run from System32 by its
  full path, and `python -m calc` no longer imports modules from the current folder (a
  `statistics.py` there used to shadow the real one).
- The README now says plainly that the calc prompt runs pasted text as Python (S8).

## Code and tooling

- **ruff now checks a real rule set (S1)** (the old configuration ran almost none), and every
  finding is fixed: long lines, blind `except`s explained, the `input` parameter renamed.
- Runtime checks no longer rely on `assert` (S2).
- `pyproject.toml` has a `[build-system]` table, and `calc --test` explains where the tests are
  when it's run from an installed copy (S3).
- Documentation drift fixed, including the engine's isolation claim (S4).
- `format_number` is split by display format (S5).
- `cls` clears the screen with escape codes instead of starting a shell (S6).
- The history file is trimmed to its last 10,000 entries at start-up; dead code removed (S7).

## Tests

- 1,011 tests, passing on Python 3.15.2; `ruff check`, `ruff format --check` and `mypy --strict`
  pass.
- New: a regression test for every finding, and three cross-checks:
  - Decimal mode against float mode, over a corpus of expressions valid in both;
  - Decimal mode against exact Fractions (`//`, `%`, `round`);
  - a hypothesis property test of arithmetic on random operands (skipped without hypothesis).
- A pasted sum of 15,000 numbers works; Python's compiler gives up somewhere below 20,000, and
  that is reported in one line.

# 2.1

## New

- **Saved settings.** Every setting is saved as soon as it changes, in
  `%APPDATA%\calc\settings.json`, and loaded at start-up. The file stores the same text you'd
  type ("prec": "50", "format": "hex 8"), so it's easy to read and edit, and loading goes through
  the same validation as the commands. A damaged file or bad value is reported and skipped.
  `settings reset` puts every setting back to its default.
- **`format eng`**: results with SI prefixes, e.g. 4.7k or 220n. Micro is shown as "u", so a
  copied result can be typed straight back in.
- **Sum mode copies the running total** instead of the number just entered. Ctrl+C after sum
  mode ends copies the final sum.
- **Convert mode** (`convert`) handles length, mass, volume, time, speed and temperature, e.g.
  `5 km to mi` or `72 F to C`.
  - Every factor is an exact definition, worked in exact fractions, so the only rounding is to
    the precision setting at the end.
  - `5 km` on its own shows the value in the common units of its kind.
  - `to ft` converts the last result again.
  - `units` lists every unit, and a misspelt unit gets "did you mean".
- **Hex and binary literals**: `0xFF`, `0b1010`, with underscores as in Python. Octal isn't
  supported. Bitwise operators (`& | ^ << >> ~`) now work on whole Decimals, which have no
  bitwise operators of their own.
- **Augmented assignment.** `x += 5`, `x *= 3`, etc. update a variable; with no name, `-= 5`
  updates the last result.
  - **This replaces the old leading-operator continuation**, so `-5+6` is 1 and `-5` is -5.
  - A line starting with `*`, `/`, `mod` etc. now explains what to type instead, e.g. "use
    "*= 3"".
- **Whole-line float fallback.** If Decimal arithmetic can't do something (a TypeError or an
  invalid operation), the line is evaluated again with plain ints and floats, and a dim note
  says so; `debug on` adds the reason.
  - This covers things like `random.random() * 5` and `Fraction(1, 3)`, and `10**30 // 3`,
    which comes out exact with ints.
  - If the retry fails too, you see the original error.
  - In float mode, Decimals left over from before `decimal off` are converted quietly.
- **History, Tab completion and option menus** (prompt_toolkit):
  - The history is kept between sessions in `%APPDATA%\calc\history.txt`.
  - Tab completes names, commands, attributes (`math.fa`), units and fuse ratings.
  - Wherever the choices form a short list, a menu opens by itself: after a setting (`format `),
    `help `, `mode `, `settings `, a fuse type, a number in convert mode, or `to `. Up/Down
    puts the highlighted option into the line; Enter runs it.
  - Ctrl+Z and Ctrl+W leave immediately.
  - Without a console (piped input) or without prompt_toolkit, plain `input()` is used.

## Fuse data

- **Where the old figures came from.** Power Probe's chart is the reciprocal of manufacturers'
  *typical cold resistance*: Littelfuse for blade fuses, Bussmann AGC for glass. The 40 A glass
  oddity is in Bussmann's own datasheet (1.9 mΩ against 1.4 mΩ for 35 A), so it stays, with a
  comment. The JCASE column matched no Littelfuse data, and its 80 A and 100 A ratings aren't
  Littelfuse parts.
- **What's new:**
  - Every figure now comes from the Littelfuse automotive catalog or Bussmann's AGC datasheet,
    with both the cold resistance and the voltage drop at rated current.
  - JCASE uses Littelfuse's table (20-60 A).
  - New types: `lpmini`, `micro3`, `lpjcase`.
  - Glass gains the other AGC ratings from 1 to 40 A.
  - MAXI colours are corrected: 25 A grey and 35 A brown.
  - Aliases: `ato`, `atm`, `micro`, `apx`, `agc`, ...
- **A self-heating model.** A fuse's resistance rises as it warms up, so cold resistance alone
  overstates large currents; a 100 mV drop on a 10 A ATO fuse reads 13 A on the old chart but
  is about 9.5 A. The estimate now matches the datasheet at both ends: the cold resistance at
  small currents, and the published voltage drop at the rated current. Readings above the
  rating are flagged.

## Bugs found and fixed in this round

- A Decimal with a huge exponent (`1e9999999999`) hung the calculator, unstoppably, whenever it
  was turned into an int. That happened in math functions, `hex()`, bitwise operators, the hex
  display, the float fallback and convert's number parser.
- Long expressions, such as a pasted sum of 1,000 numbers, hit Python's recursion limit while
  being rewritten. Expressions beyond Python's own compile limit now get a one-line message.
- `format eng 8` was accepted but the padding did nothing; it's now refused.
- A line that printed nothing still printed a blank separator line.
- Tab completion on an attribute could run a property's code; it now looks attributes up
  without running anything.
- If prompt_toolkit fails partway (an unusual console), the app switches to plain input instead
  of crashing.
- A settings file saved with a byte-order mark (older Notepad) would have been reported as
  damaged.
- Wording: "Display format is now default, without zero-padding" now says just "default".

## Tests

- 592 tests, passing on Python 3.13 and 3.14 (on 3.14 also with deprecation warnings treated as
  errors).
- New coverage includes:
  - every feature above, and every unit converting both ways exactly;
  - the fuse model meeting each datasheet's rated-current voltage drop;
  - keystroke-level tests of the option menu (`format ` + Down + Enter gives `format default`).
- Fuzzing: 48,000 random calc lines and 18,000 random lines in the other modes and the completer,
  with no unexpected exceptions and nothing slow.

# 2.0

## Bugs fixed

**Calc mode**

- Every numeric result printed a `Failed to format number using format "00"` warning:
  `'00'` isn't a valid format spec for `Decimal`.
- `format bin` / `format hex` never worked for Decimal results (the usual case), failed with
  `commas on`, and never showed the `0b` / `0x` prefix the help promised.
- Metric suffixes: only `k`, `m` and `M` could be typed. `G`, `T`, `u`, `n`, `p`, etc. were
  rejected by the tokenizer, whose suffix letters were hard-coded to the financial set.
- Financial suffixes: `K`, `M` and `B` were rejected. The case-insensitive lookup flipped the
  case twice, ending up back where it started.
- In float mode (`decimal off`), suffixes were applied with `**` instead of multiplication
  (`5k` gave 125), math functions still returned Decimals (so `sqrt(2)*1.5` raised `TypeError`),
  and sum mode silently ignored every result.
- A bare `sum` in an expression raised `NameError: name 'config' is not defined`.
- Booleans were displayed as `1` / `0`.
- Lists, tuples and dicts displayed as `[Decimal('1'), Decimal('2')]`.
- `-0` was displayed for negative zero.
- Numbers bigger than the precision were shown with fake trailing zeros: `2**100` showed
  `1267650600228229401496703205000`, where the real last digits are `376`. These now keep their
  exponent (`1.267650600228229401496703205E+30`); exact integers like `factorial(30)` are still
  written out in full.
- `pi`, `e` and `tau` had only 16 digits regardless of precision; now they're computed to the
  current precision when used.
- `log(1000, 10)` gave `2.9999999999999996`. Logs with a base, and `log2`, are now computed at
  full precision.
- `floor`, `ceil` and `trunc` went through float, so `floor(Decimal("12345678901234567890.5"))`
  gave `...7168`.
- `hex(255)`, `bin`, `chr`, `range(10)` and `format(255, 'x')` raised `TypeError` because
  Decimals aren't ints.
- A lambda containing a number gave silently wrong answers: `f = lambda x: x*2` then `f(4)` gave
  **16**. Literals were temporary names (`__var_0__`, ...) reused by every line, so the lambda's
  `2` became whatever the line calling it happened to put in `__var_0__`. Literals are now
  written inline as exact constructor calls.
- Assignments went into the module's own globals, so `_config = 5` replaced the real config and
  broke the calculator. User variables now live in a namespace of their own.
- `import math` replaced the Decimal-aware math with the real one (after which `math.sqrt(9)+1`
  raised `TypeError`); `from math import sqrt` imported the float version.
- `import os.path` bound the unusable name `os.path`; `from package import submodule` failed for
  submodules that weren't imported yet; a comment after an import was a parse error. Imports are
  now parsed with `ast`, and nothing is bound unless the whole statement succeeds.
- `5.` (a trailing point, valid Python) was a syntax error; `x.5` gave a confusing `NameError`.
- `debug maybe` (or any invalid on/off value) was silently treated as a question.
- `format foo` reported `Invalid display format "foo 0"`; `format bin -1` said the number "must
  be greater than 0".
- Decimal errors read `[<class 'decimal.DivisionByZero'>]`; syntax errors ended with
  `(<string>, line 1)`.

**Fuses mode**

- `help` and `cls` didn't work (`help` reported "You must select a fuse type").
- Results weren't copied to the clipboard.
- Trailing text was ignored: `10 5 garbage` was accepted.
- Ratings displayed as `10.0 A`; the type was re-announced on every reading.
- `Fuse._color_text()` was never used; ratings are now shown in their fuse colours.

**Everywhere**

- Ctrl+C at the prompt always copied `None`: `__main__` imported `ans` once at start-up.
- The test suite couldn't run at all (relative imports beyond the top-level package, `_calc_eval`
  called with a string instead of `UserInput`, a two-value unpack of a one-value return, and sum
  mode "enabled" through a nonsense globals key). `python -m calc --test` failed the same way.

## Possible data problem

The 40 A glass fuse's figure looked wrong. (Resolved in 2.1: see above.)

## Architecture

- **Modes are plug-ins.** `Mode` (in `modes/base.py`) is the interface; `MODES` is the registry.
  The app handles help, settings, copying, `cls`, errors and mode switching for every mode.
- **Settings are declared once.** `Settings` holds the values; `SETTINGS` describes their
  commands. Every setting works in every mode, and `settings`, `help` and the start-up line are
  generated from the same entries, so they can't go out of date.
- **Calc mode evaluates in its own namespace.** That made the leading underscores on module-level
  names unnecessary (they existed to keep helpers out of the user's way when everything shared
  one namespace), so cross-module names are now ordinary public names.
- **Decimal precision is a setting**, applied through a local decimal context for each
  evaluation instead of by changing the global context.
- **The tokenizer is a pure function**: commas and suffix letters are passed in rather than read
  from global config.
- **Output styling is in one place** (`style.py`). Values are yellow, names green, things to type
  cyan, modules blue, and errors have a red label. State messages read "X is currently Y" /
  "X is now Y".
- **The help text's examples are data**, and the tests check that every one is true.

## New commands

Most of these came out of making things work across all modes:
`settings` (aliased as `config`), `mode` with no argument (lists modes), `help <topic>`, `copy`
(same as Ctrl+C), `reset` (calc: forget variables), plus `quit` and `clear` as aliases. The
prompt now shows `sum >>>` in sum mode and the selected fuse type in fuses mode.

## Tests

374 pytest tests: every original case, a regression test for each bug listed here, and checks
for every help example. `ruff check` and `mypy --strict` pass.
