# -*- coding: utf-8 -*-
"""为 12-14 新增 17 期建夸克分享并写回 md/links。"""
import json, os, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONTENT = ROOT / "content" / "magazines"
LINKS = HERE / ".links_kv.json"
OUT = HERE / ".new_shares_1214.json"

# (stem, md相对路径)
PLAN = [
    ("ATLUS2701", "the-atlantic/2027-01-usa.md"),
    ("BOULI2611", "boudoir-inspiration/2026-11-lingerie-inspiration.md"),
    ("ECOUS261205", "economist/2026-12-05-usa.md"),
    ("FORAS2610", "forbes/2026-10-asia.md"),
    ("FORME2610", "forbes/2026-10-middle-east.md"),
    ("MCE2612", "mece-magazine/2026-12.md"),
    ("NS261205", "new-scientist/2026-12-05.md"),
    ("NYK261207", "new-yorker/2026-12-07.md"),
    ("PAUS2612", "pleinair/2027-01.md"),
    ("PC2612", "purple-candy/2026-12.md"),
    ("RDGAU2612", "readers-digest/2027-01-australia.md"),
    ("SCA2610", "scientific-american/2026-10.md"),
    ("SCIUS261203", "science/2026-12-03.md"),
    ("TIMUS261207", "time/2026-12-07-usa.md"),
    ("WJK261205", "the-week-junior/2026-12-05-uk.md"),
    ("WOE2612", "what-on-earth/2026-12.md"),
    ("WR2701", "writing-magazine/2027-01.md"),
]


def safe_write(path, text):
    try:
        path.write_text(text, encoding="utf-8")
    except PermissionError:
        tmp = path.with_name(path.name + f".tmp{os.getpid()}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)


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


def main():
    ap = __import__("argparse").ArgumentParser()
    ap.add_argument("--apply-only", action="store_true")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    if args.apply_only:
        data = json.load(open(OUT, encoding="utf-8"))
        n = 0
        for it in data["done"]:
            mark_md(Path(it["md_path"]), it["cloud"].rsplit("/", 1)[1])
            n += 1
        links = json.load(open(LINKS, encoding="utf-8"))
        for it in data["done"]:
            links[it["key"]] = {"url": it["url"], "pwd": ""}
        safe_write(LINKS, json.dumps(links, ensure_ascii=False, indent=1))
        bulk = [{"key": "i:" + k, "value": json.dumps(v, ensure_ascii=False)} for k, v in links.items()]
        safe_write(HERE / ".links_bulk.json", json.dumps(bulk, ensure_ascii=False, indent=0))
        print(f"[apply-only] 写回 md {n} 条、links 共 {len(links)} 条")
        return

    tree = json.load(open(HERE / ".cloud_tree.json", encoding="utf-8"))
    cloud = {e["name"]: e for e in tree}

    import repair_shares as rs
    q = rs.Quark()
    try:
        q.s.trust_env = False
    except Exception:
        pass

    done, failed = [], []
    for i, (stem, mdrel) in enumerate(PLAN, 1):
        cname = stem + ".jpg"
        mp = CONTENT / mdrel
        key = mdrel.replace(".md", "").replace("/", "-")
        try:
            rec = cloud[cname]
            fid = rec["fid"]
            sid = q.share_file(fid, cname)
            done.append({"key": key, "share_id": sid, "cloud": rec["dir"] + "/" + cname,
                         "md_path": str(mp)})
            print(f"  {i}/{len(PLAN)} 建分享 {key} -> {sid}", flush=True)
        except Exception as exc:
            failed.append({"key": key, "error": str(exc)})
            print(f"  {i}/{len(PLAN)} FAIL {key} {exc}", flush=True)
        time.sleep(1.2)

    print("\n校验…")
    idx = q.share_index()
    ok = []
    for it in done:
        rec = idx.get(it["share_id"])
        if not rec:
            failed.append({"key": it["key"], "error": "列表找不到分享"})
            continue
        try:
            cnt = q.share_file_count(rec["pwd_id"])
        except Exception as exc:
            failed.append({"key": it["key"], "error": f"校验失败 {exc}"})
            continue
        if cnt != 1:
            failed.append({"key": it["key"], "error": f"文件数{cnt}"})
            continue
        it["url"] = f"https://pan.quark.cn/s/{rec['pwd_id']}"
        ok.append(it)
        time.sleep(0.3)

    safe_write(OUT, json.dumps({"done": ok, "failed": failed}, ensure_ascii=False, indent=1))
    print(f"\n成功 {len(ok)}，失败 {len(failed)} -> {OUT}")


if __name__ == "__main__":
    main()
