"""
DesignOps - Clean interface for Fusion 360 design/feature operations.
"""

import adsk.core
import adsk.fusion
import traceback


class DesignOps:
    """Helper class for feature operations (extrude, revolve, etc.)."""
    
    def __init__(self, component: adsk.fusion.Component):
        """
        Initialize with a target component.
        
        Args:
            component: The Fusion component to create features in.
        """
        self.component = component
    
    # =========================================================================
    # Component Management
    # =========================================================================

    def create_component(self, name: str) -> adsk.fusion.Component:
        """
        Create a new internal component (occurrence) in the active component.
        Returns the new Component object.
        If creation fails (e.g. Single Part Mode), returns self.component (Root) as fallback.
        """
        try:
            occs = self.component.occurrences
            mat = adsk.core.Matrix3D.create()
            new_occ = occs.addNewComponent(mat)
            new_occ.component.name = name
            return new_occ.component
        except Exception as e:
            adsk.core.Application.get().log(f"DesignOps Warning: Could not create component '{name}'. Fallback to Root. Error: {e}")
            return self.component

    def process_events(self, step=0, total_steps=0, msg="Processing"):
        """
        Keeps the Fusion 360 UI responsive during long operations.
        Updates every few steps.
        
        Args:
            step: Current step index.
            total_steps: Total steps expected.
            msg: Log message prefix.
        """
        # Frequency Check (e.g. every 5 steps) - tune for performance vs responsiveness
        if step % 5 == 0:
             adsk.doEvents()
             status = f"{msg}: {step}/{total_steps}" if total_steps > 0 else f"{msg}: {step}"
             # Only log occasionally to avoid spamming Text Commands
             if step % 20 == 0:
                 adsk.core.Application.get().log(f"[Echoes] {status}")

    # =========================================================================
    # Extrusion
    # =========================================================================

    @staticmethod
    def _participant_list(participant_bodies):
        """Normalizes bodies to the plain Python list the participantBodies API expects."""
        if isinstance(participant_bodies, adsk.core.ObjectCollection):
            return [participant_bodies.item(i) for i in range(participant_bodies.count)]
        if isinstance(participant_bodies, (list, tuple)):
            return list(participant_bodies)
        return [participant_bodies]

    def extrude(self, profile: adsk.fusion.Profile, distance: float,
                name: str = None, 
                operation: adsk.fusion.FeatureOperations = None,
                participant_bodies = None) -> adsk.fusion.ExtrudeFeature:
        """
        Extrude a profile by a given distance (cm).
        
        Args:
            profile: The sketch profile to extrude.
            distance: Distance in cm.
            name: Optional name for the feature.
            operation: FeatureOperation (NewBody, Join, Cut, Intersect). Default: NewBody.
            participant_bodies: List or ObjectCollection of bodies to affect.
        """
        if operation is None:
            operation = adsk.fusion.FeatureOperations.NewBodyFeatureOperation
        
        extrudes = self.component.features.extrudeFeatures
        extInput = extrudes.createInput(profile, operation)
        
        dist = adsk.core.ValueInput.createByReal(distance)
        extInput.setDistanceExtent(False, dist)
        
        if participant_bodies:
            # The participantBodies API expects a plain Python list of BRepBody.
            extInput.participantBodies = self._participant_list(participant_bodies)

        feat = extrudes.add(extInput)
        if name:
            feat.name = name
        return feat
    
    def extrude_mm(self, profile: adsk.fusion.Profile, distance_mm: float, 
                   name: str = None, operation=None, participant_bodies=None) -> adsk.fusion.ExtrudeFeature:
        """Extrude with distance in mm (auto-converted)."""
        return self.extrude(profile, distance_mm / 10, name, operation, participant_bodies)
    
    def extrude_cut(self, profile: adsk.fusion.Profile, distance: float, 
                    name: str = None, participant_bodies=None) -> adsk.fusion.ExtrudeFeature:
        """Extrude as a cut operation."""
        return self.extrude(profile, distance, name, 
                           adsk.fusion.FeatureOperations.CutFeatureOperation, participant_bodies)
                           
    def extrude_cut_two_sides(self, profile: adsk.fusion.Profile, distance: float,
                              name: str = None, participant_bodies=None, taper_angle_deg: float = 0.0) -> adsk.fusion.ExtrudeFeature:
        """
        Extrude cut symmetric (TwoSides/Symmetric extent).
        Supports taper angle (applied symmetrically).
        """
        extrudes = self.component.features.extrudeFeatures
        extInput = extrudes.createInput(profile, adsk.fusion.FeatureOperations.CutFeatureOperation)
        
        # Use Symmetric Extent for cleaner logic (applies taper to both sides)
        dist_val = adsk.core.ValueInput.createByReal(distance)
        extInput.setSymmetricExtent(dist_val, False) # False = HalfLength? No, setSymmetricExtent(distance, isFullLength)
        
        if taper_angle_deg != 0.0:
            # Convert deg to rad
            rad = taper_angle_deg * (3.14159265359 / 180.0)
            taper_val = adsk.core.ValueInput.createByReal(rad)
            extInput.taperAngle = taper_val
        
        if participant_bodies:
            # The participantBodies API expects a plain Python list of BRepBody.
            extInput.participantBodies = self._participant_list(participant_bodies)

        feat = extrudes.add(extInput)
        if name:
            feat.name = name
        return feat

    def extrude_join(self, profile: adsk.fusion.Profile, distance: float, 
                     name: str = None) -> adsk.fusion.ExtrudeFeature:
        """Extrude and join to existing body."""
        return self.extrude(profile, distance, name, 
                           adsk.fusion.FeatureOperations.JoinFeatureOperation)
                           
    def create_plane_by_angle(self, linear_entity, angle_deg: float, 
                              planar_entity=None, name: str=None):
        """
        Create a construction plane at an angle.
        
        Args:
            linear_entity: Axis or Line to rotate around.
            angle_deg: Rotation angle.
            planar_entity: Reference plane (optional, defaults to XZ if linear is Z axis?? Fusion decides).
                           Usually requires a reference plane if not obvious.
        """
        planes = self.component.constructionPlanes
        pi = planes.createInput()
        ang_val = adsk.core.ValueInput.createByString(f"{angle_deg} deg")
        if planar_entity:
            # Correct signature: setByAngle(linearEntity, angle, planarEntity)
            pi.setByAngle(linear_entity, ang_val, planar_entity)
        else:
            # Fallback or risk error? Let's require planar_entity or handle it in specific code
            pass 
        plane = planes.add(pi)
        if name:
            plane.name = name
        return plane
    
    # =========================================================================
    # Revolve
    # =========================================================================
    
    def revolve(self, profile: adsk.fusion.Profile, axis, angle_deg: float = 360,
                name: str = None, operation=None) -> adsk.fusion.RevolveFeature:
        """
        Revolve a profile around an axis.
        
        Args:
            profile: The sketch profile to revolve.
            axis: The axis line (SketchLine or ConstructionAxis).
            angle_deg: Angle in degrees (default 360 for full revolution).
            name: Optional name for the feature.
        """
        if operation is None:
            operation = adsk.fusion.FeatureOperations.NewBodyFeatureOperation
        
        revolves = self.component.features.revolveFeatures
        revInput = revolves.createInput(profile, axis, operation)
        
        angle = adsk.core.ValueInput.createByString(f'{angle_deg} deg')
        revInput.setAngleExtent(False, angle)
        
        feat = revolves.add(revInput)
        if name:
            feat.name = name
        return feat
    
    # =========================================================================
    # Fillet & Chamfer
    # =========================================================================
    
    def fillet(self, edges, radius: float, name: str = None) -> adsk.fusion.FilletFeature:
        """
        Apply fillet to edges.
        
        Args:
            edges: ObjectCollection of edges or a single edge.
            radius: Fillet radius in cm.
        """
        fillets = self.component.features.filletFeatures
        
        if isinstance(edges, adsk.fusion.BRepEdge):
            edge_collection = adsk.core.ObjectCollection.create()
            edge_collection.add(edges)
            edges = edge_collection
        
        filletInput = fillets.createInput()
        filletInput.addConstantRadiusEdgeSet(edges, adsk.core.ValueInput.createByReal(radius), True)
        
        feat = fillets.add(filletInput)
        if name:
            feat.name = name
        return feat
    
    def chamfer(self, edges, distance: float, distance2: float = None, name: str = None) -> adsk.fusion.ChamferFeature:
        """
        Apply chamfer to edges. Supports Equal Distance or Two Distances.
        
        Args:
            edges: ObjectCollection of edges or a single edge.
            distance: Chamfer distance 1 (cm).
            distance2: Chamfer distance 2 (cm) [Optional]. If provided, creates TwoDistances chamfer.
        """
        chamfers = self.component.features.chamferFeatures
        
        if isinstance(edges, adsk.fusion.BRepEdge):
            edge_collection = adsk.core.ObjectCollection.create()
            edge_collection.add(edges)
            edges = edge_collection
        
        if isinstance(edges, list):
            # Convert python list to ObjectCollection if needed (API usually handles collection better for input sets)
            edge_collection = adsk.core.ObjectCollection.create()
            for e in edges:
                 edge_collection.add(e)
            edges = edge_collection

        # Note: createInput takes (inputEdges, isTangentChain)
        chamferInput = chamfers.createInput(edges, True)
        
        d1_val = adsk.core.ValueInput.createByReal(distance)
        
        if distance2 is not None:
             d2_val = adsk.core.ValueInput.createByReal(distance2)
             chamferInput.setToTwoDistances(d1_val, d2_val)
        else:
             chamferInput.setToEqualDistance(d1_val)
        
        feat = chamfers.add(chamferInput)
        if name:
            feat.name = name
        return feat
    
    # =========================================================================
    # Pattern
    # =========================================================================
    
    def circular_pattern(self, features, axis, count: int, 
                         name: str = None) -> adsk.fusion.CircularPatternFeature:
        """
        Create a circular pattern of features.
        
        Args:
            features: ObjectCollection of features to pattern.
            axis: The axis to pattern around.
            count: Number of instances.
        """
        patterns = self.component.features.circularPatternFeatures
        
        if not isinstance(features, adsk.core.ObjectCollection):
            feat_collection = adsk.core.ObjectCollection.create()
            feat_collection.add(features)
            features = feat_collection
        
        patInput = patterns.createInput(features, axis)
        patInput.quantity = adsk.core.ValueInput.createByReal(count)
        patInput.isSymmetric = False
        
        feat = patterns.add(patInput)
        if name:
            feat.name = name
        return feat
    
    def rectangular_pattern(self, features, 
                            dir1, count1: int, spacing1: float,
                            dir2=None, count2: int = 1, spacing2: float = 0,
                            name: str = None) -> adsk.fusion.RectangularPatternFeature:
        """
        Create a rectangular pattern of features.
        
        Args:
            features: Features to pattern.
            dir1: Primary direction (edge or axis).
            count1: Count in primary direction.
            spacing1: Spacing in primary direction (cm).
            dir2: Secondary direction (optional).
            count2: Count in secondary direction.
            spacing2: Spacing in secondary direction (cm).
        """
        patterns = self.component.features.rectangularPatternFeatures
        
        if not isinstance(features, adsk.core.ObjectCollection):
            feat_collection = adsk.core.ObjectCollection.create()
            feat_collection.add(features)
            features = feat_collection
        
        patInput = patterns.createInput(features, dir1, 
            adsk.core.ValueInput.createByReal(count1),
            adsk.core.ValueInput.createByReal(spacing1),
            adsk.fusion.PatternDistanceType.SpacingPatternDistanceType)
        
        if dir2 and count2 > 1:
            patInput.setDirectionTwo(dir2,
                adsk.core.ValueInput.createByReal(count2),
                adsk.core.ValueInput.createByReal(spacing2))
        
        feat = patterns.add(patInput)
        if name:
            feat.name = name
        return feat

    def stack_bodies(self, upper_body, lower_body, offset_mm=0.0):
        """
        Moves upper_body so its vertical bounding box minimum sits at 
        lower_body's bounding box maximum + offset_mm.
        
        Args:
            upper_body: The body to move.
            lower_body: The stationary reference body.
            offset_mm: Offset in mm (negative = overlap/inset).
        """
        if not upper_body or not lower_body:
            return

        try:
            # Measure Bounding Boxes
            bb_up = upper_body.boundingBox
            bb_low = lower_body.boundingBox
            
            # Goal: Upper Min Z = Lower Max Z + Offset
            target_z = bb_low.maxPoint.z + (offset_mm / 10.0)
            current_min_z = bb_up.minPoint.z
            
            delta_z = target_z - current_min_z
            
            if abs(delta_z) > 0.0001:
                features = self.component.features
                if not features: # Fallback if self.component is not root/capable
                     features = upper_body.parentComponent.features
                
                moveFeats = features.moveFeatures
                bodies = adsk.core.ObjectCollection.create()
                bodies.add(upper_body)
                
                transform = adsk.core.Matrix3D.create()
                transform.translation = adsk.core.Vector3D.create(0, 0, delta_z)
                
                moveInput = moveFeats.createInput(bodies, transform)
                moveFeats.add(moveInput)
        except Exception as e:
            adsk.core.Application.get().log(f"DesignOps stack_bodies failed: {e}")
