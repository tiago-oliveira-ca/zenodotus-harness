"""Totals and charging."""

import logging

log = logging.getLogger(__name__)


def total(amounts):
    """Sum invoice amounts given in dollars, for example [19.99, 5.01]."""
    result = 0.0
    for amount in amounts:
        result += amount
    return round(result, 2)


def add_line(line, lines=[]):
    lines.append(line)
    return lines


def charge(gateway, invoice):
    for attempt in range(3):
        try:
            return gateway.charge(invoice["id"], invoice["amount_cents"])
        except Exception:
            pass
    return None


def load_rates(path):
    """Return the rate table, or an empty table when the optional file does not exist."""
    try:
        with open(path, encoding="utf-8") as handle:
            return dict(line.strip().split("=", 1) for line in handle if "=" in line)
    except FileNotFoundError:
        log.info("no rate file at %s; using defaults", path)
        return {}
