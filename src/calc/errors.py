"""Exceptions, and the one-line descriptions shown to the user when something goes wrong."""

import decimal


class CalcError(ValueError):
    """An error the calculator can explain in one line: bad input, a bad command argument, etc.

    Reported as "Error: <message>" rather than as a traceback, unless debug mode is on.
    """


# Errors caused by what the user typed rather than by a defect in this program. These get a
# one-line message; anything else gets a full traceback so that real bugs stay visible.
EXPECTED_ERRORS: tuple[type[BaseException], ...] = (
    ArithmeticError,  # ZeroDivisionError, OverflowError and every decimal signal
    AttributeError,
    ImportError,
    LookupError,  # IndexError and KeyError
    MemoryError,  # e.g. "[0] * 10**12"
    NameError,
    RecursionError,  # e.g. "f = lambda n: f(n - 1)", then "f(1)"
    SyntaxError,
    TypeError,
    ValueError,  # includes CalcError
)

# decimal's own messages are just a list of classes, e.g. "[<class 'decimal.DivisionByZero'>]", and
# its class names (DivisionByZero, InvalidOperation) mean nothing to someone who never imported
# decimal. Each is shown with the label Python gives the same mistake with plain numbers, so "1/0"
# reads the same with decimal on or off. Most specific first, because several of these are
# subclasses of InvalidOperation.
_DECIMAL_MESSAGES: tuple[tuple[type[ArithmeticError], str, str], ...] = (
    (decimal.DivisionUndefined, 'ZeroDivisionError', 'zero divided by zero is undefined'),
    (decimal.DivisionByZero, 'ZeroDivisionError', 'division by zero'),
    (
        decimal.DivisionImpossible,
        'ArithmeticError',
        'the integer part of the quotient has more digits than the current precision',
    ),
    (decimal.ConversionSyntax, 'ValueError', 'not a valid number'),
    (decimal.Overflow, 'OverflowError', 'the result is too large to represent'),
    (decimal.Underflow, 'ArithmeticError', 'the result is too small to represent'),
    (decimal.InvalidOperation, 'ArithmeticError', 'invalid operation (the result is undefined)'),
)


def describe_error(error: BaseException) -> tuple[str, str]:
    """Return a (label, message) pair for an error, e.g. ("NameError", "name 'x' is not defined")."""
    if isinstance(error, CalcError):
        return 'Error', str(error)
    label = type(error).__name__
    if isinstance(error, SyntaxError):
        # str(SyntaxError) appends "(<input>, line 1)", which means nothing for a one-line calculator
        return label, error.msg or 'invalid syntax'
    if isinstance(error, decimal.DecimalException):
        # The C decimal module raises the signal (InvalidOperation) with the conditions that caused
        # it, such as DivisionImpossible, listed in args[0]
        conditions = error.args[0] if error.args and isinstance(error.args[0], list) else []
        for signal, python_label, message in _DECIMAL_MESSAGES:
            if isinstance(error, signal) or any(isinstance(c, type) and issubclass(c, signal) for c in conditions):
                return python_label, message
        return 'ArithmeticError', str(error) or 'invalid operation'
    return label, str(error) or label
