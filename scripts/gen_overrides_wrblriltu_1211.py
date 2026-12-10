# -*- coding: utf-8 -*-
"""为 WR/BLR/ILU 三刊 93 期生成 issue_overrides.yaml 条目。

PDF 文件名 -> (date, key, label, cloud)：
  WR/BLR: Writing_03_2024 / Writing_Magazine_-_January_2024 -> 2024-03 / 2024-01
  ILU:    I_Love_Unicorns_-_Issue_46_2024 -> 期号 46（双周刊，按年份内顺序推月份）
  ILU 特期: I_Love_Unicorns_-_11_April_2024 -> 2024-04-11
只生成目标刊、且尚未在 overrides 中出现的条目。
"""
import os
import re
from pathlib import Path

ROOT = Path(r'E:\BlogWork\myblog')
SRC = Path(r'E:\迅雷下载\英文杂志\原文档')
OV = ROOT / 'data' / 'issue_overrides.yaml'

MONTHS = {
    'january': 1, 'february': 2, 'march': 3, 'april': 4, 'may': 5, 'june': 6,
    'july': 7, 'august': 8, 'september': 9, 'october': 10, 'november': 11, 'december': 12,
}
CLOUD = {
    'WR': ('月刊', 'WR', 'WR'),
    'BLR': ('月刊', 'BLR', 'BLR'),
    'ILU': ('月刊', 'ILU', 'ILU'),
}


def parse_pdf(abbr, rel):
    """返回 (date, key, label, cloud_rel)。rel 形如 2024/Writing_03_2024.pdf"""
    fn = rel.split('/')[-1]
    stem = fn[:-4]
    year_m = re.search(r'(20\d{2})', stem)
    year = int(year_m.group(1)) if year_m else None
    assert year, rel
    cloud_kind, cloud_mag, prefix = CLOUD[abbr]

    # ILU 特期：11_April_2024
    if abbr == 'ILU':
        day_m = re.search(r'(\d{1,2})_([A-Za-z]+)_(20\d{2})', stem)
        iss_m = re.search(r'Issue[_ ]?(\d+)', stem, re.I)
        if day_m:
            d, mon_s, y = int(day_m.group(1)), day_m.group(2).lower(), int(day_m.group(3))
            mo = MONTHS[mon_s]
            date = f'{y}-{mo:02d}-{d:02d}'
            key = f'{y}-{mo:02d}-{d:02d}'
            label = f'{y} 年 {mo} 月 {d} 日'
            cloud = f'外文期刊/{cloud_kind}/{cloud_mag}/{y}/{prefix}{y%100:02d}{mo:02d}{d:02d}.jpg'
            return date, key, label, cloud
        if iss_m:
            no = int(iss_m.group(1))
            key = f'{year}-issue-{no}'
            label = f'{year} 年 · Issue {no}'
            # 双周刊：该年内按期号顺序推月份；date/cloud 稍后统一填，这里给占位
            return f'{year}-01', key, label, None
        return None

    # WR / BLR：优先英文月名，其次数字月
    mon = None
    for name, num in MONTHS.items():
        if re.search(rf'_{name}_', stem, re.I) or re.search(rf'-{name}_', stem, re.I):
            mon = num
            break
    if mon is None:
        # 数字月：Writing_03_2024 / Booklist_Reader_02_2024
        dm = re.search(r'_(\d{1,2})_20\d{2}', stem)
        if dm:
            mon = int(dm.group(1))
    if mon is None:
        return None
    date = f'{year}-{mon:02d}'
    key = f'{year}-{mon:02d}'
    label = f'{year} 年 {mon} 月刊'
    cloud = f'外文期刊/{cloud_kind}/{cloud_mag}/{year}/{prefix}{year%100:02d}{mon:02d}.jpg'
    return date, key, label, cloud


def main():
    # 读已有 overrides 键，避免重复
    existing = set()
    text = OV.read_text(encoding='utf-8')
    for m in re.finditer(r'^"([^"]+)":', text, re.M):
        existing.add(m.group(1))

    entries = []  # (rel, date, key, label, cloud)
    for abbr, slug in [('WR', 'writing-magazine'), ('BLR', 'booklist-reader'), ('ILU', 'i-love-unicorns')]:
        base = SRC / abbr
        rels = []
        for ydir in sorted(base.iterdir()):
            if not ydir.is_dir():
                continue
            for pdf in sorted(ydir.glob('*.pdf')):
                rels.append(f'{abbr}/{ydir.name}/{pdf.name}')

        # ILU 期号刊：先收集本年 issue 列表，按顺序推月份（双周刊，1月上半月起，每期约14天）
        year_issues = {}
        for rel in rels:
            fn = rel.split('/')[-1]
            m = re.search(r'Issue[_ ]?(\d+)', fn, re.I)
            ym = re.search(r'(20\d{2})', fn)
            if m and ym:
                year_issues.setdefault(int(ym.group(1)), []).append(int(m.group(1)))

        for rel in rels:
            if rel in existing:
                continue
            got = parse_pdf(abbr, rel)
            if not got:
                print('  [无法解析]', rel)
                continue
            date, key, label, cloud = got
            fn = rel.split('/')[-1]
            ym = re.search(r'(20\d{2})', fn)
            year = int(ym.group(1))
            if cloud is None and abbr == 'ILU':
                # 双周刊：期号在本年序列里的位置 -> 月份（每两期约一个月）
                no = int(re.search(r'Issue[_ ]?(\d+)', fn, re.I).group(1))
                idx = year_issues[year].index(no)
                mon = min(12, 1 + idx // 2)
                date = f'{year}-{mon:02d}'
                key = f'{year}-{mon:02d}-issue-{no}'
                label = f'{year} 年 {mon} 月 · Issue {no}'
                cloud = f'外文期刊/月刊/ILU/{year}/ILU{no:03d}.jpg'
            entries.append((rel, date, key, label, cloud))

    # 追加到 overrides 末尾
    block = '\n\n# ===== 2026-12-11 新增三刊 WR/BLR/ILU（93 期，脚本 gen_overrides_wrblriltu_1211.py 生成） =====\n'
    for rel, date, key, label, cloud in entries:
        block += f'\n"{rel}":\n  date: "{date}"\n  key: "{key}"\n  label: "{label}"\n  cloud: "{cloud}"\n'
    with open(OV, 'a', encoding='utf-8') as f:
        f.write(block)
    print(f'已追加 {len(entries)} 条 override')


if __name__ == '__main__':
    main()
