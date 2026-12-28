# -*- coding: utf-8 -*-
"""为 2026-12-28 新期 27 期建夸克分享并写回 md / links / KV（断点续跑）。

用法：
    DPY scripts/build_shares_new_1228.py            # 建分享 + 写回
    DPY scripts/build_shares_new_1228.py --status   # 只看状态
"""
import argparse, json, os, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONTENT = ROOT / "content" / "magazines"
LINKS = HERE / ".links_kv.json"
STATE = HERE / ".shares_new_1228_state.json"
JOBS = Path(r"C:/Users/WanQian/WorkBuddy/WanQian/mag-download/.tmp/jobs_new_1228.json")

def log(m):
    print("[%s] %s" % (time.strftime("%m-%d %H:%M:%S"), m), flush=True)

def safe_write(path, text):
    try:
        path.write_text(text, encoding="utf-8")
    except PermissionError:
        tmp = path.with_name(path.name + ".tmp%d" % os.getpid())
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

def build_plan():
    sys.path.insert(0, r"E:\Document\Python程序\其他")
    import 杂志归档 as m
    pdfs = {os.path.normcase(os.path.normpath(j["out"])): j["title"]
            for j in json.load(open(JOBS, encoding="utf-8"))}
    items, _ = m.collect()
    by_name = {it["name"]: it["stem"] for it in items
               if os.path.normcase(os.path.normpath(it["pdf"])) in pdfs}
    plan = []
    for p in sorted(CONTENT.glob("*/*.md")):
        if p.name == "_index.md":
            continue
        text = p.read_text(encoding="utf-8")
        mf = re.search(r'^file_name: "(.*?)"', text, re.M)
        if not mf or mf.group(1) not in by_name:
            continue
        if "netdisk_file:" in text:
            continue
        plan.append((by_name[mf.group(1)] + ".jpg", p.relative_to(ROOT).as_posix()))
    return plan

def mark_md(md_path, cloud_name):
    text = md_path.read_text(encoding="utf-8")
    if "has_download: true" not in text:
        if re.search(r"^download_url:", text, re.M):
            text = re.sub(r"^download_url:.*$", "has_download: true", text, count=1, flags=re.M)
        else:
            text = re.sub(r"^(download_pwd:.*)$", r"\1\nhas_download: true", text, count=1, flags=re.M)
    if re.search(r"^netdisk_file:", text, re.M):
        text = re.sub(r"^netdisk_file:.*$", 'netdisk_file: "%s"' % cloud_name, text, count=1, flags=re.M)
    else:
        text = re.sub(r"^(download_pwd:.*)$",
                      lambda mm: '%s\nnetdisk_file: "%s"' % (mm.group(1), cloud_name),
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
    plan = build_plan()
    st = load_state()
    if args.status:
        log("已完成 %d / %d" % (len(st["done"]), len(plan)))
        for k, v in st["failed"].items():
            log("FAIL %s %s" % (k, v))
        return
    tree = json.load(open(HERE / ".cloud_tree.json", encoding="utf-8"))
    cloud = {e["name"]: e for e in tree}
    import repair_shares as rs
    q = rs.Quark()
    try:
        q.s.trust_env = False
    except Exception:
        pass
    log("开始建分享，共 %d 期（已完成 %d）" % (len(plan), len(st["done"])))
    for i, (cname, mdrel) in enumerate(plan, 1):
        key = mdrel[:-3].replace("/", "-")
        if key in st["done"]:
            continue
        mp = ROOT / mdrel
        try:
            rec = cloud[cname]
            sid = q.share_file(rec["fid"], cname)
            time.sleep(0.7)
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
            mark_md(mp, cname)
            write_links_one(key, url)
            st["done"][key] = {"url": url, "share_id": sid, "cloud": cname, "md": mdrel}
            st["failed"].pop(key, None)
            save_state(st)
            log("  %d/%d OK %s -> %s" % (i, len(plan), key, url))
        except Exception as exc:
            st["failed"][key] = repr(exc)
            save_state(st)
            log("  %d/%d FAIL %s %r" % (i, len(plan), key, exc))
        time.sleep(0.8)
    log("===== 结束：成功 %d / %d，失败 %d =====" % (len(st["done"]), len(plan), len(st["failed"])))

if __name__ == "__main__":
    main()
