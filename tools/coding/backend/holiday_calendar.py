# -*- coding: utf-8 -*-
"""holiday_calendar - 定时任务排除日历（D7，对标 Quartz Calendar 语义）。

对标：Quartz Scheduler 的 Calendar 机制（在 Trigger 之上叠加"排除日"层，
命中排除日的触发点被跳过，顺延到下一个合法触发点），见 alpha 全球对标调研
（项目记录《定时调度自动化攻坚战-成果与路线》第七节 D7 项）。

典型用途：
  - 法定节假日不跑日报任务（excluded_dates）
  - 每周末不跑工作日巡检（weekly_off）

设计原则：
- 纯函数零 IO：只做判定，不碰 schedule 状态；
- fail-closed：构造期校验日期格式（ISO yyyy-mm-dd）与星期编码，坏值直接 raise，
  绝不静默忽略（错一个字符导致节假日照跑 = 静默故障）；
- 星期编码用 Python date.weekday() 惯例：0=周一 … 6=周日（文档明示，防 Quartz 1=周日歧义）。
"""

import datetime

_DATE_FMT = '%Y-%m-%d'


class HolidayCalendar:
    """排除日历：excluded_dates(具体日期集) + weekly_off(每周固定排除日)。"""

    def __init__(self, excluded_dates=None, weekly_off=None):
        # 具体排除日：ISO 字符串集合，构造期全量校验
        self.excluded = set()
        for d in (excluded_dates or []):
            self.excluded.add(self._validate_date(d))
        # 每周排除日：0=周一..6=周日，去重+越界校验
        self.weekly_off = set()
        for w in (weekly_off or []):
            wi = int(w)
            if not 0 <= wi <= 6:
                raise ValueError('weekly_off 星期编码越界: %s（合法 0=周一..6=周日）' % w)
            self.weekly_off.add(wi)

    @staticmethod
    def _validate_date(d):
        if not isinstance(d, str):
            raise ValueError('排除日期必须是 ISO 字符串: %r' % (d,))
        d = d.strip()
        try:
            datetime.datetime.strptime(d, _DATE_FMT)
        except ValueError:
            raise ValueError('排除日期格式非法（需 yyyy-mm-dd）: %s' % d)
        return d

    def is_excluded(self, day):
        """判定某天是否被排除。day 接受 ISO 字符串或 date/datetime。"""
        if isinstance(day, str):
            ds = self._validate_date(day)
            wd = datetime.datetime.strptime(ds, _DATE_FMT).weekday()
        elif isinstance(day, datetime.datetime):
            ds = day.strftime(_DATE_FMT)
            wd = day.weekday()
        elif isinstance(day, datetime.date):
            ds = day.strftime(_DATE_FMT)
            wd = day.weekday()
        else:
            raise ValueError('is_excluded 不支持的类型: %r' % (day,))
        return ds in self.excluded or wd in self.weekly_off

    def summary(self):
        """可观测性摘要（进任务 summary/执行流水）。"""
        return {'excluded_dates': sorted(self.excluded),
                'weekly_off': sorted(self.weekly_off),
                'count': len(self.excluded) + len(self.weekly_off)}


def parse_dates(date_list):
    """批量解析+校验（接线层 start 校验用），返回排序元组；坏值 raise。"""
    cal = HolidayCalendar(excluded_dates=date_list or [])
    return tuple(sorted(cal.excluded))
