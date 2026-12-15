import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys

from deepseek_solver import solve
from uia_client import Client, HOME, COVER, DETAIL


def config(args):
    cfg = json.loads(Path(__file__).with_name('config.json').read_text(encoding='utf-8-sig'))
    for key in ('auto_submit', 'include_makeup'):
        if type(cfg[key]) is not bool:
            raise ValueError(f'{key} 必须是 true 或 false')
    if type(cfg['batch_size']) is not int or cfg['batch_size'] < 1:
        raise ValueError('batch_size 必须为正整数')
    if not isinstance(cfg['ignore_courses'], list) or not all(
            isinstance(x, str) and x.strip() for x in cfg['ignore_courses']):
        raise ValueError('ignore_courses 应为课程关键词数组')
    cfg['api_key'] = (cfg['api_key'].strip()
                      or os.getenv('DASHSCOPE_API_KEY', '').strip()
                      or os.getenv('DEEPSEEK_API_KEY', '').strip())
    if not args.dry_run and not cfg['api_key']:
        raise ValueError('请打开同目录 config.json 填入 API Key，或设置 DASHSCOPE_API_KEY 后重试。')
    cfg['auto_submit'] |= args.auto_submit
    return cfg


def choose(total):
    while True:
        raw = input('回车全做，或输入序号如 1,2，输入 q 退出：').strip()
        if raw.lower() == 'q':
            return []
        if not raw:
            return range(total)
        try:
            indexes = list(dict.fromkeys(int(x)-1 for x in re.split('[,，]', raw)))
            if all(0 <= i < total for i in indexes):
                return indexes
        except ValueError:
            pass
        print('序号无效，请重输')


def main():
    parser = argparse.ArgumentParser(description='智慧课堂自动答题')
    parser.add_argument('--dry-run', action='store_true', help='只读，不调用 API、不操作界面')
    parser.add_argument('--auto-submit', action='store_true', help='本次自动提交')
    args = parser.parse_args()
    cfg = config(args)
    print('只读扫描' if args.dry_run else ('已启用自动提交' if cfg['auto_submit'] else '手动提交模式'))
    client = Client()
    page = client.wait()
    print('当前页面', '#' + page)
    if page == HOME:
        tasks, report = client.tasks_report(cfg)
        print(f'扫描到原始 {report["raw"]} 份，过滤后 {len(tasks)} 份')
        if report['reasons']:
            summary = '、'.join(f'{name} {count}' for name, count in
                                sorted(report['reasons'].items(), key=lambda kv: (-kv[1], kv[0])))
            print('过滤原因：' + summary)
        if report['ignored']:
            print('被忽略的课程：' + '、'.join(
                f'{course}（命中关键词「{word}」）' for course, word in report['ignored']))
        if tasks:
            print('序号\t标题\t课程\t类型\t截止日期\t状态')
            for i, t in enumerate(tasks, 1):
                print(i, t.title, t.course, t.category, t.deadline, '补交' if t.makeup else '', sep='\t')
        else:
            print('没有可作答的测试。')
            for title, course, category, why in report['skipped'][:20]:
                print(' ', title, course, category, '、'.join(why), sep=' | ')
            print('提示：只扫描「未完成」标签页，其他标签页请先在页面切换；'
                  '如需包含 ignore_courses 中的课程，修改 config.json 后重试。')
        if args.dry_run or not tasks:
            return
        for index in choose(len(tasks)):
            task = tasks[index]
            print('正在处理', task.title, task.course)
            if client.open_task(task, cfg):
                client.process(cfg, solve)
    elif page in (COVER, DETAIL):
        if not args.dry_run:
            client.process(cfg, solve)
        elif page == COVER:
            print('封面题数', client.cover()[0] or '未知')
        else:
            questions = client.paper()[1]
            print(len(questions), '题', dict(Counter(q.kind for q in questions)))
    else:
        raise RuntimeError('请打开作业列表、测试封面或答题页后重试')


if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit('已停止')
    except Exception as exc:
        sys.exit(f'已停止。{exc}')
