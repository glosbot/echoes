"""
SketchOps - Clean interface for Fusion 360 sketch operations.
"""

import adsk.core
import adsk.fusion


class SketchOps:
    """Helper class for sketch creation and geometry operations."""
    
    def __init__(self, component: adsk.fusion.Component):
        """
        Initialize with a target component.
        
        Args:
            component: The Fusion component to create sketches in.
        """
        self.component = component
        self.sketches = component.sketches
        self._active_sketch = None
    
    # =========================================================================
    # Sketch Creation
    # =========================================================================
    
    def create_on_xy(self, name: str = None, z_offset: float = 0.0) -> adsk.fusion.Sketch:
        """Create a new sketch on the XY plane, optionally offset by z_offset (mm)."""
        plane = self.component.xYConstructionPlane
        
        if z_offset != 0.0:
            # Create Offset Plane
            planes = self.component.constructionPlanes
            planeInput = planes.createInput()
            valInput = adsk.core.ValueInput.createByReal(z_offset / 10.0) # mm to cm
            planeInput.setByOffset(plane, valInput)
            plane = planes.add(planeInput)
            if name:
                plane.name = f"{name}_Plane"
        
        sketch = self.sketches.add(plane)
        if name:
            sketch.name = name
        self._active_sketch = sketch
        return sketch
    
    def create_on_xz(self, name: str = None) -> adsk.fusion.Sketch:
        """Create a new sketch on the XZ plane."""
        sketch = self.sketches.add(self.component.xZConstructionPlane)
        if name:
            sketch.name = name
        self._active_sketch = sketch
        return sketch
    
    def create_on_yz(self, name: str = None) -> adsk.fusion.Sketch:
        """Create a new sketch on the YZ plane."""
        sketch = self.sketches.add(self.component.yZConstructionPlane)
        if name:
            sketch.name = name
        self._active_sketch = sketch
        return sketch
    
    def create_on_face(self, face: adsk.fusion.BRepFace, name: str = None) -> adsk.fusion.Sketch:
        """Create a new sketch on a planar face."""
        sketch = self.sketches.add(face)
        if name:
            sketch.name = name
        self._active_sketch = sketch
        return sketch
        
    def create_on_plane(self, plane, name: str = None) -> adsk.fusion.Sketch:
        """Create a new sketch on a construction plane."""
        sketch = self.sketches.add(plane)
        if name:
            sketch.name = name
        self._active_sketch = sketch
        return sketch
    
    # =========================================================================
    # Geometry Creation (uses active sketch)
    # =========================================================================
    
    def circle(self, x: float, y: float, radius: float, sketch: adsk.fusion.Sketch = None):
        """
        Draw a circle at (x, y) with given radius.
        All units in cm (Fusion internal).
        
        Returns the SketchCircle object.
        """
        sk = sketch or self._active_sketch
        center = adsk.core.Point3D.create(x, y, 0)
        return sk.sketchCurves.sketchCircles.addByCenterRadius(center, radius)
    
    def circle_mm(self, x_mm: float, y_mm: float, radius_mm: float, sketch: adsk.fusion.Sketch = None):
        """Draw a circle with dimensions in mm (auto-converted to cm)."""
        return self.circle(x_mm / 10, y_mm / 10, radius_mm / 10, sketch)
    
    def line(self, x1: float, y1: float, x2: float, y2: float, sketch: adsk.fusion.Sketch = None):
        """
        Draw a line from (x1, y1) to (x2, y2).
        All units in cm.
        
        Returns the SketchLine object.
        """
        sk = sketch or self._active_sketch
        p1 = adsk.core.Point3D.create(x1, y1, 0)
        p2 = adsk.core.Point3D.create(x2, y2, 0)
        return sk.sketchCurves.sketchLines.addByTwoPoints(p1, p2)
    
    def rectangle(self, x: float, y: float, width: float, height: float, sketch: adsk.fusion.Sketch = None):
        """
        Draw a rectangle starting at (x, y) with given width and height.
        All units in cm.
        
        Returns the SketchLineList (4 lines).
        """
        sk = sketch or self._active_sketch
        p1 = adsk.core.Point3D.create(x, y, 0)
        p2 = adsk.core.Point3D.create(x + width, y + height, 0)
        return sk.sketchCurves.sketchLines.addTwoPointRectangle(p1, p2)

    def rectangle_center_mm(self, cx_mm, cy_mm, width_mm, height_mm, sketch: adsk.fusion.Sketch = None):
        """
        Draw a centered rectangle using mm inputs.
        """
        cx = cx_mm / 10.0
        cy = cy_mm / 10.0
        w = width_mm / 10.0
        h = height_mm / 10.0
        return self.rectangle(cx - w/2.0, cy - h/2.0, w, h, sketch)
    
    def arc_by_3_points(self, x1, y1, x2, y2, x3, y3, sketch: adsk.fusion.Sketch = None):
        """
        Draw an arc through 3 points.
        All units in cm.
        """
        sk = sketch or self._active_sketch
        p1 = adsk.core.Point3D.create(x1, y1, 0)
        p2 = adsk.core.Point3D.create(x2, y2, 0)
        p3 = adsk.core.Point3D.create(x3, y3, 0)
        return sk.sketchCurves.sketchArcs.addByThreePoints(p1, p2, p3)
    
    def point(self, x: float, y: float, sketch: adsk.fusion.Sketch = None):
        """Create a sketch point at (x, y)."""
        sk = sketch or self._active_sketch
        p = adsk.core.Point3D.create(x, y, 0)
        return sk.sketchPoints.add(p)
    
    # =========================================================================
    # Profile Selection
    # =========================================================================
    
    def get_ring_profile(self, sketch: adsk.fusion.Sketch = None) -> adsk.fusion.Profile:
        """
        Find and return the ring profile (profile with 2 loops: inner hole + outer boundary).
        """
        sk = sketch or self._active_sketch
        for prof in sk.profiles:
            if prof.profileLoops.count == 2:
                return prof
        # Fallback to first profile
        if sk.profiles.count > 0:
            return sk.profiles.item(0)
        return None

    def get_profile(self, index: int, sketch: adsk.fusion.Sketch = None) -> adsk.fusion.Profile:
        """Get a profile by index."""
        sk = sketch or self._active_sketch
        if sk and sk.profiles.count > index:
            return sk.profiles.item(index)
        return None
    
    def get_all_profiles(self, sketch: adsk.fusion.Sketch = None):
        """Return all profiles in the sketch."""
        sk = sketch or self._active_sketch
        return [sk.profiles.item(i) for i in range(sk.profiles.count)]
    
    @property
    def active(self) -> adsk.fusion.Sketch:
        """Get the currently active sketch."""
        return self._active_sketch
