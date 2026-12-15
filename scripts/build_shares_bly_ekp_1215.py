# -*- coding: utf-8 -*-
"""为 12-15 新增 BLY/EKP 58 期建夸克分享并写回 md/links。
逐期即时写回（每建成一个分享立刻落盘），中断可续跑、不丢进度。
用法：
    DPY scripts/build_shares_1214b.py            # 建分享+校验+逐期写回
    DPY scripts/build_shares_1214b.py --status   # 只看当前状态
"""
import argparse, json, os, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONTENT = ROOT / "content" / "magazines"
LINKS = HERE / ".links_kv.json"
STATE = HERE / ".shares_bly_ekp_1215_state.json"

PLAN = [
    ("BLY044", "bluey/2024-01-issue-044.md"),
    ("BLY045", "bluey/2024-02-issue-045.md"),
    ("BLY046", "bluey/2024-02-issue-046.md"),
    ("BLY056", "bluey/2025-01-issue-056.md"),
    ("BLY057", "bluey/2025-02-issue-057.md"),
    ("BLY058", "bluey/2025-03-issue-058.md"),
    ("BLY059", "bluey/2025-04-issue-059.md"),
    ("BLY060", "bluey/2025-05-issue-060.md"),
    ("BLY061", "bluey/2025-06-issue-061.md"),
    ("BLY062", "bluey/2025-07-issue-062.md"),
    ("BLY063", "bluey/2025-08-issue-063.md"),
    ("BLY064", "bluey/2025-09-issue-064.md"),
    ("BLY065", "bluey/2025-10-issue-065.md"),
    ("BLY066", "bluey/2025-05-issue-066.md"),
    ("BLY067", "bluey/2025-12-issue-067.md"),
    ("BLY068", "bluey/2026-01-issue-068.md"),
    ("BLY069", "bluey/2026-05-issue-069.md"),
    ("BLY070", "bluey/2026-03-issue-070.md"),
    ("BLY071", "bluey/2026-04-issue-071.md"),
    ("BLY072", "bluey/2026-05-issue-072.md"),
    ("BLY073", "bluey/2026-06-issue-073.md"),
    ("BLY074", "bluey/2026-07-issue-074.md"),
    ("BLY075", "bluey/2026-08-issue-075.md"),
    ("BLY076", "bluey/2026-09-issue-076.md"),
    ("BLY077", "bluey/2026-10-issue-077.md"),
    ("BLY078", "bluey/2026-11-issue-078.md"),
    ("BLY079", "bluey/2026-12-issue-079.md"),
    ("EKP111", "eco-kids-planet/2024-01-issue-111.md"),
    ("EKP112", "eco-kids-planet/2024-02-issue-112.md"),
    ("EKP113", "eco-kids-planet/2024-03-issue-113.md"),
    ("EKP114", "eco-kids-planet/2024-04-issue-114.md"),
    ("EKP115", "eco-kids-planet/2024-05-issue-115.md"),
    ("EKP116", "eco-kids-planet/2024-06-issue-116.md"),
    ("EKP119", "eco-kids-planet/2024-09-issue-119.md"),
    ("EKP120", "eco-kids-planet/2024-10-issue-120.md"),
    ("EKP121", "eco-kids-planet/2024-11-issue-121.md"),
    ("EKP122", "eco-kids-planet/2024-12-issue-122.md"),
    ("EKP123", "eco-kids-planet/2025-01-issue-123.md"),
    ("EKP124", "eco-kids-planet/2025-02-issue-124.md"),
    ("EKP125", "eco-kids-planet/2025-03-issue-125.md"),
    ("EKP126", "eco-kids-planet/2025-04-issue-126.md"),
    ("EKP127", "eco-kids-planet/2025-05-issue-127.md"),
    ("EKP128", "eco-kids-planet/2025-06-issue-128.md"),
    ("EKP129", "eco-kids-planet/2025-07-issue-129.md"),
    ("EKP132", "eco-kids-planet/2025-10-issue-132.md"),
    ("EKP133", "eco-kids-planet/2025-11-issue-133.md"),
    ("EKP134", "eco-kids-planet/2025-12-issue-134.md"),
    ("EKP135", "eco-kids-planet/2026-01-issue-135.md"),
    ("EKP136", "eco-kids-planet/2026-02-issue-136.md"),
    ("EKP137", "eco-kids-planet/2026-03-issue-137.md"),
    ("EKP138", "eco-kids-planet/2026-04-issue-138.md"),
    ("EKP139", "eco-kids-planet/2026-05-issue-139.md"),
    ("EKP140", "eco-kids-planet/2026-06-issue-140.md"),
    ("EKP141", "eco-kids-planet/2026-07-issue-141.md"),
    ("EKP143", "eco-kids-planet/2026-09-issue-143.md"),
    ("EKP144", "eco-kids-planet/2026-10-issue-144.md"),
    ("EKP145", "eco-kids-planet/2026-11-issue-145.md"),
    ("EKP146", "eco-kids-planet/2026-12-issue-146.md"),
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
    LOG_FILE = r"D:\WorkBuddyTmp\shares_bly_ekp_1215_%s.log" % time.strftime("%m%d_%H%M%S")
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
                # 索引可能滞后，直接重试一次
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