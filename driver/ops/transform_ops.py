"""
TransformOps - Clean interface for Fusion 360 transform operations.
"""

import math
import adsk.core
import adsk.fusion


class TransformOps:
    """Helper class for transform operations (move, copy, mirror, etc.)."""
    
    def __init__(self, component: adsk.fusion.Component):
        """
        Initialize with a target component.
        
        Args:
            component: The Fusion component to perform transforms in.
        """
        self.component = component
    
    # =========================================================================
    # Matrix Utilities
    # =========================================================================
    
    @staticmethod
    def identity() -> adsk.core.Matrix3D:
        """Create an identity matrix."""
        mat = adsk.core.Matrix3D.create()
        return mat
    
    @staticmethod
    def translation(x: float, y: float, z: float) -> adsk.core.Matrix3D:
        """
        Create a translation matrix.
        
        Args:
            x, y, z: Translation distances in cm.
        """
        mat = adsk.core.Matrix3D.create()
        mat.translation = adsk.core.Vector3D.create(x, y, z)
        return mat
    
    @staticmethod
    def rotation_z(angle_deg: float, origin=None) -> adsk.core.Matrix3D:
        """
        Create a rotation matrix around Z axis.
        
        Args:
            angle_deg: Rotation angle in degrees.
            origin: Optional origin point (default: 0,0,0).
        """
        mat = adsk.core.Matrix3D.create()
        if origin is None:
            origin = adsk.core.Point3D.create(0, 0, 0)
        axis = adsk.core.Vector3D.create(0, 0, 1)
        mat.setToRotation(math.radians(angle_deg), axis, origin)
        return mat
    
    @staticmethod
    def rotation_x(angle_deg: float, origin=None) -> adsk.core.Matrix3D:
        """Create a rotation matrix around X axis."""
        mat = adsk.core.Matrix3D.create()
        if origin is None:
            origin = adsk.core.Point3D.create(0, 0, 0)
        axis = adsk.core.Vector3D.create(1, 0, 0)
        mat.setToRotation(math.radians(angle_deg), axis, origin)
        return mat
    
    @staticmethod
    def rotation_y(angle_deg: float, origin=None) -> adsk.core.Matrix3D:
        """Create a rotation matrix around Y axis."""
        mat = adsk.core.Matrix3D.create()
        if origin is None:
            origin = adsk.core.Point3D.create(0, 0, 0)
        axis = adsk.core.Vector3D.create(0, 1, 0)
        mat.setToRotation(math.radians(angle_deg), axis, origin)
        return mat
    
    @staticmethod
    def scale_uniform(factor: float, origin=None) -> adsk.core.Matrix3D:
        """
        Create a uniform scale matrix.
        
        Args:
            factor: Scale factor (1.0 = no change).
            origin: Origin point for scaling.
        """
        mat = adsk.core.Matrix3D.create()
        if origin is None:
            origin = adsk.core.Point3D.create(0, 0, 0)
        # Note: Fusion doesn't have a native scale matrix, we'd need to 
        # manually construct it or use feature-based scaling
        # For now, return identity with a note
        return mat
    
    # =========================================================================
    # Body Operations
    # =========================================================================
    
    def move_body(self, body: adsk.fusion.BRepBody, transform: adsk.core.Matrix3D,
                  name: str = None) -> adsk.fusion.MoveFeature:
        """
        Move a body using a transform matrix.
        
        Args:
            body: The body to move.
            transform: The transformation matrix.
        """
        moves = self.component.features.moveFeatures
        
        bodies = adsk.core.ObjectCollection.create()
        bodies.add(body)
        
        moveInput = moves.createInput(bodies, transform)
        feat = moves.add(moveInput)
        if name:
            feat.name = name
        return feat
    
    def copy_body(self, body: adsk.fusion.BRepBody, transform: adsk.core.Matrix3D = None,
                  name: str = None) -> adsk.fusion.BRepBody:
        """
        Copy a body, optionally with a transform.
        
        Args:
            body: The body to copy.
            transform: Optional transformation matrix.
        
        Returns:
            The new body.
        """
        if transform is None:
            transform = self.identity()
        
        # Use the root component's direct bodies
        newBody = body.copyToComponent(self.component)
        
        if transform:
            # Apply transform via move
            self.move_body(newBody, transform)
        
        return newBody
    
    def mirror_body(self, body: adsk.fusion.BRepBody, plane,
                    name: str = None) -> adsk.fusion.MirrorFeature:
        """
        Mirror a body across a plane.
        
        Args:
            body: The body to mirror.
            plane: The mirror plane (construction plane or planar face).
        """
        mirrors = self.component.features.mirrorFeatures
        
        bodies = adsk.core.ObjectCollection.create()
        bodies.add(body)
        
        mirrorInput = mirrors.createInput(bodies, plane)
        feat = mirrors.add(mirrorInput)
        if name:
            feat.name = name
        return feat
    
    # =========================================================================
    # Occurrence Operations (for components)
    # =========================================================================
    
    def place_component(self, occurrence: adsk.fusion.Occurrence, 
                        x: float, y: float, z: float):
        """
        Place a component occurrence at a specific position.
        
        Args:
            occurrence: The component occurrence to position.
            x, y, z: Position in cm.
        """
        transform = self.translation(x, y, z)
        occurrence.transform = transform
    
    def array_linear(self, occurrence: adsk.fusion.Occurrence,
                     direction: tuple, count: int, spacing: float):
        """
        Create a linear array of component occurrences.
        
        Args:
            occurrence: The source occurrence.
            direction: (dx, dy, dz) unit direction vector.
            count: Number of copies.
            spacing: Distance between copies (cm).
        
        Returns:
            List of new occurrences.
        """
        dx, dy, dz = direction
        new_occurrences = []
        
        for i in range(1, count):
            new_occ = occurrence.createForAssemblyContext(occurrence)
            self.place_component(new_occ, 
                                 dx * spacing * i, 
                                 dy * spacing * i, 
                                 dz * spacing * i)
            new_occurrences.append(new_occ)
        
        return new_occurrences
