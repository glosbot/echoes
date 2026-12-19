"""Run with the STEP venv python (cadquery-ocp): step_z.py <file.step> <out.json>

Reads a STEP file with OpenCASCADE and writes, per solid: name (XCAF label when present),
exact bounding box (BRepBndLib.AddOptimal, no enlargement), volume, and the distinct Z levels of
its planar faces normal to Z. Read-only.
"""
import json
import sys

from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.GeomAbs import GeomAbs_Plane
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_LabelSequence
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.XCAFDoc import XCAFDoc_DocumentTool


def bbox(shape):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    x0, y0, z0, x1, y1, z1 = b.Get()
    return [round(v, 6) for v in (x0, y0, z0, x1, y1, z1)]


def z_planes(shape):
    zs = set()
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        f = TopoDS.Face_s(ex.Current())
        s = BRepAdaptor_Surface(f)
        if s.GetType() == GeomAbs_Plane:
            pl = s.Plane()
            n = pl.Axis().Direction()
            if abs(abs(n.Z()) - 1.0) < 1e-9:
                zs.add(round(pl.Location().Z(), 6))
        ex.Next()
    return sorted(zs)


def label_name(label):
    attr = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
        return attr.Get().ToExtString()
    return None


def main(path, out):
    doc = TDocStd_Document(TCollection_ExtendedString("step"))
    r = STEPCAFControl_Reader()
    r.SetNameMode(True)
    if r.ReadFile(path) != IFSelect_RetDone:
        raise SystemExit("cannot read %s" % path)
    r.Transfer(doc)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    labels = TDF_LabelSequence()
    st.GetFreeShapes(labels)
    solids = []
    for i in range(1, labels.Length() + 1):
        lab = labels.Value(i)
        shape = st.GetShape_s(lab)
        ex = TopExp_Explorer(shape, TopAbs_SOLID)
        k = 0
        while ex.More():
            sol = ex.Current()
            p = GProp_GProps()
            BRepGProp.VolumeProperties_s(sol, p)
            solids.append({"top_label": label_name(lab), "index": k, "bbox": bbox(sol),
                           "volume_mm3": round(p.Mass(), 4), "z_planes": z_planes(sol)})
            k += 1
            ex.Next()
    comp_names = []
    sub = TDF_LabelSequence()
    for i in range(1, labels.Length() + 1):
        st.GetComponents_s(labels.Value(i), sub, True)
        for j in range(1, sub.Length() + 1):
            comp_names.append(label_name(sub.Value(j)))
    allz = [s["bbox"] for s in solids]
    res = {"file": path, "solids": solids, "component_labels": comp_names,
           "bbox_all": [min(b[0] for b in allz), min(b[1] for b in allz), min(b[2] for b in allz),
                        max(b[3] for b in allz), max(b[4] for b in allz), max(b[5] for b in allz)] if allz else None}
    json.dump(res, open(out, "w", encoding="utf-8"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
