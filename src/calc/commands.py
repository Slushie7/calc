"""Commands: words at the start of a line that the app handles instead of evaluating the line."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Self

type Handler = Callable[[str], None]  # receives the argument ('' when there is none)
type Options = Callable[[], Iterable[tuple[str, str]]]  # (value, description) pairs for the argument

# A command that takes an argument still gives way to an expression that merely starts with the
# command's name: "format(255, 'b')", "format = 5", "format [0]". ("+" and "-" are not here, so
# that "prec -5" is reported as a bad precision rather than as an unknown variable.)
_EXPRESSION_STARTS = tuple('=*/%<>!&|^@([.')


@dataclass(frozen=True)
class ParsedLine:
    text: str  # the line with surrounding whitespace removed
    head: str  # the first word, as typed (commands are matched case-sensitively, as names are)
    argument: str  # everything after the first word, as typed

    @classmethod
    def parse(cls, raw: str) -> Self:
        text = raw.strip()
        words = text.split(maxsplit=1)
        if not words:
            return cls('', '', '')
        return cls(text, words[0], words[1] if len(words) == 2 else '')


@dataclass(frozen=True)
class Command:
    names: tuple[str, ...]  # words that invoke it; the first is the one shown in help
    summary: str  # one line for help
    handler: Handler
    usage: str = ''  # argument syntax for help; empty means the command takes no argument
    options: Options | None = None  # what the argument can be, for the completion menu
    # which arguments make the line this command, when not every one does: "sum stats on" is the sum command, but
    # "sum + 5" is an expression (in calc mode, sum is the running total)
    takes: Callable[[str], bool] | None = None

    @property
    def name(self) -> str:
        return self.names[0]

    @property
    def signature(self) -> str:
        return f'{self.name} {self.usage}'.rstrip()

    @property
    def aliases(self) -> tuple[str, ...]:
        """Alternative names worth showing in help (unprintable shortcuts are left out)."""
        return tuple(alias for alias in self.names[1:] if alias.isprintable())


class CommandTable:
    """Looks up the command, if any, that a line of input invokes."""

    def __init__(self, commands: Iterable[Command] = ()) -> None:
        self._commands: list[Command] = []
        self._by_name: dict[str, Command] = {}
        for command in commands:
            self.add(command)

    def add(self, command: Command) -> None:
        for word in command.names:
            if word in self._by_name:
                raise ValueError(f'Command name "{word}" is defined twice')
            self._by_name[word] = command
        self._commands.append(command)

    def get(self, word: str) -> Command | None:
        return self._by_name.get(word)

    def match(self, line: ParsedLine) -> Command | None:
        command = self._by_name.get(line.head)
        if command is None:
            return None
        if not line.argument:
            return command
        if command.takes is not None:
            return command if command.takes(line.argument) else None
        if command.usage and not line.argument.startswith(_EXPRESSION_STARTS):
            return command
        return None  # e.g. "sum + 5": an expression that starts with a command word

    def names(self) -> set[str]:
        return set(self._by_name)

    def __iter__(self) -> Iterator[Command]:
        return iter(self._commands)
