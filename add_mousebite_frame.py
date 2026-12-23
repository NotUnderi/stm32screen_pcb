#!/usr/bin/env python3
"""Add a rectangular breakaway carrier around a circular KiCad PCB.
Requires KiCad's pcbnew Python bindings (KiCad 8/9 API).
Run on a finished, saved PCB. The original is never overwritten.
"""
import argparse
import math
from pathlib import Path


def geometry(radius, gap, tab_width, angle_deg):
    """Four closed annular slots, each represented by two arcs and two lines.
    Points are in mm relative to the PCB centre. Arc triples are start/mid/end.
    """
    outer = radius + gap
    a, b = (math.asin(tab_width / (2 * r)) for r in (radius, outer))
    def p(r, theta):
        return r * math.cos(theta), r * math.sin(theta)
    for i in range(4):
        t = math.radians(angle_deg) + i * math.pi / 2
        u = t + math.pi / 2
        inner = (p(radius, t+a), p(radius, (t+u)/2), p(radius, u-a))
        outside = (p(outer, u-b), p(outer, (t+u)/2), p(outer, t+b))
        yield inner, outside


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path)
    ap.add_argument('output', type=Path, nargs='?')
    ap.add_argument('--radius', type=float, default=23.0, help='expected circle radius in mm')
    ap.add_argument('--gap', type=float, default=2.0)
    ap.add_argument('--rail', type=float, default=5.0, help='minimum rail width at the sides')
    ap.add_argument('--tab-width', type=float, default=6.0)
    ap.add_argument('--drill', type=float, default=0.6)
    ap.add_argument('--pitch', type=float, default=0.95)
    ap.add_argument('--holes', type=int, default=5, help='holes per tab')
    ap.add_argument('--inset', type=float, default=0.0, help='positive moves hole row towards PCB centre')
    ap.add_argument('--angle', type=float, default=0.0, help='tab rotation in degrees; 0 = cardinal directions')
    ap.add_argument('--no-tooling', action='store_true')
    ap.add_argument('--no-fiducials', action='store_true')
    ap.add_argument('--allow-other-cuts', action='store_true', help='preserve other existing Edge.Cuts (verify they are internal cutouts)')
    args = ap.parse_args()
    if not all(math.isfinite(x) for x in (args.radius,args.gap,args.rail,args.tab_width,args.drill,args.pitch,args.inset,args.angle)):
        ap.error('dimensions must be finite')
    if min(args.radius,args.gap,args.rail,args.tab_width,args.drill,args.pitch) <= 0:
        ap.error('dimensions must be positive')
    if args.tab_width >= math.sqrt(2)*args.radius or args.holes < 1 or args.pitch <= args.drill:
        ap.error('invalid tab width or hole spacing')
    if (args.holes-1)*args.pitch + args.drill >= args.tab_width:
        ap.error('mouse-bite row must fit within tab width')
    if not (-args.gap < args.inset < args.radius):
        ap.error('inset outside useful range')
    src = args.input.resolve()
    dst = (args.output or src.with_name(src.stem+'_panel.kicad_pcb')).resolve()
    if src == dst or dst.exists():
        ap.error('output must be a new file (the original will not be overwritten)')
    if not src.is_file():
        ap.error('input board not found')
    try:
        import pcbnew as k
    except ImportError:
        ap.error('pcbnew not found; use the Python interpreter bundled with KiCad (often /usr/bin/python3)')
    board = k.LoadBoard(str(src))
    edges = [s for s in board.GetDrawings() if s.GetLayer() == k.Edge_Cuts]
    circles = [s for s in edges if isinstance(s,k.PCB_SHAPE) and s.GetShape()==k.SHAPE_T_CIRCLE and abs(k.ToMM(s.GetRadius())-args.radius)<0.05]
    if len(circles)!=1:
        ap.error(f'expected exactly one Edge.Cuts circle of radius {args.radius} mm; found {len(circles)}')
    if len(edges)!=1 and not args.allow_other_cuts:
        ap.error('additional Edge.Cuts found; inspect them or use --allow-other-cuts for internal cutouts')
    circle = circles[0]
    center = circle.GetCenter()
    radius = k.ToMM(circle.GetRadius())
    width = circle.GetWidth() or k.FromMM(0.05)
    half = radius + args.gap + args.rail
    def v(p):
        return k.VECTOR2I(center.x+k.FromMM(p[0]),center.y+k.FromMM(p[1]))
    def line(p,q):
        s=k.PCB_SHAPE(board); s.SetShape(k.SHAPE_T_SEGMENT)
        s.SetLayer(k.Edge_Cuts); s.SetWidth(width)
        s.SetStart(v(p)); s.SetEnd(v(q)); board.Add(s)
    def arc(points):
        s=k.PCB_SHAPE(board); s.SetShape(k.SHAPE_T_ARC)
        s.SetLayer(k.Edge_Cuts); s.SetWidth(width)
        s.SetArcGeometry(*(v(p) for p in points)); board.Add(s)
    used = {f.GetReference() for f in board.GetFootprints()}
    def footprint(prefix, value, p, layer):
        n=1
        while f'{prefix}{n}' in used: n+=1
        ref=f'{prefix}{n}'; used.add(ref)
        f=k.FOOTPRINT(board); f.SetReference(ref); f.SetValue(value)
        f.SetLayer(layer); f.SetPosition(v(p))
        f.Reference().SetVisible(False); f.Value().SetVisible(False)
        f.SetAttributes(k.FP_BOARD_ONLY | k.FP_EXCLUDE_FROM_BOM | k.FP_EXCLUDE_FROM_POS_FILES)
        return f
    def npth(p, diameter, prefix):
        f=footprint(prefix, f'NPTH_{diameter:g}mm',p,k.F_Cu)
        pad=k.PAD(f); pad.SetAttribute(k.PAD_ATTRIB_NPTH)
        pad.SetShape(k.PAD_SHAPE_CIRCLE)
        size=k.VECTOR2I(k.FromMM(diameter),k.FromMM(diameter))
        pad.SetSize(size); pad.SetDrillSize(size)
        pad.SetLayerSet(k.PAD.UnplatedHoleMask()); pad.SetPosition(v(p))
        f.Add(pad); board.Add(f)
    def fiducial(p, copper, mask):
        f=footprint('FID','Fiducial_1mm_Mask2mm',p,copper)
        pad=k.PAD(f); pad.SetAttribute(k.PAD_ATTRIB_SMD); pad.SetShape(k.PAD_SHAPE_CIRCLE)
        pad.SetSize(k.VECTOR2I(k.FromMM(1),k.FromMM(1)))
        layers=k.LSET(); layers.AddLayer(copper); layers.AddLayer(mask)
        pad.SetLayerSet(layers); pad.SetLocalSolderMaskMargin(k.FromMM(0.5))
        pad.SetPosition(v(p)); f.Add(pad); board.Add(f)
    board.Remove(circle)
    corners=[(-half,-half),(half,-half),(half,half),(-half,half)]
    for p,q in zip(corners,corners[1:]+corners[:1]): line(p,q)
    for inner, outside in geometry(radius,args.gap,args.tab_width,args.angle):
        arc(inner); line(inner[-1],outside[0]); arc(outside); line(outside[-1],inner[0])
    for i in range(4):
        theta=math.radians(args.angle)+i*math.pi/2
        c,s=math.cos(theta),math.sin(theta)
        for j in range(args.holes):
            t=(j-(args.holes-1)/2)*args.pitch
            radial=radius-args.inset
            npth((radial*c-t*s,radial*s+t*c),args.drill,'MB')
    if not args.no_tooling:
        d=half-3.0
        for p in [(-d,-d),(d,-d),(-d,d)]: npth(p,2.0,'TH')
    if not args.no_fiducials:
        d=half-3.85
        for p in [(-d+5,-d),(d,-d+5),(-d,d-5)]:
            fiducial(p,k.F_Cu,k.F_Mask)
            if board.GetCopperLayerCount()>=2: fiducial(p,k.B_Cu,k.B_Mask)
    if not k.SaveBoard(str(dst),board):
        raise RuntimeError(f'Could not save {dst}')
    print(f'Saved {dst}: {2*half:.2f} mm square, four slots, {4*args.holes} mouse-bite holes.')
    print('Open in KiCad, refill zones (B), inspect hole/copper clearances and run DRC.')

if __name__=='__main__':
    main()
