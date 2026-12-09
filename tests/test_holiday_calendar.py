# -*- coding: utf-8 -*-
"""holiday_calendar 单元测试：格式校验fail-closed/日期命中/每周排除/类型支持"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'tools', 'coding', 'backend'))
import datetime
import holiday_calendar
import unittest


class TestConstruct(unittest.TestCase):
    def test_bad_format_raises(self):
        for bad in ['2026-13-01', '2026-12-32', '26-12-25', '2026/12/25', '', '  ', 123]:
            with self.assertRaises(ValueError):
                holiday_calendar.HolidayCalendar(excluded_dates=[bad])

    def test_bad_weekday_raises(self):
        for bad in [-1, 7, 99]:
            with self.assertRaises(ValueError):
                holiday_calendar.HolidayCalendar(weekly_off=[bad])

    def test_valid_construct(self):
        c = holiday_calendar.HolidayCalendar(
            excluded_dates=['2026-12-25', '2027-01-01'], weekly_off=[5, 6])
        self.assertEqual(len(c.excluded), 2)
        self.assertEqual(c.weekly_off, {5, 6})

    def test_duplicate_dates_dedup(self):
        c = holiday_calendar.HolidayCalendar(excluded_dates=['2026-12-25', '2026-12-25'])
        self.assertEqual(len(c.excluded), 1)


class TestIsExcluded(unittest.TestCase):
    def setUp(self):
        self.c = holiday_calendar.HolidayCalendar(
            excluded_dates=['2026-12-25'], weekly_off=[5, 6])  # 周六周日

    def test_excluded_date_hit(self):
        self.assertTrue(self.c.is_excluded('2026-12-25'))

    def test_normal_day_pass(self):
        # 2026-12-21 是周一
        self.assertFalse(self.c.is_excluded('2026-12-21'))

    def test_weekly_off_hit(self):
        # 2026-12-26 是周六
        self.assertTrue(self.c.is_excluded('2026-12-26'))

    def test_datetime_and_date_types(self):
        self.assertTrue(self.c.is_excluded(datetime.datetime(2026, 12, 25, 8, 0)))
        self.assertTrue(self.c.is_excluded(datetime.date(2026, 12, 26)))
        self.assertFalse(self.c.is_excluded(datetime.date(2026, 12, 21)))

    def test_bad_type_raises(self):
        with self.assertRaises(ValueError):
            self.c.is_excluded(20261225)

    def test_bad_string_raises(self):
        with self.assertRaises(ValueError):
            self.c.is_excluded('not-a-date')


class TestHelpers(unittest.TestCase):
    def test_parse_dates_sorted_dedup(self):
        r = holiday_calendar.parse_dates(['2027-01-01', '2026-12-25', '2026-12-25'])
        self.assertEqual(r, ('2026-12-25', '2027-01-01'))

    def test_parse_dates_empty(self):
        self.assertEqual(holiday_calendar.parse_dates([]), ())
        self.assertEqual(holiday_calendar.parse_dates(None), ())

    def test_summary_shape(self):
        c = holiday_calendar.HolidayCalendar(excluded_dates=['2026-12-25'], weekly_off=[0])
        s = c.summary()
        self.assertEqual(s['excluded_dates'], ['2026-12-25'])
        self.assertEqual(s['weekly_off'], [0])
        self.assertEqual(s['count'], 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
