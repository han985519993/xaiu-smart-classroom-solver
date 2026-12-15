import io
import json
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch, Mock

import main
from uia_client import Node, Unsafe, fill, parse, scan, scan_report, Client, DETAIL
from deepseek_solver import solve

ROOT = Path(os.getenv('DUMP_DIR') or Path(__file__).with_name('samples'))
CFG = json.loads(Path(__file__).with_name('config.example.json').read_text(encoding='utf8'))


def sample(name):
    path = ROOT / (name + '_dump.txt')
    if not path.is_file():
        raise unittest.SkipTest(
            f'缺少界面快照样本 {path}；请把 marx2_dump.txt、dianzhuang_dump.txt 放进 samples/ 目录，'
            '或用环境变量 DUMP_DIR 指定所在目录')
    lines = path.read_text(encoding='utf-8-sig').splitlines()
    return [Node(*line.split(' | ', 1)) for line in lines if line.strip()]


def compact(s):
    return ''.join(s.split())


def listing():
    lines = ['2026-11-10 7份作业']
    for title, course, typ, flag in [
            ('测试', '原理', '课后测试', ''), ('P107', '电装', '课前测试', '补交作业'),
            ('测试', '大学英语1', '课后测试', ''), ('过期', '原理', '课后测试', '已过期'),
            ('视频作业', '电装', '测试', ''), ('测试', '电装', '课中作业', ''),
            ('图片上传', '电装', '测试', '')]:
        lines.extend([title, course, '| '+typ+' | 教师', '截止日期: 2026-12-31', flag])
    return [Node('Text', x) for x in lines]


class Tests(unittest.TestCase):
    def test_marx(self):
        ns = sample('marx2')
        qs = parse(ns)
        self.assertEqual([q.number for q in qs], list(range(1, 73)))
        self.assertEqual([q.kind for q in qs], ['判断']*22+['单选']*32+['多选']*18)
        # 从原始文本独立分段，逐题核对题干、每个选项和全部文字。
        raw = '\n'.join(n.text for n in ns if n.kind == 'Text').split('答题卡')[0]
        chunks = re.split(r'(?m)^\d+\. （[\d.]+分）$', raw)[1:]
        self.assertEqual(len(chunks), 72)
        for q, chunk in zip(qs, chunks):
            parts = re.split(r'[ABCD][.、]', chunk)
            self.assertTrue(q.stem)
            self.assertEqual(compact(q.stem), compact(parts[0]))
            if q.number <= 22:
                self.assertEqual(q.options, {'对':'对', '错':'错'})
            else:
                self.assertEqual(list(q.options), list('ABCD'))
                self.assertEqual(list(map(compact, q.options.values())), list(map(compact, parts[1:])))

    def test_electronics(self):
        ns = sample('dianzhuang')
        qs = parse(ns)
        self.assertEqual([q.number for q in qs], list(range(1, 21)))
        for i, q in enumerate(qs):
            self.assertEqual(q.kind, '单选')
            self.assertEqual(q.stem, ns[11+10*i].text)
            self.assertEqual(q.options, {k: ns[13+10*i+2*j].text[2:]
                                         for j, k in enumerate('ABCD')})

    def test_unsafe(self):
        ns = sample('marx2')
        for bad in (ns+[Node('Edit','')], ns+[Node('Image','')], ns[:12]+ns[13:],
                    ns+[Node('Text','上传附件')], ns[:14]):
            with self.assertRaises(Unsafe):
                parse(bad)
        with self.assertRaises(Unsafe):
            parse(ns, 71)

    def test_filters(self):
        self.assertEqual([t.title for t in scan(listing(), CFG)], ['测试','P107'])
        self.assertEqual([t.title for t in scan(listing(), dict(CFG, include_makeup=False))], ['测试'])

    def test_report(self):
        tasks, report = scan_report(listing(), CFG)
        self.assertEqual(len(tasks), 2)
        self.assertEqual(report['raw'], 7)
        self.assertEqual(report['reasons'], {'类型非测试': 1, '课程被忽略': 1,
                                             '已过期': 1, '上传/图片/视频类': 2})
        self.assertEqual(report['ignored'], [('大学英语1', '大学英语')])
        self.assertEqual([row[0] for row in report['skipped']], ['测试', '过期', '视频作业', '测试', '图片上传'])

    def test_badge(self):
        lines = ['2026-12-08 1份作业', '标题', 'NEW', '电装', '| 课中测试 | 教师',
                 '截止日期: 2026-12-19']
        [task] = scan([Node('Text', x) for x in lines], CFG)
        self.assertEqual((task.course, task.category), ('电装', '课中测试'))

    # 本仓库不随包提供 config.json（内含真实密钥），因此这里直接用 config.example.json 的内容
    # 顶替配置加载，用例关注的仍然是 --dry-run 不会调用 API、也不会点击界面。
    @patch('main.config', return_value=CFG)
    @patch('main.solve')
    @patch('uia_client.invoke')
    def test_dry(self, invoke, solver, _config):
        with patch.object(Client, '__init__', return_value=None), patch.object(
                Client, 'url', return_value='#/HomeWork'), patch.object(
                Client, 'snapshot', return_value=('#/HomeWork', listing())), patch(
                'sys.argv', ['main.py','--dry-run','--auto-submit']):
            main.main()
        invoke.assert_not_called()
        solver.assert_not_called()

    @patch('deepseek_solver.time.sleep')
    @patch('deepseek_solver.request.urlopen')
    def test_api(self, post, sleep):
        def response(num):
            return io.BytesIO(json.dumps({'choices':[{'message':{'content':
                json.dumps({'answers':{str(num):'对'}})}}]}).encode())
        post.side_effect = [OSError(), io.BytesIO(b'!'), response(1), response(2)]
        self.assertEqual(solve(parse(sample('marx2'))[:2], dict(CFG, batch_size=1)),
                         {'1':{'对'}, '2':{'对'}})
        self.assertEqual(post.call_count, 4)

    @patch('uia_client.time.sleep')
    def test_retry(self, sleep):
        q = parse(sample('marx2'))[-1]
        q.controls = {k:Mock() for k in q.options}
        for k, el in q.controls.items():
            el.get_toggle_state.return_value = int(k == 'B')
        a = q.controls['A']
        a.get_toggle_state.side_effect = [0, 0, 0, 1]
        fill([q], {'72':{'A','B'}}, lambda:[q])
        self.assertEqual(a.toggle.call_count, 2)
        q.controls['B'].toggle.assert_not_called()

    @patch('uia_client.invoke')
    @patch('uia_client.time.sleep')
    def test_no_submit_on_error(self, sleep, invoke):
        client = Mock()
        client.wait.return_value = DETAIL
        q = parse(sample('marx2'))[0]
        q.controls = {k:Mock() for k in q.options}
        for el in q.controls.values():
            el.is_selected.return_value = False
        client.paper.return_value = ('#/DoTestDetails', [q])
        Client.process(client, dict(CFG, auto_submit=True), lambda *_:{'1':{'对'}})
        client.back.assert_called_once()
        invoke.assert_not_called()


if __name__ == '__main__':
    unittest.main()
