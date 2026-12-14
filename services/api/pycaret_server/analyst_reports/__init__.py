"""Scheduled reports and threshold alerts for data analysts.

A report schedule renders a *source* (a governed metric, a saved Ask-your-data
query plan, later a dashboard) on a timetable and delivers it as an HTML mail
with a CSV attachment and/or a signed webhook event. A threshold alert is the
same schedule in ``alert`` mode: it only delivers when the metric value breaches
a condition, once per breach, with a cooldown.

Modules: ``sources`` (``ReportSource`` interface + metric / query-plan sources),
``timing`` (timetable incl. interval), ``alerts`` (conditions, breach state),
``render`` (HTML + CSV), ``delivery`` (mail / webhook), ``limits`` (caps),
``runner`` (one run) and ``jobs`` (scheduler glue, purge).
"""
