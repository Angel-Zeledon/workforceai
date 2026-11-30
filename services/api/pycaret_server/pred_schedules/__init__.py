"""Scheduled predictions: a deployment scores a data source on a timetable.

Modules: ``timetable`` (when), ``output`` (filter, sort, columns, safe CSV),
``runner`` (one run), ``delivery`` (mail / webhook / failure notice),
``recipients`` (who may receive mail), ``limits`` (plan and abuse caps),
``jobs`` (queue, scheduler glue, purge) and ``link`` (the private CSV link).
"""
