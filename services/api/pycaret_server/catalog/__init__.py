"""Trusted-data catalog: owners, tags, certification, column docs, sensitivity, glossary.

It sits on top of what the platform already holds. Datasets and their versions come from
``DataSource`` / ``Dataset``; freshness and the quality score from the stored data contract
(``contracts``) and the validation suites (``dataval``); lineage, links and search from the entity
graph (``entities``). What lives here is only what nothing else stores: the people, words and
judgements people attach to a dataset and its columns.
"""
