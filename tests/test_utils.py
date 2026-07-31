"""Tests for medusa_runner.utils: duration and step-range parsing, logger setup."""

import logging

import pytest

from medusa_runner.utils import (
    parse_duration,
    parse_step_ranges,
    seconds_to_duration_str,
    setup_logger,
)


# ---------------------------------------------------------------------------
# parse_duration
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        ("1h", 3600.0),
        ("30m", 1800.0),
        ("45s", 45.0),
        ("1h30m", 5400.0),
        ("1h30m45s", 5445.0),
        ("2h15s", 7215.0),
        ("30m45s", 1845.0),
        ("0h", 0.0),
        ("0s", 0.0),
        ("1.5h", 5400.0),
        ("0.5m", 30.0),
        ("1h0.5m30s", 3660.0),
        ("  30m  ", 1800.0),  # surrounding whitespace is stripped
    ],
)
def test_parse_duration_valid(text, expected):
    assert parse_duration(text) == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        "",  # empty: regex matches but no groups captured
        "   ",
        "5",  # bare number: no unit suffix
        "abc",
        "1d",  # days are not supported
        "1m30h",  # units must be ordered h -> m -> s
        "45s30m",
        "1h30x",
        "-30m",  # negative durations are not supported
        ".5h",  # a leading digit is required
        "1 h 30 m",  # internal whitespace is not allowed
        None,  # coerced to "None"
    ],
)
def test_parse_duration_invalid(text):
    with pytest.raises(ValueError, match="Cannot parse duration"):
        parse_duration(text)


def test_parse_duration_bare_number_rejected():
    """A YAML `at: 90` (no unit) is a mistake, not 90 seconds — it must raise."""
    with pytest.raises(ValueError):
        parse_duration(90)


def test_parse_duration_zero_components_are_not_falsy():
    """'0h' must parse: the any(m.groups()) guard sees the string '0', not int 0."""
    assert parse_duration("0h") == 0.0
    assert parse_duration("0h0m0s") == 0.0


# ---------------------------------------------------------------------------
# parse_step_ranges
# ---------------------------------------------------------------------------
def test_single_steps():
    assert parse_step_ranges(["3"]) == {3}
    assert parse_step_ranges(["3", "7", "11"]) == {3, 7, 11}


def test_closed_range_inclusive():
    assert parse_step_ranges(["1:5"]) == {1, 2, 3, 4, 5}


def test_dash_and_colon_are_equivalent():
    assert parse_step_ranges(["1-5"]) == parse_step_ranges(["1:5"])
    assert parse_step_ranges(["30-36"]) == parse_step_ranges(["30:36"])


def test_single_element_range():
    assert parse_step_ranges(["4:4"]) == {4}


def test_open_end_uses_total():
    assert parse_step_ranges(["3:"], total=7) == {3, 4, 5, 6, 7}


def test_open_start_defaults_to_one():
    assert parse_step_ranges([":5"]) == {1, 2, 3, 4, 5}
    assert parse_step_ranges([":5"], total=0) == {1, 2, 3, 4, 5}


def test_fully_open_range_covers_everything():
    assert parse_step_ranges([":"], total=4) == {1, 2, 3, 4}


def test_open_end_without_total_raises():
    with pytest.raises(ValueError, match="total step count is not yet known"):
        parse_step_ranges(["3:"], total=0)


def test_fully_open_range_without_total_raises():
    with pytest.raises(ValueError, match="total step count is not yet known"):
        parse_step_ranges([":"], total=0)


def test_inverted_range_raises():
    with pytest.raises(ValueError, match="start must be <= end"):
        parse_step_ranges(["5:3"])
    with pytest.raises(ValueError, match="start must be <= end"):
        parse_step_ranges(["36-30"])


def test_open_end_inverted_against_total_raises():
    """'9:' with total=4 resolves to 9..4, which is inverted."""
    with pytest.raises(ValueError, match="start must be <= end"):
        parse_step_ranges(["9:"], total=4)


def test_mixed_forms_union_and_dedupe():
    assert parse_step_ranges(["1:3", "3", "7", "9-10"]) == {1, 2, 3, 7, 9, 10}


def test_empty_input_is_empty_set():
    assert parse_step_ranges([]) == set()


def test_non_numeric_raises_value_error():
    with pytest.raises(ValueError):
        parse_step_ranges(["abc"])
    with pytest.raises(ValueError):
        parse_step_ranges(["1:x"])


def test_leading_dash_is_treated_as_open_start():
    """
    Documented quirk: '-' is a range separator, so '-3' means ':3' (steps 1..3),
    not "step negative three". Pinned so a parser rewrite is a conscious change.
    """
    assert parse_step_ranges(["-3"]) == {1, 2, 3}


# ---------------------------------------------------------------------------
# seconds_to_duration_str
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "seconds,expected",
    [
        (0, "0s"),
        (45, "45s"),
        (60, "1m"),
        (90, "1m30s"),
        (1800, "30m"),
        (3600, "1h"),
        (5400, "1h30m"),
        (5445, "1h30m45s"),
        (7215, "2h15s"),
        (86400, "24h"),
    ],
)
def test_seconds_to_duration_str(seconds, expected):
    assert seconds_to_duration_str(seconds) == expected


def test_seconds_to_duration_str_truncates_fractions():
    assert seconds_to_duration_str(45.9) == "45s"
    assert seconds_to_duration_str(0.4) == "0s"


@pytest.mark.parametrize("seconds", [0, 1, 45, 59, 60, 61, 3599, 3600, 3661, 5445, 86399])
def test_round_trip_seconds_to_str_to_seconds(seconds):
    assert parse_duration(seconds_to_duration_str(seconds)) == float(seconds)


@pytest.mark.parametrize("text", ["0s", "45s", "1m", "1m30s", "30m", "1h", "1h30m", "1h30m45s", "2h15s"])
def test_round_trip_str_to_seconds_to_str(text):
    assert seconds_to_duration_str(parse_duration(text)) == text


# ---------------------------------------------------------------------------
# setup_logger
# ---------------------------------------------------------------------------
@pytest.fixture
def logger_name(request):
    """
    Hand out unique logger names and tear their handlers down afterwards.
    setup_logger works on the process-global logging registry, so without this
    one test's handlers (and open log files) would follow the suite around.
    """
    created = []

    def make(suffix: str = "") -> str:
        name = f"MedusaTest.{request.node.name}"
        if suffix:
            name += f".{suffix}"
        created.append(name)
        return name

    yield make
    for name in created:
        logger = logging.getLogger(name)
        for h in list(logger.handlers):
            logger.removeHandler(h)
            h.close()
        logging.Logger.manager.loggerDict.pop(name, None)


def handlers_by_type(logger, cls):
    return [h for h in logger.handlers if isinstance(h, cls)]


def test_attaches_one_stdout_and_one_file_handler(tmp_path, logger_name):
    logger = setup_logger("run.log", log_dir=tmp_path, name=logger_name())
    assert len(handlers_by_type(logger, logging.FileHandler)) == 1
    # FileHandler subclasses StreamHandler, so count the stdout one by exact type.
    assert len([h for h in logger.handlers if type(h) is logging.StreamHandler]) == 1
    logger.info("hello")
    assert "hello" in (tmp_path / "run.log").read_text()


def test_no_log_file_is_stdout_only(tmp_path, logger_name):
    logger = setup_logger(None, log_dir=tmp_path / "logs", name=logger_name())
    assert len(logger.handlers) == 1
    assert not (tmp_path / "logs").exists()  # dir isn't created when unused


def test_creates_nested_log_dir(tmp_path, logger_name):
    log_dir = tmp_path / "workdir" / "logs"
    setup_logger("run.log", log_dir=log_dir, name=logger_name())
    assert (log_dir / "run.log").exists()


def test_repeat_calls_do_not_accumulate_handlers(tmp_path, logger_name):
    """
    getLogger returns a process-global singleton: without a reset, a second
    ExperimentRunner in the same process would double every log line.
    """
    name = logger_name()
    setup_logger("run.log", log_dir=tmp_path, name=name)
    logger = setup_logger("run.log", log_dir=tmp_path, name=name)
    assert len(logger.handlers) == 2


def test_repeat_calls_emit_each_line_once(tmp_path, logger_name, capsys):
    name = logger_name()
    setup_logger("run.log", log_dir=tmp_path, name=name)
    logger = setup_logger("run.log", log_dir=tmp_path, name=name)
    logger.info("only once")
    assert capsys.readouterr().out.count("only once") == 1
    assert (tmp_path / "run.log").read_text().count("only once") == 1


def test_reconfiguring_detaches_previous_log_file(tmp_path, logger_name):
    """Each run gets its own file: the earlier run's log must not keep collecting."""
    name = logger_name()
    setup_logger("first.log", log_dir=tmp_path, name=name)
    logger = setup_logger("second.log", log_dir=tmp_path, name=name)
    logger.info("second run only")
    assert (tmp_path / "first.log").read_text() == ""
    assert "second run only" in (tmp_path / "second.log").read_text()


def test_detached_file_handler_is_closed(tmp_path, logger_name):
    """Stale handlers are closed, not just dropped — otherwise fds leak per run."""
    name = logger_name()
    stale = handlers_by_type(setup_logger("first.log", log_dir=tmp_path, name=name), logging.FileHandler)[0]
    stale_stream = stale.stream  # close() nulls the attribute, so hold the file object
    assert stale_stream is not None
    setup_logger("second.log", log_dir=tmp_path, name=name)
    assert stale_stream.closed


def test_distinct_names_get_isolated_loggers(tmp_path, logger_name):
    """Concurrent runners pass distinct names so they don't share one logger."""
    first = setup_logger("first.log", log_dir=tmp_path, name=logger_name("a"))
    second = setup_logger("second.log", log_dir=tmp_path, name=logger_name("b"))
    assert first is not second
    first.info("from first")
    second.info("from second")
    assert (tmp_path / "first.log").read_text().count("from first") == 1
    assert "from second" not in (tmp_path / "first.log").read_text()
    assert "from first" not in (tmp_path / "second.log").read_text()


def test_child_names_do_not_propagate_to_parent(tmp_path, logger_name):
    """
    Runner names are dotted ("MedusaYAML.<run>"), so a configured parent would
    otherwise see every child's records too.
    """
    parent = setup_logger("parent.log", log_dir=tmp_path, name=logger_name())
    child = setup_logger("child.log", log_dir=tmp_path, name=logger_name("child"))
    child.info("child message")
    assert "child message" not in (tmp_path / "parent.log").read_text()
    assert parent.propagate is False
