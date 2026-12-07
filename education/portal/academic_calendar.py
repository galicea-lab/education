# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Academic calendar for the portal: dates that organise the studies.

2026-11-10: one call for the calendar of a student or a lecturer, without
the timetable (that one is ``get_schedule``). Event types:

==================== ======================================= =============
type                 source                                  who
==================== ======================================= =============
academic_year_start  ``Academic Year.year_start_date``       everybody
academic_year_end    ``Academic Year.year_end_date``         everybody
term_start           ``Academic Term.term_start_date``       everybody
term_end             ``Academic Term.term_end_date``         everybody
exam_session         ``Academic Term.exam_session_*``        everybody
exam                 submitted ``Assessment Plan``           group members,
                                                             lecturers,
                                                             examiners
fee_due              submitted ``Fees.due_date``             the student
leave                submitted ``Student Leave Application`` the student
holiday              ``Holiday List`` (``portal.calendar``)  everybody
==================== ======================================= =============

Dates are local to the site time zone. All-day events carry dates
(``YYYY-MM-DD``) with an **inclusive** ``end``; timed events carry
``YYYY-MM-DDTHH:MM:SS``.

Master data (years, terms, holidays) and assessment plans are read with
:func:`frappe.get_all` - portal roles have no read permission on them and the
filters below are derived from the principal resolved by ``auth.require_*``.
Fees and leave applications go through :func:`frappe.get_list`, like
``get_fees``, so the row-level conditions apply as well.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import date_diff, get_system_timezone, getdate, strip_html

from education.portal.auth import (
	group_names_of_instructor,
	portal_config,
	student_group_names,
)
from education.portal.fees import _state as fee_state
from education.portal.schedule import _course_meta

EVENT_TYPES = (
	"academic_year_start",
	"academic_year_end",
	"term_start",
	"term_end",
	"exam_session",
	"exam",
	"fee_due",
	"leave",
	"holiday",
)
STUDENT_ONLY_TYPES = frozenset({"fee_due", "leave"})
MAX_RANGE_DAYS = 400


class CalendarRangeError(frappe.ValidationError):
	pass


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------
def _date(value) -> str:
	return str(getdate(value)) if value else ""


def _timed(day, time) -> str:
	# Time fields come back as timedelta; str() gives H:MM:SS
	text = str(time)
	if len(text) == 7:
		text = "0" + text
	return f"{_date(day)}T{text[:8]}"


def _event(
	type_: str,
	doctype: str,
	docname: str,
	title: str,
	start,
	end=None,
	*,
	start_time=None,
	end_time=None,
	suffix: str = "",
	details: dict | None = None,
) -> dict:
	end = end or start
	all_day = not start_time
	return {
		"id": f"{doctype}:{docname}{suffix}",
		"type": type_,
		"title": title,
		"all_day": all_day,
		"start": _date(start) if all_day else _timed(start, start_time),
		"end": _date(end) if all_day else _timed(end, end_time or start_time),
		"doctype": doctype,
		"docname": docname,
		"details": details or {},
	}


def _in_range(value, from_date, to_date) -> bool:
	return bool(value) and from_date <= getdate(value) <= to_date


def _overlap_filters(start_field: str, end_field: str, from_date, to_date) -> list:
	return [[start_field, "<=", to_date], [end_field, ">=", from_date]]


def parse_types(types) -> set[str]:
	"""``types`` as a comma separated string or a list; empty = all types."""

	if not types:
		return set(EVENT_TYPES)
	if isinstance(types, str):
		types = frappe.parse_json(types) if types.strip().startswith("[") else types.split(",")
	wanted = {str(t).strip() for t in types if str(t).strip()}
	unknown = wanted - set(EVENT_TYPES)
	if unknown:
		frappe.throw(
			_("Unknown calendar event types: {0}").format(", ".join(sorted(unknown))),
			frappe.ValidationError,
		)
	return wanted


def check_range(from_date, to_date) -> tuple:
	from_date, to_date = getdate(from_date), getdate(to_date)
	if to_date < from_date:
		frappe.throw(_("'to_date' is earlier than 'from_date'"), CalendarRangeError)
	if date_diff(to_date, from_date) > MAX_RANGE_DAYS:
		frappe.throw(
			_("The calendar range may not exceed {0} days").format(MAX_RANGE_DAYS),
			CalendarRangeError,
		)
	return from_date, to_date


# ----------------------------------------------------------------------
# sources common to everybody
# ----------------------------------------------------------------------
def academic_years(from_date, to_date) -> list[dict]:
	rows = frappe.get_all(
		"Academic Year",
		filters=_overlap_filters("year_start_date", "year_end_date", from_date, to_date),
		fields=["name", "academic_year_name", "year_start_date", "year_end_date"],
	)
	events = []
	for row in rows:
		title = row.academic_year_name or row.name
		if _in_range(row.year_start_date, from_date, to_date):
			events.append(
				_event("academic_year_start", "Academic Year", row.name, title, row.year_start_date, suffix=":start")
			)
		if _in_range(row.year_end_date, from_date, to_date):
			events.append(
				_event("academic_year_end", "Academic Year", row.name, title, row.year_end_date, suffix=":end")
			)
	return events


def academic_terms(from_date, to_date, wanted: set[str]) -> list[dict]:
	rows = frappe.get_all(
		"Academic Term",
		filters=[
			# term or its exam session overlapping the range (the session may
			# end after the term)
			["term_start_date", "<=", to_date],
		],
		fields=[
			"name",
			"title",
			"academic_year",
			"is_summer_term",
			"term_start_date",
			"term_end_date",
			"exam_session_start_date",
			"exam_session_end_date",
		],
	)
	events = []
	for row in rows:
		title = row.title or row.name
		details = {"academic_year": row.academic_year, "summer": bool(row.is_summer_term)}
		if "term_start" in wanted and _in_range(row.term_start_date, from_date, to_date):
			events.append(
				_event("term_start", "Academic Term", row.name, title, row.term_start_date, suffix=":start", details=details)
			)
		if "term_end" in wanted and _in_range(row.term_end_date, from_date, to_date):
			events.append(
				_event("term_end", "Academic Term", row.name, title, row.term_end_date, suffix=":end", details=details)
			)
		start, end = row.exam_session_start_date, row.exam_session_end_date or row.exam_session_start_date
		if (
			"exam_session" in wanted
			and start
			and getdate(start) <= to_date
			and getdate(end) >= from_date
		):
			events.append(
				_event("exam_session", "Academic Term", row.name, title, start, end, suffix=":exam_session", details=details)
			)
	return events


def holiday_list_name() -> str | None:
	"""``portal.calendar.holiday_list`` from site config, else the holiday list
	of the default company."""

	configured = (portal_config().get("calendar") or {}).get("holiday_list")
	if configured:
		return configured
	company = frappe.defaults.get_global_default("company")
	if company and frappe.db.has_column("Company", "default_holiday_list"):
		return frappe.db.get_value("Company", company, "default_holiday_list")
	return None


def holidays(from_date, to_date) -> list[dict]:
	name = holiday_list_name()
	if not name or not frappe.db.exists("DocType", "Holiday List"):
		return []
	rows = frappe.get_all(
		"Holiday",
		filters={
			"parent": name,
			"parenttype": "Holiday List",
			"weekly_off": 0,
			"holiday_date": ["between", [from_date, to_date]],
		},
		fields=["name", "holiday_date", "description"],
		order_by="holiday_date asc",
	)
	return [
		_event(
			"holiday",
			"Holiday List",
			name,
			strip_html(row.description or "").strip() or _("Holiday"),
			row.holiday_date,
			suffix=f":{row.holiday_date}",
			details={"holiday_list": name},
		)
		for row in rows
	]


# ----------------------------------------------------------------------
# exams
# ----------------------------------------------------------------------
EXAM_FIELDS = [
	"name",
	"assessment_name",
	"assessment_group",
	"course",
	"student_group",
	"program",
	"academic_term",
	"room",
	"schedule_date",
	"from_time",
	"to_time",
	"examiner",
	"examiner_name",
	"supervisor",
	"supervisor_name",
]


def _exam_rows(filters: dict, from_date, to_date) -> list[dict]:
	filters = dict(filters)
	filters["docstatus"] = 1
	filters["schedule_date"] = ["between", [from_date, to_date]]
	return frappe.get_all("Assessment Plan", filters=filters, fields=EXAM_FIELDS)


def _exam_events(rows: list[dict]) -> list[dict]:
	courses = _course_meta(sorted({row.course for row in rows if row.course}))
	events = []
	for row in rows:
		course = courses.get(row.course) or {}
		course_name = course.get("course_name") or row.course
		events.append(
			_event(
				"exam",
				"Assessment Plan",
				row.name,
				row.assessment_name or course_name or row.name,
				row.schedule_date,
				start_time=row.from_time,
				end_time=row.to_time,
				details={
					"course": {"code": row.course, "name": course_name},
					"group": row.student_group,
					"assessment_group": row.assessment_group,
					"program": row.program,
					"academic_term": row.academic_term,
					"room": row.room,
					"examiner": row.examiner_name or row.examiner,
					"supervisor": row.supervisor_name or row.supervisor,
				},
			)
		)
	return events


def exams_of_student(student: str, from_date, to_date) -> list[dict]:
	groups = student_group_names(student)
	if not groups:
		return []
	return _exam_events(_exam_rows({"student_group": ["in", groups]}, from_date, to_date))


def exams_of_instructor(instructor: str, from_date, to_date) -> list[dict]:
	rows = {}
	groups = group_names_of_instructor(instructor)
	queries = [{"examiner": instructor}, {"supervisor": instructor}]
	if groups:
		queries.append({"student_group": ["in", groups]})
	for filters in queries:
		for row in _exam_rows(filters, from_date, to_date):
			rows[row.name] = row
	return _exam_events(list(rows.values()))


# ----------------------------------------------------------------------
# student only
# ----------------------------------------------------------------------
def fees_due(student: str, from_date, to_date) -> list[dict]:
	rows = frappe.get_list(
		"Fees",
		filters={"student": student, "docstatus": 1, "due_date": ["between", [from_date, to_date]]},
		fields=[
			"name",
			"due_date",
			"grand_total",
			"outstanding_amount",
			"currency",
			"program",
			"academic_term",
		],
		order_by="due_date asc",
		limit_page_length=0,
	)
	return [
		_event(
			"fee_due",
			"Fees",
			row.name,
			row.name,
			row.due_date,
			details={
				"total": row.grand_total,
				"outstanding": row.outstanding_amount,
				"currency": row.currency,
				"state": fee_state(row.outstanding_amount or 0, row.due_date),
				"program": row.program,
				"academic_term": row.academic_term,
			},
		)
		for row in rows
	]


def leaves(student: str, from_date, to_date) -> list[dict]:
	filters = _overlap_filters("from_date", "to_date", from_date, to_date)
	filters += [["student", "=", student], ["docstatus", "=", 1]]
	rows = frappe.get_list(
		"Student Leave Application",
		filters=filters,
		fields=["name", "from_date", "to_date", "student_group", "total_leave_days"],
		order_by="from_date asc",
		limit_page_length=0,
	)
	return [
		_event(
			"leave",
			"Student Leave Application",
			row.name,
			row.name,
			row.from_date,
			row.to_date,
			details={"group": row.student_group, "days": row.total_leave_days},
		)
		for row in rows
	]


# ----------------------------------------------------------------------
# assembly
# ----------------------------------------------------------------------
def _common(from_date, to_date, wanted: set[str]) -> list[dict]:
	events = []
	if wanted & {"academic_year_start", "academic_year_end"}:
		events += [e for e in academic_years(from_date, to_date) if e["type"] in wanted]
	if wanted & {"term_start", "term_end", "exam_session"}:
		events += academic_terms(from_date, to_date, wanted)
	if "holiday" in wanted:
		events += holidays(from_date, to_date)
	return events


def _sorted(events: list[dict]) -> list[dict]:
	return sorted(events, key=lambda e: (e["start"], e["type"], e["id"]))


def for_student(student: str, from_date, to_date, wanted: set[str]) -> list[dict]:
	events = _common(from_date, to_date, wanted)
	if "exam" in wanted:
		events += exams_of_student(student, from_date, to_date)
	if "fee_due" in wanted:
		events += fees_due(student, from_date, to_date)
	if "leave" in wanted:
		events += leaves(student, from_date, to_date)
	return _sorted(events)


def for_instructor(instructor: str, from_date, to_date, wanted: set[str]) -> list[dict]:
	events = _common(from_date, to_date, wanted)
	if "exam" in wanted:
		events += exams_of_instructor(instructor, from_date, to_date)
	return _sorted(events)


def timezone() -> str:
	return get_system_timezone()
