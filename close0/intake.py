"""Read untrusted source files. Bad input is quarantined and reported. It never stops a close."""

import csv
import io
from functools import lru_cache

from . import core


class SourceError(ValueError):
    """The file as a whole cannot be used."""


class Intake:
    """Every file, row or field we could not use, and what we did about it."""

    def __init__(self, parsed=None):
        self.issues = []
        # Parsed files shared by one run and its month-end replays. None keeps nothing.
        self.parsed = parsed

    def note(self, file, line, problem, effect):
        self.issues.append((file, line, problem, effect))

    def money(self, value, file, line, field):
        try:
            return core.money(value)
        except ValueError as e:
            self.note(file, line, f"{field}: {e}", "Amount treated as unknown")

    def day(self, value, file, line, field):
        try:
            return core.day(value)
        except ValueError as e:
            self.note(file, line, f"{field}: {e}", "Date treated as unknown")
            return ""

    def once(self, name, need, parse):
        """Parse a file one time per run, so every replay sees the same frozen content."""
        if self.parsed is None:
            return parse()
        key = name, tuple(need)
        if key not in self.parsed:
            try:
                self.parsed[key] = parse()
            except ValueError as e:
                self.parsed[key] = e
        if isinstance(self.parsed[key], ValueError):
            raise self.parsed[key]
        return self.parsed[key]

    def rows(self, root, pattern, need=(), unreadable=None, skip=None):
        """Yield (file, line, row). An unusable file is noted and skipped, as if it never arrived."""
        for path in sorted(root.glob(pattern)):
            name = path.relative_to(root).as_posix()
            if skip and skip in path.name.lower():
                continue
            try:
                fields, records = self.once(name, need, lambda path=path: sheet(path, need))
            except SourceError as e:
                self.note(name, 0, str(e), "File skipped. Affected orders stay open.")
                if unreadable is not None:
                    unreadable.add(core.file_day(name))
                continue
            for i, r in enumerate(records, 2):
                yield name, i, dict(zip(fields, r))


def decode(path):
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            raise SourceError("Unreadable text encoding") from None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


@lru_cache(None)
def plain(header):
    return " ".join(header.split()).casefold()


def sheet(path, need=()):
    """Return (header, rows). Accept other encodings, delimiters, header case and spacing."""
    text = decode(path)
    first = text.lstrip("\r\n").partition("\n")[0]
    if not first.strip():
        raise SourceError("Empty file")
    mark = "," if "," in first else next((d for d in ";\t|" if d in first), ",")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=mark)
    fields = next(r for r in reader if r)
    known = {plain(h): i for i, h in reversed(list(enumerate(fields)))}
    for column in need:
        if column in fields:
            continue
        if plain(column) not in known:
            raise SourceError("Missing column " + column)
        fields[known[plain(column)]] = column
    n = len(fields)
    try:
        return fields, [r if len(r) >= n else r + [""] * (n - len(r)) for r in reader if r]
    except csv.Error as e:
        raise SourceError("Unreadable CSV: " + str(e)) from None
