"""企业微信 UIA 适配。解析函数只依赖节点快照，可离线测试。"""
from collections import Counter
from dataclasses import dataclass
import re
import time


class Unsafe(ValueError):
    pass


@dataclass
class Node:
    kind: str
    text: str
    el: object = None


@dataclass
class Question:
    number: int
    kind: str
    stem: str
    options: dict
    controls: dict

    def data(self):
        return dict(number=self.number, kind=self.kind, stem=self.stem, options=self.options)


@dataclass
class Task:
    date: str
    title: str
    course: str
    category: str
    deadline: str
    makeup: bool
    node: Node

    def key(self):
        return (self.date, self.title, self.course, self.category, self.deadline)


MARKERS = {'补交作业', '已过期'}
BADGES = {'NEW'}


def scan_report(nodes, cfg):
    rows = [n for n in nodes if n.kind == 'Text' and n.text]
    date = ''
    result = []
    skipped = []
    reasons = Counter()
    ignored = []
    raw = 0
    group = re.compile(r'\d{4}-\d\d?-\d\d?\s*\d+\s*份作业')
    for i, row in enumerate(rows):
        if group.match(row.text):
            date = row.text
        if not row.text.startswith('截止日期'):
            continue
        j = i + 1
        while j < len(rows) and rows[j].text in MARKERS:
            j += 1
        start = i - 1
        while start >= 0 and not (group.match(rows[start].text) or
                                  rows[start].text.startswith('截止日期')):
            start -= 1
        start += 1
        while start < i and rows[start].text in MARKERS:
            start += 1
        block = rows[start:j]
        flags = ''.join(n.text for n in block)
        fields = [n for n in rows[start:i]
                  if n.text not in MARKERS and n.text not in BADGES]
        if len(fields) < 2:
            continue
        title = fields[0].text
        parts = re.split(r'[|丨｜]', ' '.join(n.text for n in fields[1:]))
        if len(parts) < 2:
            continue
        course, category = parts[0].strip(), parts[1].strip()
        makeup = '补交作业' in flags
        raw += 1
        why = []
        if '测试' not in category:
            why.append('类型非测试')
        if not course:
            why.append('课程为空')
        if '已过期' in flags:
            why.append('已过期')
        if re.search('上传|图片|视频|拍照', title):
            why.append('上传/图片/视频类')
        hits = [x for x in cfg['ignore_courses'] if course and x in course]
        if hits:
            why.append('课程被忽略')
            ignored.extend((course, x) for x in hits)
        if makeup and not cfg['include_makeup']:
            why.append('补交未启用')
        if why:
            for name in dict.fromkeys(why):
                reasons[name] += 1
            skipped.append((title, course, category, why))
            continue
        result.append(Task(date, title, course, category, row.text, makeup, fields[0]))
    report = dict(raw=raw, reasons=dict(reasons), skipped=skipped,
                  ignored=list(dict.fromkeys(ignored)))
    return result, report


def scan(nodes, cfg):
    return scan_report(nodes, cfg)[0]


HEADER = re.compile(r'(\d+)[.．、]\s*[（(]\s*[\d.]+\s*分\s*[）)]')
LABEL = re.compile(r'([A-Z])\s*[.．、]')
CHOICES = {'RadioButton', 'CheckBox'}


def parse(nodes, expected=None):
    for n in nodes:
        if n.kind in ('Edit', 'Image', 'ComboBox') or re.search(
                r'填空题|简答题|主观题|论述题|上传图片|图片上传|上传附件|拍照上传', n.text):
            raise Unsafe('含输入框、图片、主观题或上传控件')
    heads = [(i, int(m[1])) for i, n in enumerate(nodes)
             if n.kind == 'Text' and (m := HEADER.fullmatch(n.text))]
    counts = {int(m[1]) for n in nodes if (m := re.fullmatch(r'(?:\d+\s*)?/\s*(\d+)', n.text))}
    if expected is not None:
        counts.add(expected)
    if not heads or counts != {len(heads)} or [x[1] for x in heads] != list(range(1, len(heads)+1)):
        raise Unsafe('题目总数缺失、题号不连续或题数不符')
    if any(n.kind in CHOICES for n in nodes[:heads[0][0]]):
        raise Unsafe('存在无归属选项')
    questions = []
    for (start, num), (end, _) in zip(heads, heads[1:] + [(len(nodes), 0)]):
        block = nodes[start+1:end]
        buttons = [n for n in block if n.kind in CHOICES]
        if len(buttons) < 2 or len({b.kind for b in buttons}) != 1:
            raise Unsafe(f'第{num}题控件组异常')
        before = []
        for n in block:
            if n.kind in CHOICES:
                break
            if n.kind == 'Text':
                before.append(n.text)
        stem = '\n'.join(before).strip()
        names = [b.text for b in buttons]
        multi = buttons[0].kind == 'CheckBox'
        kind = '多选' if multi else '单选'
        if names == ['对', '错'] and not multi:
            kind = '判断'
            keys = values = names
        else:
            keys = [chr(65+i) for i in range(len(names))]
            if names == keys:
                matches = list(LABEL.finditer(stem))
                if [m[1] for m in matches] != keys:
                    raise Unsafe(f'第{num}题选项文字和控件不一致')
                values = [stem[m.end():matches[i+1].start() if i+1 < len(matches) else None].strip()
                          for i, m in enumerate(matches)]
                stem = stem[:matches[0].start()].strip()
            else:
                values = []
                for k, name in zip(keys, names):
                    m = LABEL.match(name)
                    if not m or m[1] != k:
                        raise Unsafe(f'第{num}题选项标记异常')
                    values.append(name[m.end():].strip())
        if not stem or not all(values):
            raise Unsafe(f'第{num}题文字不完整')
        questions.append(Question(num, kind, stem, dict(zip(keys, values)),
                                  dict(zip(keys, [b.el for b in buttons]))))
    return questions


HOME, COVER, DETAIL, RESULT = '/HomeWork', '/DoTest', '/DoTestDetails', '/CourseResult'


def route(url):
    return url.partition('#')[2].split('?')[0].rstrip('/')


def poll(read, description):
    limit = time.monotonic() + 15
    last = None
    while time.monotonic() < limit:
        try:
            value = read()
            if value:
                return value
        except Exception as exc:
            last = exc
        time.sleep(.25)
    raise TimeoutError(f'等待{description}超时（15 秒）') from last


def invoke(node):
    el = node.el
    el.iface_scroll_item.ScrollIntoView()
    try:
        el.iface_invoke.Invoke()
    except Exception:
        el.parent().iface_invoke.Invoke()


def button(nodes, pattern, visible=False):
    return next((n for n in nodes if re.fullmatch(pattern, n.text)
                 and (not visible or n.el.rectangle().width() > 0)), None)


def selected(el, multi):
    state = el.get_toggle_state() if multi else el.is_selected()
    if state not in (0, 1):
        raise Unsafe('选项状态不确定')
    return bool(state)


def fill(questions, answers, refresh):
    for attempt in range(2):
        for q in questions:
            wanted = answers[str(q.number)]
            multi = q.kind == '多选'
            for key, el in q.controls.items():
                if not multi and key not in wanted:
                    continue
                el.iface_scroll_item.ScrollIntoView()
                if selected(el, multi) != (key in wanted):
                    el.toggle() if multi else el.select()
                    time.sleep(.05)
        questions = refresh()
        wrong = [q.number for q in questions for k, el in q.controls.items()
                 if selected(el, q.kind == '多选') != (k in answers[str(q.number)])]
        if not wrong:
            return
        print('校验未通过的题号', sorted(set(wrong)))
    raise Unsafe('重试后仍有选项不符')


class Client:
    def __init__(self):
        from pywinauto import Desktop
        desktop = Desktop(backend='uia')
        def locate():
            return [w for w in desktop.windows() if '智慧教育平台' in w.window_text()]
        windows = poll(locate, '智慧教育平台窗口，请在企业微信打开作业列表')
        if len(windows) != 1:
            raise RuntimeError('请只保留一个智慧教育平台窗口')
        self.win = windows[0]

    def document(self):
        return self.win.descendants(control_type='Document')[0]

    def url(self):
        return self.document().iface_value.CurrentValue

    def wait(self, *routes):
        def current():
            r = route(self.url())
            return r if not routes or r in routes else None
        return poll(current, ' 或 '.join(routes) or '页面')

    def snapshot(self):
        doc = self.document()
        url = doc.iface_value.CurrentValue
        nodes = [Node(e.element_info.control_type, e.window_text().strip(), e)
                 for e in doc.descendants()]
        if url != self.url():
            raise RuntimeError('读取期间页面改变')
        return url, nodes

    def ready(self, routes, predicate):
        def read():
            url, nodes = self.snapshot()
            return (url, nodes) if route(url) in routes and predicate(nodes) else None
        return poll(read, '页面内容 ' + ' / '.join(routes))

    def tasks_report(self, cfg):
        _, nodes = self.ready([HOME], lambda ns: any(
            re.search('截止日期|暂无作业|暂无数据', n.text) for n in ns))
        return scan_report(nodes, cfg)

    def tasks(self, cfg):
        return self.tasks_report(cfg)[0]

    def open_task(self, task, cfg):
        matches = [t for t in self.tasks(cfg) if t.key() == task.key()]
        if len(matches) != 1:
            print('条目已变化或重名，跳过', task.title)
            return False
        invoke(matches[0].node)
        self.wait(COVER, DETAIL)
        return True

    def cover(self):
        pattern = '开始写作业|继续.*'
        _, nodes = self.ready([COVER], lambda ns: button(ns, pattern))
        count = re.search(r'共计\s*[丨|｜]\s*(\d+)\s*题', ''.join(n.text for n in nodes))
        return int(count[1]) if count else None, button(nodes, pattern)

    def back(self):
        for _ in range(2):
            page = self.wait(HOME, COVER, DETAIL, RESULT)
            if page == HOME:
                return
            _, nodes = self.ready([page], lambda ns: button(ns, '返回'))
            invoke(button(nodes, '返回'))
            self.wait(*({HOME, COVER, DETAIL, RESULT} - {page}))
        self.wait(HOME)

    def paper(self, count=None):
        url, nodes = self.ready([DETAIL], lambda ns: button(ns, '答题卡') or
                                any(n.kind == 'Edit' for n in ns))
        return url, parse(nodes, count)

    def process(self, cfg, solver):
        count = None
        if self.wait(COVER, DETAIL) == COVER:
            count, start = self.cover()
            invoke(start)
            self.wait(DETAIL)
        try:
            url, questions = self.paper(count)
            original = [q.data() for q in questions]
            def refresh():
                current, qs = self.paper(count)
                if current != url or [q.data() for q in qs] != original:
                    raise RuntimeError('试卷已变化，停止操作')
                return qs

            print(f'已识别 {len(questions)} 题，正在请求模型')
            answers = solver(questions, cfg)
            fill(refresh(), answers, refresh)
            print('全量校验通过')
            current, nodes = self.snapshot()
            if current != url:
                raise RuntimeError('页面已变化，停止操作')
            parse(nodes, len(questions))
            invoke(button(nodes, '答题卡'))
        except Unsafe as exc:
            print('跳过，未提交。', exc)
            self.back()
            return
        time.sleep(.8)
        current, nodes = self.ready([DETAIL], lambda ns: button(ns, '提交答案', True))
        if current != url or any(n.kind == 'Edit' for n in nodes):
            raise RuntimeError('答题卡页面异常，未提交')
        if cfg['auto_submit']:
            invoke(button(nodes, '提交答案', True))
        else:
            input('请在企业微信检查并手动点击「提交答案」，到达结果页或列表后按回车继续。')
        if self.wait(RESULT, HOME) == RESULT:
            try:
                _, nodes = self.ready([RESULT], lambda ns: any(
                    re.search(r'得分|成绩|\d+(?:\.\d+)?\s*分', n.text) for n in ns))
                line = ' '.join(n.text for n in nodes if n.kind == 'Text')
                score = re.search(r'(?:得分|成绩)\D{0,8}\d+(?:\.\d+)?|[\d.]+\s*分', line)
                print('结果页显示', score[0] if score else '未识别分数')
            except TimeoutError:
                print('已到达结果页，未识别分数')
            self.back()
