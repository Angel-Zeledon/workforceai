"""Connection-test failures map to a clear, client-safe reason (Q1 item 2).

The fakes below mimic each driver's exception shape (module, SQLSTATE,
error number) so no database driver needs to be installed.
"""

from __future__ import annotations

import socket

import pytest

from pycaret_server.datasources.connect_errors import (
    AUTH_FAILED,
    DATABASE_NOT_FOUND,
    HOST_UNREACHABLE,
    INVALID_CONFIG,
    MESSAGES,
    PERMISSION_DENIED,
    TIMEOUT,
    UNKNOWN,
    classify_connect_error,
    classify_text,
    code_for_message,
    scrubbed_detail,
)
from pycaret_server.datasources.sql_guard import InvalidNameError


def _exc(module: str, name: str = "OperationalError", *args, **attrs) -> BaseException:
    cls = type(name, (Exception,), {"__module__": module})
    exc = cls(*args)
    for k, v in attrs.items():
        setattr(exc, k, v)
    return exc


def _wrapped(orig: BaseException) -> BaseException:
    """What SQLAlchemy raises: a DBAPIError carrying the driver error as ``orig``."""
    from sqlalchemy.exc import OperationalError

    return OperationalError("SELECT 1", {}, orig)


@pytest.mark.parametrize(
    ("orig", "code"),
    [
        # psycopg: SQLSTATE
        (_exc("psycopg", "OperationalError", "boom", sqlstate="28P01"), AUTH_FAILED),
        (_exc("psycopg", "OperationalError", "boom", sqlstate="3D000"), DATABASE_NOT_FOUND),
        (_exc("psycopg", "OperationalError", "boom", sqlstate="42501"), PERMISSION_DENIED),
        (_exc("psycopg2", "OperationalError", "boom", pgcode="28000"), AUTH_FAILED),
        # pymysql: error numbers
        (_exc("pymysql.err", "OperationalError", 1045, "Access denied"), AUTH_FAILED),
        (_exc("pymysql.err", "OperationalError", 1049, "Unknown database"), DATABASE_NOT_FOUND),
        (_exc("pymysql.err", "OperationalError", 1044, "denied to database"), PERMISSION_DENIED),
        (
            _exc("pymysql.err", "OperationalError", 2003, "Can't connect ([Errno 111])"),
            HOST_UNREACHABLE,
        ),
        (_exc("pymysql.err", "OperationalError", 2003, "Can't connect (timed out)"), TIMEOUT),
        # pyodbc: SQLSTATE as args[0]
        (_exc("pyodbc", "InterfaceError", "28000", "[28000] Login failed"), AUTH_FAILED),
        (_exc("pyodbc", "OperationalError", "HYT00", "[HYT00] Login timeout expired"), TIMEOUT),
        (_exc("pyodbc", "OperationalError", "08001", "[08001] TCP Provider"), HOST_UNREACHABLE),
    ],
)
def test_structured_codes_through_sqlalchemy_wrapping(orig: BaseException, code: str) -> None:
    result = classify_connect_error(_wrapped(orig))
    assert result.code == code
    assert result.message == MESSAGES[code]


def test_oracle_codes() -> None:
    class _OraError:
        def __init__(self, full_code: str) -> None:
            self.full_code = full_code

    assert (
        classify_connect_error(
            _exc("oracledb.exceptions", "DatabaseError", _OraError("ORA-01017"))
        ).code
        == AUTH_FAILED
    )
    assert (
        classify_connect_error(
            _exc("oracledb.exceptions", "DatabaseError", _OraError("ORA-12514"))
        ).code
        == DATABASE_NOT_FOUND
    )
    # Text only (the code is in the message).
    assert classify_text("DatabaseError: ORA-12541: TNS:no listener") == HOST_UNREACHABLE


def test_snowflake_and_bigquery() -> None:
    assert (
        classify_connect_error(
            _exc("snowflake.connector.errors", "DatabaseError", "x", errno=390100)
        ).code
        == AUTH_FAILED
    )
    assert (
        classify_connect_error(_exc("google.api_core.exceptions", "Forbidden", "403 denied")).code
        == PERMISSION_DENIED
    )
    assert (
        classify_connect_error(_exc("google.auth.exceptions", "RefreshError", "invalid_grant")).code
        == AUTH_FAILED
    )
    assert (
        classify_connect_error(_exc("google.api_core.exceptions", "NotFound", "404 project")).code
        == DATABASE_NOT_FOUND
    )


def test_socket_level_errors_anywhere_in_the_chain() -> None:
    try:
        try:
            raise socket.gaierror(11001, "getaddrinfo failed")
        except OSError as inner:
            raise RuntimeError("connect failed") from inner
    except RuntimeError as outer:
        assert classify_connect_error(outer).code == HOST_UNREACHABLE
    assert classify_connect_error(ConnectionRefusedError(111, "refused")).code == HOST_UNREACHABLE
    assert classify_connect_error(TimeoutError("timed out")).code == TIMEOUT


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ('FATAL:  password authentication failed for user "bob"', AUTH_FAILED),
        ('FATAL:  database "sales" does not exist', DATABASE_NOT_FOUND),
        ('could not translate host name "db.corp" to address', HOST_UNREACHABLE),
        (
            'connection to server at "10.0.0.1", port 5432 failed: Connection refused',
            HOST_UNREACHABLE,
        ),
        ("connection timeout expired", TIMEOUT),
        ("something entirely different", UNKNOWN),
    ],
)
def test_text_fallback(text: str, code: str) -> None:
    assert classify_text(f"OperationalError: {text}") == code


def test_user_values_cannot_steer_the_text_fallback() -> None:
    # A database named "network" used to read as "could not reach the server";
    # a user named "timeout" must not turn a bad password into a timeout.
    missing_db = 'OperationalError: FATAL:  database "network" does not exist'
    assert classify_text(missing_db, ["network"]) == DATABASE_NOT_FOUND
    bad_pw = 'OperationalError: FATAL:  password authentication failed for user "timeout"'
    assert classify_text(bad_pw, ["timeout"]) == AUTH_FAILED
    # A host called "login-failed.example" that is unreachable.
    unreachable = 'OperationalError: could not translate host name "login-failed.example"'
    assert classify_text(unreachable, ["login-failed.example"]) == HOST_UNREACHABLE


def test_server_written_name_errors_keep_their_message() -> None:
    result = classify_connect_error(InvalidNameError("The port must be a number."))
    assert result.code == INVALID_CONFIG
    assert result.message == "The port must be a number."


def test_messages_never_echo_driver_text_and_round_trip_codes() -> None:
    secret_text = 'FATAL: password authentication failed for user "svc_admin" host=10.1.2.3'
    result = classify_connect_error(RuntimeError(secret_text))
    assert result.code == AUTH_FAILED
    for leak in ("svc_admin", "10.1.2.3", "FATAL"):
        assert leak not in result.message
    for code, message in MESSAGES.items():
        assert code_for_message(message) == code
    assert code_for_message("The port must be a number.") is None
    assert code_for_message(None) is None


def test_log_detail_masks_the_secret() -> None:
    detail = scrubbed_detail(RuntimeError("dsn=postgresql://u:hunter22@h/db failed"), ["hunter22"])
    assert "hunter22" not in detail
    assert "***" in detail
