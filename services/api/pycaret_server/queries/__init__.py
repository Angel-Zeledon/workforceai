"""Analyst SQL: run read-only queries, design them visually, save them with parameters.

* ``params``   typed parameters: coercion, ``:name`` placeholders, safe literals / real binds.
* ``builder``  the visual query spec and its compiler to each SQL dialect.
* ``upload_engine``  a restricted in-memory SQLite for uploaded files (authorizer, no extensions).
* ``limits``   evaluation caps (saved queries, rows per run).
"""
