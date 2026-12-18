# -*- coding: utf-8 -*-
"""为 12-18 freemagazinespdf 批次 10 期建夸克分享并写回 md/links。
逐期即时写回（每建成一个分享立刻落盘），中断可续跑、不丢进度。
用法：
    DPY scripts/build_shares_updates_1217.py            # 建分享+校验+逐期写回
    DPY scripts/build_shares_updates_1217.py --status   # 只看当前状态
"""
import argparse, json, os, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONTENT = ROOT / "content" / "magazines"
LINKS = HERE / ".links_kv.json"
STATE = HERE / ".shares_updates_1218_state.json"

PLAN = [
    ("ECOWA27", "economist/2026-12-world-ahead.md"),
    ("FORUS2701", "forbes/2027-01-usa.md"),
    ("FORAF2701", "forbes/2027-01-africa.md"),
    ("GUWUK261204", "guardian-weekly/2026-12-04.md"),
    ("GUWUK261211", "guardian-weekly/2026-12-11.md"),
    ("LPAUK2702", "leisure-painter-the-artist/2027-02.md"),
    ("NS261219", "new-scientist/2026-12-19-international.md"),
    ("NYK261221", "new-yorker/2026-12-21.md"),
    ("SCIUS261210", "science/2026-12-10.md"),
    ("WJS2612X", "the-week-junior-science-nature/2026-12-christmas.md"),
]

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


def mark_md(md_path, cloud_name):
    text = md_path.read_text(encoding="utf-8")
    if "has_download: true" not in text:
        if re.search(r"^download_url:", text, re.M):
            text = re.sub(r"^download_url:.*$", "has_download: true", text, count=1, flags=re.M)
        else:
            text = re.sub(r"^(download_pwd:.*)$", r"\1\nhas_download: true", text, count=1, flags=re.M)
    if re.search(r"^netdisk_file:", text, re.M):
        text = re.sub(r"^netdisk_file:.*$", f'netdisk_file: "{cloud_name}"', text, count=1, flags=re.M)
    else:
        text = re.sub(r"^(download_pwd:.*)$",
                      lambda m: f'{m.group(1)}\nnetdisk_file: "{cloud_name}"',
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
    LOG_FILE = r"D:\WorkBuddyTmp\shares_updates_1218_%s.log" % time.strftime("%m%d_%H%M%S")
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    st = load_state()
    if args.status:
        log("已完成 %d / %d" % (len(st["done"]), len(PLAN)))
        for k, v in st["done"].items():
            log("  OK %s -> %s" % (k, v["url"]))
        for k, v in st["failed"].items():
            log("  FAIL %s %s" % (k, v))
        return

    tree = json.load(open(HERE / ".cloud_tree.json", encoding="utf-8"))
    cloud = {e["name"]: e for e in tree}

    import repair_shares as rs
    q = rs.Quark()
    try:
        q.s.trust_env = False
    except Exception:
        pass
    log("Quark 就绪，开始建分享（已完成 %d 期可跳过）" % len(st["done"]))

    for i, (stem, mdrel) in enumerate(PLAN, 1):
        cname = stem + ".jpg"
        key = mdrel.replace(".md", "").replace("/", "-")
        if key in st["done"]:
            log("  %d/%d 跳过（已完成）%s" % (i, len(PLAN), key))
            continue
        mp = CONTENT / mdrel
        try:
            rec = cloud[cname]
            sid = q.share_file(rec["fid"], cname)
            log("  %d/%d 建分享 %s -> %s" % (i, len(PLAN), key, sid))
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
            mark_md(mp, cname)
            write_links_one(key, url)
            st["done"][key] = {"url": url, "share_id": sid, "cloud": cname, "md": mdrel}
            st["failed"].pop(key, None)
            save_state(st)
            log("    OK %s 已写回 md+KV" % url)
        except Exception as exc:
            st["failed"][key] = str(exc)
            save_state(st)
            log("    FAIL %s %r" % (key, exc))
        time.sleep(1.0)

    log("===== 结束：成功 %d / %d，失败 %d =====" % (len(st["done"]), len(PLAN), len(st["failed"])))
    if st["failed"]:
        log("失败清单: " + ", ".join(st["failed"].keys()))


if __name__ == "__main__":
    main()
