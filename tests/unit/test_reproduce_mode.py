# SPDX-License-Identifier: GPL-3.0-or-later
"""#3429: reproduce mode logs at DEBUG for a fixed time and always reverts."""

import logging

import pytest

from cps import logger


@pytest.fixture(autouse=True)
def restored_logging():
    root_handlers, root_level = logging.root.handlers[:], logging.root.level
    package_level = logging.getLogger("cps").level
    requested = logger._requested
    logging.root.handlers = []
    logger.setup(logger.LOG_TO_STDOUT, logging.INFO)
    yield
    logger.stop_reproduce()
    logger._requested = requested
    logging.root.handlers = root_handlers
    logging.root.setLevel(root_level)
    logging.getLogger("cps").setLevel(package_level)


def _level():
    return logging.getLogger("cps").level


@pytest.mark.unit
def test_start_and_stop():
    assert logger.start_reproduce() and _level() == logging.DEBUG
    assert logging.root.level == logging.INFO
    status = logger.reproduce_status()
    assert status["active"] and status["ends_at_utc"] and not status["available"]
    logger.stop_reproduce()
    assert _level() == logging.INFO
    assert logger.reproduce_status()["ended_by"] == "admin"


@pytest.mark.unit
def test_settings_reload_keeps_it_on_and_the_new_level_is_restored():
    logger.start_reproduce()
    logger.setup(logger.LOG_TO_STDOUT, logging.ERROR)  # what config.load() does
    assert _level() == logging.DEBUG
    logger.stop_reproduce()
    assert _level() == logging.ERROR and logging.root.level == logging.ERROR


@pytest.mark.unit
def test_starting_again_does_not_extend():
    logger.start_reproduce()
    deadline, ends = logger._reproduce_deadline, logger.reproduce_status()["ends_at_utc"]
    assert logger.start_reproduce()
    assert (logger._reproduce_deadline, logger.reproduce_status()["ends_at_utc"]) == (deadline, ends)


@pytest.mark.unit
@pytest.mark.parametrize("trigger", ["status", "reload"])
def test_expiry_without_the_timer(monkeypatch, trigger):
    logger.start_reproduce()
    later = logger._reproduce_deadline + 1
    monkeypatch.setattr(logger.time, "monotonic", lambda: later)
    if trigger == "status":
        logger.reproduce_status()
    else:
        logger.setup(logger.LOG_TO_STDOUT, logging.INFO)
    assert _level() == logging.INFO
    assert logger.reproduce_status()["ended_by"] == "timer"


@pytest.mark.unit
def test_timer_ends_it_and_a_stale_timer_does_not(monkeypatch):
    monkeypatch.setattr(logger, "REPRODUCE_MINUTES", 0.002)
    logger.start_reproduce()
    logger._reproduce_timer.join(timeout=5)
    assert _level() == logging.INFO
    monkeypatch.setattr(logger, "REPRODUCE_MINUTES", 15)
    logger.start_reproduce()
    logger._expire_reproduce(-1.0)
    assert _level() == logging.DEBUG


@pytest.mark.unit
def test_not_offered_at_debug():
    logger.setup(logger.LOG_TO_STDOUT, logging.DEBUG)
    assert not logger.start_reproduce()
    assert not logger.reproduce_status()["available"]


@pytest.mark.unit
@pytest.mark.parametrize("how", ["stop", "reload"])
def test_end_line_is_written_before_an_error_level_returns(monkeypatch, how):
    lines = []

    class Keep(logging.Handler):
        def emit(self, record):
            lines.append(record.getMessage())

    package = logging.getLogger("cps")
    handler = Keep()
    package.addHandler(handler)
    try:
        logger.setup(logger.LOG_TO_STDOUT, logging.ERROR)
        logger.start_reproduce()
        if how == "stop":
            logger.stop_reproduce()
        else:
            later = logger._reproduce_deadline + 1
            monkeypatch.setattr(logger.time, "monotonic", lambda: later)
            logger.setup(logger.LOG_TO_STDOUT, logging.ERROR)
    finally:
        package.removeHandler(handler)
    assert any(line.startswith("Reproduce mode ended") for line in lines), lines
    assert _level() == logging.ERROR


@pytest.mark.unit
def test_timer_does_not_hold_up_a_shutdown():
    logger.start_reproduce()
    assert logger._reproduce_timer.daemon
