# -*- coding: utf-8 -*-
"""为 12-07 新增 10 期（BBW/FTN/GUW/MAX/MM/NG/NS/PLB/SCA/SCI） 建夸克分享并写回 md/links。
stem 来源：归档脚本 collect() 的 (name -> stem) 映射，绝对可靠。
"""
import argparse, json, os, re, sys, time, importlib.util
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONTENT = ROOT / "content" / "magazines"
LINKS = HERE / ".links_kv.json"
TREE = HERE / ".cloud_tree.json"
OUT = HERE / ".new_shares_1207.json"

MAGS = {
    "BBW": "bloomberg-businessweek",
    "FTN": "fortune",
    "GUW": "guardian-weekly",
    "MAX": "maxim",
    "MM": "modelsmania",
    "NG": "national-geographic",
    "NS": "new-scientist",
    "PLB": "playboy",
    "SCA": "scientific-american",
    "SCI": "science",
}
KIND = {"BBW": "月刊", "FTN": "月刊", "GUW": "周刊", "MAX": "月刊", "MM": "月刊",
        "NG": "月刊", "NS": "周刊", "PLB": "月刊", "SCA": "月刊", "SCI": "周刊"}
ARCHIVE = Path(r"E:\Document\Python程序\其他\杂志归档.py")


def load_archive_mod():
    spec = importlib.util.spec_from_file_location("archive_mod", str(ARCHIVE))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def safe_write(path, text):
    try:
        path.write_text(text, encoding="utf-8")
    except PermissionError:
        tmp = path.with_name(path.name + f".tmp{os.getpid()}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)


def build_map():
    mod = load_archive_mod()
    items, _ = mod.collect()
    by_name = {}
    for it in items:
        if it["mag"] in MAGS:
            by_name.setdefault(it["name"], []).append(it)
    mp = {}
    try:
        have = set(json.load(open(LINKS, encoding="utf-8")))
    except Exception:
        have = set()
    for abbr, slug in MAGS.items():
        for md in sorted((CONTENT / slug).glob("*.md")):
            if md.name == "_index.md":
                continue
            text = md.read_text(encoding="utf-8")
            mm = re.search(r'^file_name:\s*"?(.*?)"?\s*$', text, re.M)
            if not mm:
                print("  [缺file_name]", md.name)
                continue
            fname = mm.group(1)
            cands = [it for it in by_name.get(fname, []) if it["mag"] == abbr]
            if not cands:
                print("  [无stem]", fname)
                continue
            it = cands[0]
            key = f"{slug}-{md.stem}"
            if key in have:
                continue
            mp[key] = {"md": md, "fname": fname, "abbr": abbr,
                       "stem": it["stem"], "seed": it["seed"]}
    return mp


def check_tree(mp):
    tree = json.load(open(TREE, encoding="utf-8"))
    have = {(r["dir"], r["name"]) for r in tree}
    missing = []
    for k, v in mp.items():
        found = False
        for d, n in have:
            if n == v["stem"] + ".jpg" and f"/{v['abbr']}/" in d + "/":
                found = True
                break
        if not found:
            missing.append(k)
    return missing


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


def write_back(ok):
    n = 0
    for it in ok:
        mark_md(Path(it["md_path"]), it["cloud"].rsplit("/", 1)[1])
        n += 1
    links = json.load(open(LINKS, encoding="utf-8"))
    for it in ok:
        links[it["key"]] = {"url": it["url"], "pwd": ""}
    safe_write(LINKS, json.dumps(links, ensure_ascii=False, indent=1))
    bulk = [{"key": "i:" + k, "value": json.dumps(v, ensure_ascii=False)} for k, v in links.items()]
    safe_write(HERE / ".links_bulk.json", json.dumps(bulk, ensure_ascii=False, indent=0))
    print(f"[apply] 写回 md {n} 条、links 共 {len(links)} 条")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--apply-only", action="store_true")
    ap.add_argument("--delay", type=float, default=1.2)
    ap.add_argument("--map-only", action="store_true")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if args.apply_only:
        data = json.load(open(OUT, encoding="utf-8"))
        write_back(data["done"])
        return
    mp = build_map()
    print("待处理", len(mp), "期")
    if args.map_only:
        for k, v in sorted(mp.items()):
            print(" ", k, v["abbr"], v["fname"], v["stem"])
        return
    missing = check_tree(mp)
    for m in missing[:30]:
        print("  [缺]", m)
    if missing:
        print(f"云盘缺 {len(missing)} 个，先不建分享")
        return
    import repair_shares as rs
    q = rs.Quark()
    try:
        q.s.trust_env = False
    except Exception:
        pass
    tree = json.load(open(TREE, encoding="utf-8"))
    done, failed = [], []
    for i, (k, v) in enumerate(sorted(mp.items()), 1):
        cloud_dir = None
        for r in tree:
            if r["name"] == v["stem"] + ".jpg" and f"/{v['abbr']}/" in r["dir"] + "/":
                cloud_dir = r["dir"]
                break
        if not cloud_dir:
            failed.append({"key": k, "error": "云盘树无此文件"})
            continue
        n = v["stem"] + ".jpg"
        try:
            fid = q.find_file(cloud_dir, n)
            sid = q.share_file(fid, n)
            done.append({"key": k, "share_id": sid, "cloud": f"{cloud_dir}/{n}",
                         "md_path": str(v["md"])})
            print(f"  {i}/{len(mp)} 建分享 {k} -> {sid}", flush=True)
        except Exception as exc:
            failed.append({"key": k, "error": str(exc)})
            print(f"  {i}/{len(mp)} FAIL {k} {exc}", flush=True)
        time.sleep(args.delay)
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
    safe_write(OUT, json.dumps({"done": ok, "failed": failed}, ensure_ascii=False, indent=1))
    print(f"\n成功 {len(ok)}，失败 {len(failed)} -> {OUT}")
    if args.apply and ok:
        write_back(ok)


if __name__ == "__main__":
    main()
