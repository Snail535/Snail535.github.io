# -*- coding: utf-8 -*-
"""为 PSY/PSN 59 期建夸克分享并写回 md/links（断点续跑）。

映射规则：
  PSY: issue YYMM + edition（summer→PSYSU，其余→PSYUK）
  PSN: PSN+YYMM；V9 三条特例按 file_name 识别
用法：
  DPY scripts/build_shares_pp_1223.py            # 建分享+写回
  DPY scripts/build_shares_pp_1223.py --status   # 只看状态
"""
import argparse, json, os, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONTENT = ROOT / "content" / "magazines"
LINKS = HERE / ".links_kv.json"
STATE = HERE / ".shares_pp_1223_state.json"

LOG_FILE = None


def log(m):
    line = "[%s] %s" % (time.strftime("%m-%d %H:%M:%S"), m)
    print(line, flush=True)
    if LOG_FILE:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def safe_write(path, text):
    try:
        path.write_text(text, encoding="utf-8")
    except PermissionError:
        tmp = path.with_name(path.name + f".tmp{os.getpid()}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)


def load_state():
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"done": {}, "failed": {}}


def save_state(st):
    safe_write(STATE, json.dumps(st, ensure_ascii=False, indent=1))


# 归档 MANUAL 表（V9 特例，与 杂志归档.py 一致）
MANUAL = {
    'Psychology_Now_-_Volume_9_1st_Edition_-_29_August_2024.pdf': 'PSN2408V9',
    'Psychology_Now_-_Volume_9_Revised_Edition_-_28_August_2025.pdf': 'PSN2508V9',
    'Psychology_Now_-_Volume_9_2nd_Revised_Edition_-_27_August_2026.pdf': 'PSN2608V9',
}


def cloud_name(slug, md_path, front):
    """md -> 云端 jpg 文件名。"""
    fname = front.get('file_name', '')
    if fname in MANUAL:
        return MANUAL[fname] + '.jpg'
    issue = front.get('issue', '')  # "2024-01" 或 "2024-12-19"
    ym = issue[2:4] + issue[5:7]    # 2401（带日期期次同样取年月）
    if slug == 'psychologies':
        ed = 'SU' if front.get('edition', '').lower() == 'summer' or '-summer' in md_path.name else 'UK'
        return 'PSY%s%s.jpg' % (ed, ym)
    return 'PSN%s.jpg' % ym


def frontmatter(text):
    m = re.match(r'^---\n(.*?)\n---', text, re.S)
    out = {}
    if not m:
        return out
    for line in m.group(1).splitlines():
        mm = re.match(r'^(\w+):\s*"?(.*?)"?\s*$', line)
        if mm:
            out[mm.group(1)] = mm.group(2)
    return out


def mark_md(md_path, cloud_name_):
    text = md_path.read_text(encoding="utf-8")
    if "has_download: true" not in text:
        if re.search(r"^download_url:", text, re.M):
            text = re.sub(r"^download_url:.*$", "has_download: true", text, count=1, flags=re.M)
        else:
            text = re.sub(r"^(download_pwd:.*)$", r"\1\nhas_download: true", text, count=1, flags=re.M)
    if re.search(r"^netdisk_file:", text, re.M):
        text = re.sub(r"^netdisk_file:.*$", f'netdisk_file: "{cloud_name_}"', text, count=1, flags=re.M)
    else:
        text = re.sub(r"^(download_pwd:.*)$",
                      lambda m: f'{m.group(1)}\nnetdisk_file: "{cloud_name_}"',
                      text, count=1, flags=re.M)
    safe_write(md_path, text)


def write_links_one(key, url):
    links = json.load(open(LINKS, encoding="utf-8"))
    links[key] = {"url": url, "pwd": ""}
    safe_write(LINKS, json.dumps(links, ensure_ascii=False, indent=1))
    bulk = [{"key": "i:" + k, "value": json.dumps(v, ensure_ascii=False)} for k, v in links.items()]
    safe_write(HERE / ".links_bulk.json", json.dumps(bulk, ensure_ascii=False, indent=0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()
    global LOG_FILE
    LOG_FILE = r"D:\WorkBuddyTmp\shares_pp_1223_%s.log" % time.strftime("%m%d_%H%M%S")
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    st = load_state()
    if args.status:
        log("已完成 %d，失败 %d" % (len(st["done"]), len(st["failed"])))
        for k, v in st["failed"].items():
            log("  FAIL %s %s" % (k, v))
        return

    # 组 PLAN：md -> (key, cloud jpg, md path, 年份)
    plan = []
    for slug, mag, root_dir in (("psychologies", "PSY", "PSY"), ("psychology-now", "PSN", "PSN")):
        for mp in sorted((CONTENT / slug).glob("*.md")):
            if mp.name == "_index.md":
                continue
            front = frontmatter(mp.read_text(encoding="utf-8"))
            cn = cloud_name(slug, mp, front)
            year = front.get('issue', '0000-00')[:4]
            key = slug + "-" + mp.name.replace(".md", "")
            plan.append((key, cn, mp, mag, year))
    log("PLAN %d 期" % len(plan))

    import repair_shares as rs
    q = rs.Quark()
    try:
        q.s.trust_env = False
    except Exception:
        pass

    # 预取每刊每年份目录的文件 fid 表
    fidmap = {}  # cloud name -> (fid, name)
    for mag, yset in (('PSY', {y for _, _, _, m, y in plan if m == 'PSY'}),
                      ('PSN', {y for _, _, _, m, y in plan if m == 'PSN'})):
        for y in sorted(yset):
            try:
                dir_fid = q.walk('新叶素材/月刊/%s/%s' % (mag, y))
            except Exception as e:
                log("walk 失败 %s/%s: %r" % (mag, y, e))
                continue
            for x in q.ls(dir_fid):
                if x['file_type'] == 1:
                    fidmap[x['file_name']] = (x['fid'], y)
            time.sleep(0.3)
    log("云端 fid 表 %d 个文件" % len(fidmap))

    ok = fail = 0
    for i, (key, cn, mp, mag, year) in enumerate(plan, 1):
        if key in st["done"]:
            continue
        try:
            if cn not in fidmap:
                raise RuntimeError("云端无文件 %s" % cn)
            fid, _ = fidmap[cn]
            sid = q.share_file(fid, cn)
            time.sleep(0.8)
            idx = q.share_index()
            r = idx.get(sid)
            if not r:
                time.sleep(3)
                idx = q.share_index()
                r = idx.get(sid)
            if not r:
                raise RuntimeError("索引未找到分享")
            pwd = r["pwd_id"]
            cnt = q.share_file_count(pwd)
            if cnt != 1:
                raise RuntimeError("文件数=%s" % cnt)
            url = "https://pan.quark.cn/s/" + pwd
            mark_md(mp, cn)
            write_links_one(key, url)
            st["done"][key] = {"url": url, "cloud": cn, "md": str(mp.relative_to(ROOT))}
            st["failed"].pop(key, None)
            save_state(st)
            ok += 1
            log("  %d/%d OK %s -> %s" % (i, len(plan), key, url))
        except Exception as exc:
            st["failed"][key] = str(exc)
            save_state(st)
            fail += 1
            log("  %d/%d FAIL %s %r" % (i, len(plan), key, exc))
        time.sleep(1.0)

    log("===== 结束：成功 %d，失败 %d =====" % (ok, fail))
    if st["failed"]:
        log("失败清单: " + ", ".join(st["failed"].keys()))


if __name__ == "__main__":
    main()
