"""只读试验，Python 3.10+，无第三方依赖。仅适用于本机第 31 课的四层例板。

运行 python c14_trial.py [第 30–37 课的目录]
读取原理图属性、放置快照和局部铜报告，保持 U1、C14 的 Y 和转角不变，
只试 C14 的 X、配套地孔和两条短线。所有单位为 mm。无 Cadence 写入。
只检查局部二维几何。USB 预留带、线型和筛选阈值均为本例的假设。
不检查整板布线、SWDIO 可达性、内层/阻焊/回流、工艺、SI/PI 或 EMC。
"""
from collections import Counter
from hashlib import sha256
import json
from math import dist, hypot, sqrt
from pathlib import Path
import re
import sys

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "lessonG_30_37_20261020"
EPS = 1e-8


def shifted(rect, dx):
    return [(x+dx, y) for x, y in rect]


def overlap(a, b):
    return all(a[0][i] < b[1][i] and b[0][i] < a[1][i] for i in (0, 1))


def on_segment(p, a, b):
    x, y = b[0]-a[0], b[1]-a[1]
    f = ((p[0]-a[0])*x + (p[1]-a[1])*y) / (x*x + y*y or 1)
    t = max(0, min(1, f))
    return dist(p, (a[0]+t*x, a[1]+t*y))


def side(a, b, p):
    return (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])


def gap(a, b, c, d):
    if side(a,b,c)*side(a,b,d) < 0 and side(c,d,a)*side(c,d,b) < 0:
        return 0
    return min(on_segment(a,c,d), on_segment(b,c,d), on_segment(c,a,b), on_segment(d,a,b))


# 路径按圆端线段建模。焊盘用矩形外包络保守估计。
def box_edges(rect):
    (x,y),(u,v) = rect
    pts = [(x,y),(x,v),(u,v),(u,y),(x,y)]
    return [(a,b,0) for a,b in zip(pts,pts[1:])]


def clearance(items, rect):
    (x,y),(u,v) = rect
    for a, b, r in items:
        if x <= a[0] <= u and y <= a[1] <= v:
            return -r
    return min(gap(a,b,c,d)-r for a,b,r in items for c,d,_ in box_edges(rect))


def fanout(start, finish, neck):
    """向下直出、45°横移再直达。沿用本例局部细颈例外，不当作通用规则。"""
    x,y = start
    u,v = finish
    shift = u-x
    if abs(shift) < EPS:
        return [(start,(x,y-neck),.125), ((x,y-neck),finish,.30)]
    if abs(shift) > y-v-.8-.15:
        return []
    a = (x,y-.8)
    b = (u,y-.8-abs(shift))
    t = min((neck-.8)/sqrt(2),abs(shift))
    k = (x+t*(1 if shift>0 else -1),y-.8-t)
    segs = [(start,a,.125),(a,k,.125)]
    if dist(k,b) > EPS:
        segs.append((k,b,.30))
    elif neck-.8-t*sqrt(2) > EPS:
        exit_point = (u,b[1]-(neck-.8-t*sqrt(2)))
        if exit_point[1] < v+.15:
            return []
        segs.append((b,exit_point,.125))
        b = exit_point
    segs.append((b,finish,.30))
    return segs


def length(items):
    return sum(dist(a,b) for a,b,_ in items)


def bends(items):
    return sum(abs(side(a,b,d)) > EPS for (a,b,_),(_,d,_) in zip(items,items[1:]))


def solve(root, necks=(1.0,1.25,.8+.4*sqrt(2))):
    def read(name):
        return json.loads((root / "engineering_mcu" / (name+".json")).read_text(encoding="utf-8-sig"))
    src = read("mcu_actual_connectivity")
    snapshot = read("native_snapshot_4L_reconcile02")
    report = read("local_copper_independent_final_review")["variants"]["4L"]
    board = root / "current" / "G_4L_LAYOUT_v1.brd"
    if sha256(board.read_bytes()).hexdigest().upper() != report["boardIdentity"]["currentHash"]:
        raise ValueError("例板与原生读回记录不一致，请重新导出")
    parts = {item["ref"]:item for item in snapshot["placements"]}
    ic = next(c["ref"] for c in src["components"] if c["id"]=="U_MCU")
    names = {p["name"]:p["number"] for p in src["mcu_pin_source"]}
    pin = {int(p["number"]):p for p in parts[ic]["pins"]}
    mapping = {}
    for c in src["components"]:
        match = re.fullmatch("C_VDD([0-9]+)", c.get("properties",{}).get("MODULE_ID",""))
        if not match or c.get("populate")!="yes":
            continue
        p = int(match[1])
        label, = [n for n in names if names[n]==p and n.startswith("VDD_")]
        g = names[label.replace("VDD_","VSS_")]
        if c["pins"] != {"1":pin[p]["net"],"2":pin[g]["net"]} or p in mapping:
            raise ValueError("电源归属或网络有歧义")
        mapping[p] = (g,c["ref"])
    power = names["VDD_2"]
    ground, ref = mapping[power]
    cap = parts[ref]
    cp, cg = sorted(cap["pins"],key=lambda p:p["number"])
    vp, vg = pin[power]["xy"],pin[ground]["xy"]
    if (cap["rotation"]!=180 or cap["mirrored"] or cp["net"]!=pin[power]["net"]
            or cg["net"]!=pin[ground]["net"] or cp["xy"][1]>=vp[1]):
        raise ValueError("本例只处理朝下引脚及指定朝向的两脚电容")
    old = {r["name"]:r["points"] for r in report["threeLocalLoops"]}
    vpath, gpath = old[ref+"_VDD"], old[ref+"_GND"]
    if vpath[-1]!=cp["xy"] or gpath[-2]!=cg["xy"] or vg!=gpath[0] or vp!=vpath[0]:
        raise ValueError("放置快照和铜报告不匹配")
    previous = sum(dist(a,b) for path in (vpath,gpath[:-1]) for a,b in zip(path,path[1:]))
    rejected, = [r for r in read("placement_mcu")["rejectedCandidates"] if r["ref"]==ref]
    dx0 = rejected["xy"][0]-cap["xy"][0]
    # 预留 U1.32/33 的焊盘宽度向下延伸至电容下方，仅作通道筛选。
    band = [(pin[names["PA11"]]["padBBox"][0][0],gpath[-1][1]-.30),
            (pin[names["PA12"]]["padBBox"][1][0],vp[1]-.60)]
    obstacles = [o["bodyExtent"] for k,o in parts.items() if k!=ref]
    fixed = [(p["padBBox"],p["net"]) for k,o in parts.items() if k!=ref
             for p in o["pins"] if dist(p["xy"],vg)<6]
    # 50 µm 横移网格，加上 VSS、VDD 焊盘精确对齐的位置。
    offsets = {round(dx0+i*.05,6) for i in range(31)} | {
        round(vg[0]-cg["xy"][0],6), round(vp[0]-cp["xy"][0],6)}
    failed = Counter()
    ok = []
    for dx, np, ng in ((d,p,g) for d in sorted(offsets) for p in necks for g in necks):
        body = shifted(cap["bodyExtent"],dx)
        if any(overlap(body,rect) for rect in obstacles):
            failed["placement"]+=1
            continue
        pv,pg,via = shifted([cp["xy"],cg["xy"],gpath[-1]],dx)
        bp,bg = (shifted(c["padBBox"],dx) for c in (cp,cg))
        supply,ret = fanout(vp,pv,np),fanout(vg,pg,ng)
        if not supply or not ret:
            failed["escape"]+=1
            continue
        rp = supply+box_edges(bp)
        rg = ret+[(pg,via,.30)]+box_edges(bg)
        if overlap(bg,band) or overlap(bp,band) or clearance(rp+rg,band)<.20-EPS:
            failed["usb"]+=1
            continue
        pair = min(gap(a,b,c,d)-r-s for a,b,r in rp for c,d,s in rg)
        if pair < .20-EPS or clearance(rp,bg)<.20-EPS or clearance(rg,bp)<.20-EPS:
            failed["pair"]+=1
            continue
        if any(overlap(rect,bc) or (net!=rail and clearance(lines,rect)<.20-EPS)
               for rect,net in fixed for lines,bc,rail in ((rp,bp,cp["net"]),(rg,bg,cg["net"]))):
            failed["pads"]+=1
            continue
        key = (round(length(supply)+length(ret),8),bends(supply)+bends(ret),np+ng,abs(dx))
        ok.append((key,dx,supply,ret,via))
    if not ok:
        raise ValueError("未找到局部候选，需重新安排器件或通道")
    key,dx,supply,ret,via = min(ok)
    def segments(lines):
        return [[*(round(v,5) for v in (*a,*b)),2*r] for a,b,r in lines]
    return dict(scope="Local 2D trial only. No board writes or native DRC.",mapping=mapping,
                usb_pad_conflict_at_rejected_position=overlap(shifted(cg["padBBox"],dx0),band),
                x_positions=len(offsets),positions_with_route=len({r[1] for r in ok}),
                tried=len(offsets)*len(necks)**2,survived=len(ok),rejected=failed,dx_mm=dx,
                original_pin_to_pad_mm=round(previous,6),candidate_pin_to_pad_mm=round(key[0],6),
                vdd_xyxy_width=segments(supply),vss_xyxy_width=segments(ret),
                gnd_via_xy=[round(v,5) for v in via])


if __name__=="__main__":
    print(json.dumps(solve(Path(sys.argv[1]) if len(sys.argv)>1 else EXAMPLE),indent=2))
