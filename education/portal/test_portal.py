# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Tests of the portal API (Frappe site + fakes, no network).

Run with ``bench --site <site> run-tests --module education.portal.test_portal``.
"""

from __future__ import annotations

import unittest
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, getdate, today

from education.portal import academic_calendar, api, auth, fees, grades

TEST_PESEL = "44051401458"
ACADEMIC_YEAR = "2099-2100"


class TestPortalStudent(FrappeTestCase):
	"""Student-facing endpoints, called with the student's own session."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._make_fixtures()

	@classmethod
	def _make_fixtures(cls):
		if not frappe.db.exists("Academic Year", ACADEMIC_YEAR):
			frappe.get_doc(
				{
					"doctype": "Academic Year",
					"academic_year_name": ACADEMIC_YEAR,
					"year_start_date": "2099-10-01",
					"year_end_date": "2100-09-30",
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("Program", "Test Portal Programme"):
			frappe.get_doc(
				{
					"doctype": "Program",
					"program_name": "Test Portal Programme",
					"degree_type": "Bachelor",
					"study_mode": "Full-Time",
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("Course", "TP-101"):
			frappe.get_doc(
				{
					"doctype": "Course",
					"course_name": "Test Portal Course",
					"ects_credits": 5,
					"class_type": "Lecture",
				}
			).insert(ignore_permissions=True)

	def _user(self, email: str, roles=("Student",)) -> str:
		if not frappe.db.exists("User", email):
			user = frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": email.split("@")[0]}
			)
			user.insert(ignore_permissions=True)
		user = frappe.get_doc("User", email)
		user.add_roles(*roles)
		return email

	def _student(self, email: str) -> str:
		self._user(email)
		name = frappe.db.get_value("Student", {"user": email}, "name")
		if name:
			return name
		student = frappe.get_doc(
			{
				"doctype": "Student",
				"first_name": "Portal",
				"last_name": "Student",
				"date_of_birth": "2003-05-14",
				"pesel": TEST_PESEL,
				"student_email_id": email,
				"user": email,
			}
		)
		student.insert(ignore_permissions=True)
		return student.name

	def _group(self, name: str, student: str) -> str:
		if not frappe.db.exists("Student Group", name):
			group = frappe.get_doc(
				{
					"doctype": "Student Group",
					"student_group_name": name,
					"group_based_on": "Course",
					"course": "TP-101",
					"program": "Test Portal Programme",
					"academic_year": ACADEMIC_YEAR,
					"students": [{"student": student, "active": 1}],
				}
			)
			group.insert(ignore_permissions=True)
		else:
			group = frappe.get_doc("Student Group", name)
			if not any(row.student == student for row in group.students):
				group.append("students", {"student": student, "active": 1})
				group.save(ignore_permissions=True)
		return group.name

	def setUp(self):
		self.email = "portal.student@example.com"
		self.student = self._student(self.email)
		self.other_email = "portal.other@example.com"
		self.other_student = self._student(self.other_email)
		self.group = self._group("TP-GROUP-A", self.student)
		self.other_group = self._group("TP-GROUP-B", self.other_student)

		if not frappe.db.exists("Course Schedule", {"student_group": self.group}):
			frappe.get_doc(
				{
					"doctype": "Course Schedule",
					"student_group": self.group,
					"course": "TP-101",
					"program": "Test Portal Programme",
					"schedule_date": today(),
					"from_time": "08:00:00",
					"to_time": "09:30:00",
					"room": None,
				}
			).insert(ignore_permissions=True)

		frappe.set_user(self.email)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_capabilities_identify_the_student(self):
		capabilities = api.get_capabilities()
		self.assertEqual(capabilities["kind"], "student")
		self.assertEqual(capabilities["student"], self.student)
		self.assertTrue(capabilities["features"]["schedule"])
		self.assertTrue(capabilities["features"]["card"])

	# 2026-11-10: identity decides which roles the front end may offer.
	def test_identity_matches_the_signed_in_student(self):
		identity = api.get_identity()
		self.assertEqual(identity["student"]["name"], self.student)
		self.assertEqual(identity["student"]["student_email_id"], self.email)
		self.assertIsNone(identity["instructor"])
		self.assertFalse(identity["service"])

	def test_student_cannot_inspect_another_identity(self):
		with self.assertRaises(frappe.PermissionError):
			api.get_identity(email=self.other_email)

	def test_schedule_contains_only_own_groups(self):
		result = api.get_schedule(from_date=today(), to_date=add_days(today(), 7))
		self.assertEqual(result["student"], self.student)
		groups = {entry["group"] for entry in result["entries"]}
		self.assertEqual(groups, {self.group})

	def test_cannot_ask_for_another_student(self):
		with self.assertRaises(frappe.PermissionError):
			api.get_grades(student=self.other_student)

	def test_foreign_results_are_not_listed(self):
		rows = frappe.get_list(
			"Assessment Result", filters={"student": self.other_student}, fields=["name"]
		)
		self.assertEqual(rows, [])

	def test_legacy_schedule_endpoint_ignores_client_groups(self):
		result = frappe.call(
			"education.education.api.get_course_schedule_for_student",
			program_name="Test Portal Programme",
			student_groups=[{"label": self.other_group}],
		)
		self.assertTrue(all(row.get("student_group") == self.group for row in result))


class TestPortalService(FrappeTestCase):
	"""Lecturer and card endpoints, called by the trusted service account."""

	def setUp(self):
		self.instructor = self._instructor()
		self.student = self._student()
		self.group = self._group()

	def _instructor(self) -> str:
		name = frappe.db.get_value("Instructor", {"instructor_name": "Portal Lecturer"}, "name")
		if name:
			return name
		return (
			frappe.get_doc(
				{"doctype": "Instructor", "instructor_name": "Portal Lecturer"}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def _student(self) -> str:
		email = "portal.service.student@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Service"}).insert(
				ignore_permissions=True
			)
		name = frappe.db.get_value("Student", {"user": email}, "name")
		if name:
			return name
		return (
			frappe.get_doc(
				{
					"doctype": "Student",
					"first_name": "Service",
					"last_name": "Student",
					"date_of_birth": "2003-05-14",
					"user": email,
					"student_email_id": email,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def _group(self) -> str:
		name = "TP-SERVICE-GROUP"
		if frappe.db.exists("Student Group", name):
			group = frappe.get_doc("Student Group", name)
		else:
			group = frappe.get_doc(
				{
					"doctype": "Student Group",
					"student_group_name": name,
					"group_based_on": "Course",
					"course": "TP-101",
					"program": "Test Portal Programme",
					"academic_year": ACADEMIC_YEAR,
				}
			)
			group.insert(ignore_permissions=True)

		changed = False
		if not any(row.student == self.student for row in group.students):
			group.append("students", {"student": self.student, "active": 1})
			changed = True
		if not any(row.instructor == self.instructor for row in group.instructors):
			group.append("instructors", {"instructor": self.instructor})
			changed = True
		if changed:
			group.save(ignore_permissions=True)
		return group.name

	def test_lecturer_context_lists_own_groups(self):
		result = api.get_lecturer_context(instructor=self.instructor)
		self.assertEqual(result["instructor"]["name"], self.instructor)
		self.assertIn(self.group, {row["name"] for row in result["groups"]})

	def test_foreign_group_is_rejected(self):
		with self.assertRaises(frappe.PermissionError):
			api.get_group_roster(group="TP-GROUP-NOT-MINE", instructor=self.instructor)

	# 2026-11-10: the hub names the person by e-mail; identity answers who it is.
	def test_service_identity_resolves_the_student_by_email(self):
		identity = api.get_identity(email="portal.service.student@example.com")
		self.assertEqual(identity["student"]["name"], self.student)
		self.assertTrue(identity["service"])

	def test_service_identity_of_an_unknown_person_is_empty(self):
		identity = api.get_identity(email="nobody@example.com")
		self.assertIsNone(identity["student"])
		self.assertIsNone(identity["instructor"])

	def test_attendance_is_saved_once_and_updated(self):
		date = today()
		first = api.save_group_attendance(
			group=self.group,
			date=date,
			entries=[{"student": self.student, "status": "Present"}],
			instructor=self.instructor,
		)
		self.assertEqual(first["count"], 1)

		second = api.save_group_attendance(
			group=self.group,
			date=date,
			entries=[{"student": self.student, "status": "Absent"}],
			instructor=self.instructor,
		)
		self.assertEqual(second["count"], 1)

		rows = frappe.get_all(
			"Student Attendance",
			filters={
				"student": self.student,
				"student_group": self.group,
				"date": date,
				"docstatus": 1,
			},
			fields=["name", "status"],
		)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].status, "Absent")

	def test_case_creation_notifies_the_hub(self):
		frappe.get_doc(
			{"doctype": "Correspondence Type", "type_name": "Portal Test Type", "is_active": 1}
		).insert(ignore_permissions=True)

		with patch("education.portal.cases.hub.notify", return_value=True) as notify:
			result = api.create_case(
				correspondence_type="Portal Test Type",
				subject="Test subject",
				description="Test description",
				student=self.student,
			)

		self.assertEqual(result["student"], self.student)
		notify.assert_called_once()
		self.assertEqual(notify.call_args.args[0], "student_correspondence.created")

	def test_revealing_codes_without_ready_card_fails(self):
		with self.assertRaises(Exception):
			api.reveal_card_codes(student=self.student)


# 2026-11-10: academic calendar (api.get_calendar, academic_calendar.py).
TERM_NAME = "TP zimowy"
HOLIDAY_LIST = "TP Portal Holidays"


class TestPortalCalendar(FrappeTestCase):
	"""Calendar of a student: terms and holidays on real documents, exams and
	fees with the queries replaced (they need grading scales and fee setup)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		TestPortalStudent._make_fixtures()
		term = f"{ACADEMIC_YEAR} ({TERM_NAME})"
		if not frappe.db.exists("Academic Term", term):
			frappe.get_doc(
				{
					"doctype": "Academic Term",
					"academic_year": ACADEMIC_YEAR,
					"term_name": TERM_NAME,
					"term_start_date": "2099-10-01",
					"term_end_date": "2100-02-28",
					"exam_session_start_date": "2100-01-25",
					"exam_session_end_date": "2100-02-10",
				}
			).insert(ignore_permissions=True)
		cls.term = term
		if frappe.db.exists("DocType", "Holiday List") and not frappe.db.exists(
			"Holiday List", HOLIDAY_LIST
		):
			frappe.get_doc(
				{
					"doctype": "Holiday List",
					"holiday_list_name": HOLIDAY_LIST,
					"from_date": "2099-10-01",
					"to_date": "2100-09-30",
					"holidays": [
						{"holiday_date": "2099-11-11", "description": "<p>Narodowe Święto Niepodległości</p>"},
						{"holiday_date": "2099-11-14", "description": "Sobota", "weekly_off": 1},
					],
				}
			).insert(ignore_permissions=True)

	def setUp(self):
		helper = TestPortalStudent()
		self.email = "portal.calendar@example.com"
		self.student = helper._student(self.email)
		self.other_student = helper._student("portal.other@example.com")
		frappe.set_user(self.email)
		self.addCleanup(frappe.set_user, "Administrator")

	def _calendar(self, **kwargs):
		kwargs.setdefault("from_date", "2099-09-15")
		kwargs.setdefault("to_date", "2100-03-31")
		with patch.object(academic_calendar, "holiday_list_name", return_value=HOLIDAY_LIST):
			return api.get_calendar(**kwargs)

	def _of_type(self, result, type_):
		return [event for event in result["events"] if event["type"] == type_]

	def test_terms_session_and_year(self):
		result = self._calendar()
		self.assertEqual(result["student"], self.student)
		self.assertEqual(result["from"], "2099-09-15")

		session = self._of_type(result, "exam_session")
		self.assertEqual(len(session), 1)
		self.assertEqual(session[0]["start"], "2100-01-25")
		self.assertEqual(session[0]["end"], "2100-02-10")
		self.assertTrue(session[0]["all_day"])
		self.assertEqual(session[0]["id"], f"Academic Term:{self.term}:exam_session")

		self.assertEqual([e["start"] for e in self._of_type(result, "term_start")], ["2099-10-01"])
		self.assertEqual([e["start"] for e in self._of_type(result, "term_end")], ["2100-02-28"])
		self.assertEqual(
			[e["start"] for e in self._of_type(result, "academic_year_start")], ["2099-10-01"]
		)
		# the year ends after the range
		self.assertEqual(self._of_type(result, "academic_year_end"), [])
		starts = [event["start"] for event in result["events"]]
		self.assertEqual(starts, sorted(starts))

	def test_session_overlapping_the_range_start(self):
		result = self._calendar(from_date="2100-02-01", to_date="2100-02-05")
		self.assertEqual(len(self._of_type(result, "exam_session")), 1)
		self.assertEqual(self._of_type(result, "term_start"), [])

	def test_holidays_skip_weekly_offs(self):
		if not frappe.db.exists("DocType", "Holiday List"):
			self.skipTest("Holiday List requires ERPNext")
		holidays = self._of_type(self._calendar(), "holiday")
		self.assertEqual(len(holidays), 1)
		self.assertEqual(holidays[0]["start"], "2099-11-11")
		self.assertEqual(holidays[0]["title"], "Narodowe Święto Niepodległości")

	def test_types_narrow_the_result(self):
		result = self._calendar(types="exam_session,holiday")
		self.assertTrue(result["events"])
		self.assertTrue({e["type"] for e in result["events"]} <= {"exam_session", "holiday"})

	def test_invalid_arguments(self):
		with self.assertRaises(frappe.ValidationError):
			self._calendar(types="exam,party")
		with self.assertRaises(academic_calendar.CalendarRangeError):
			self._calendar(from_date="2100-01-10", to_date="2100-01-01")
		with self.assertRaises(academic_calendar.CalendarRangeError):
			self._calendar(from_date="2099-01-01", to_date="2100-12-31")

	def test_cannot_ask_for_another_student(self):
		with self.assertRaises(frappe.PermissionError):
			self._calendar(student=self.other_student)

	def test_exam_is_a_timed_event_of_own_group(self):
		row = frappe._dict(
			name="EDU-AP-TP-1",
			assessment_name="Egzamin z TP-101",
			course="TP-101",
			student_group="TP-GROUP-A",
			room="A-1",
			schedule_date=getdate("2100-01-28"),
			from_time=timedelta(hours=9),
			to_time=timedelta(hours=10, minutes=30),
			examiner_name="Portal Lecturer",
		)
		with patch.object(academic_calendar, "student_group_names", return_value=["TP-GROUP-A"]), patch.object(
			academic_calendar, "_exam_rows", return_value=[row]
		) as rows:
			events = academic_calendar.exams_of_student(self.student, getdate("2100-01-01"), getdate("2100-02-28"))
		self.assertEqual(rows.call_args.args[0], {"student_group": ["in", ["TP-GROUP-A"]]})
		self.assertEqual(len(events), 1)
		self.assertFalse(events[0]["all_day"])
		self.assertEqual(events[0]["start"], "2100-01-28T09:00:00")
		self.assertEqual(events[0]["end"], "2100-01-28T10:30:00")
		self.assertEqual(events[0]["details"]["room"], "A-1")
		self.assertEqual(events[0]["details"]["course"]["name"], "Test Portal Course")

	def test_student_without_groups_has_no_exams(self):
		with patch.object(academic_calendar, "student_group_names", return_value=[]), patch.object(
			academic_calendar, "_exam_rows"
		) as rows:
			self.assertEqual(academic_calendar.exams_of_student(self.student, getdate(), getdate()), [])
		rows.assert_not_called()

	def test_instructor_exams_are_not_duplicated(self):
		row = frappe._dict(name="EDU-AP-TP-2", course="TP-101", schedule_date=getdate("2100-01-29"), from_time=None)
		with patch.object(academic_calendar, "group_names_of_instructor", return_value=["TP-SERVICE-GROUP"]), patch.object(
			academic_calendar, "_exam_rows", return_value=[row]
		) as rows:
			events = academic_calendar.exams_of_instructor("INS-1", getdate("2100-01-01"), getdate("2100-02-28"))
		self.assertEqual(rows.call_count, 3)  # examiner, supervisor, taught groups
		self.assertEqual(len(events), 1)
		self.assertTrue(events[0]["all_day"])

	def test_fee_due_carries_the_payment_state(self):
		row = frappe._dict(
			name="EDU-FEE-TP-1",
			due_date=getdate("2100-01-15"),
			grand_total=1200,
			outstanding_amount=1200,
			currency="PLN",
			program="Test Portal Programme",
			academic_term=None,
		)
		with patch.object(academic_calendar.frappe, "get_list", return_value=[row]) as get_list:
			events = academic_calendar.fees_due(self.student, getdate("2100-01-01"), getdate("2100-01-31"))
		self.assertEqual(get_list.call_args.kwargs["filters"]["student"], self.student)
		self.assertEqual(events[0]["start"], "2100-01-15")
		self.assertEqual(events[0]["details"]["state"], "overdue" if getdate("2100-01-15") < getdate() else "due")
		self.assertEqual(events[0]["details"]["outstanding"], 1200)


class TestPortalConfig(unittest.TestCase):
	"""Configuration helpers of the portal (no site needed)."""

	def test_passing_percentage_default(self):
		with patch.dict(frappe.conf, {}, clear=True):
			self.assertEqual(auth.passing_percentage(), 50.0)
		with patch.dict(frappe.conf, {"portal": {"passing_percentage": 60}}, clear=True):
			self.assertEqual(auth.passing_percentage(), 60.0)
		with patch.dict(frappe.conf, {"portal": {"passing_percentage": "abc"}}, clear=True):
			self.assertEqual(auth.passing_percentage(), 50.0)

	def test_service_users_parsing(self):
		with patch.dict(frappe.conf, {}, clear=True):
			self.assertIn("administrator", auth.service_users())
		with patch.dict(frappe.conf, {"portal": {"service_users": "a@x.pl, b@x.pl"}}, clear=True):
			self.assertEqual(auth.service_users(), {"a@x.pl", "b@x.pl"})

	def test_grade_threshold_math(self):
		self.assertTrue(grades._percentage(80, 100) == 80.0)
		self.assertIsNone(grades._percentage(10, 0))
		self.assertEqual(fees._state(0, today()), "paid")
		self.assertEqual(fees._state(10, add_days(today(), -1)), "overdue")
		self.assertEqual(fees._state(10, add_days(today(), 3)), "due")


if __name__ == "__main__":
	unittest.main()
